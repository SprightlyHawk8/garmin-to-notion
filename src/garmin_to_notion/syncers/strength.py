"""Sync one row per active Garmin set to the Strength Sets database."""
import logging
import math
import time
from collections import Counter
from datetime import UTC, datetime, timedelta

from garmin_to_notion.formatters import gmt_to_local
from garmin_to_notion.notion_helpers import fetch_all_pages, get_prop

logger = logging.getLogger(__name__)
FIELDS = {
    "Exercise": "title", "Date": "date", "Session": "rich_text",
    "Order": "number", "Set": "number", "Reps": "number", "Weight (lb)": "number",
    "Duration (s)": "number", "Session RPE": "number", "Session Feel": "rich_text",
    "Source": "select", "Garmin Set Key": "rich_text", "Garmin Link": "url",
}
TYPES = {**FIELDS, "Set Time": "rich_text"}
FEEL = {0: "Very weak", 25: "Weak", 50: "Normal", 75: "Strong", 100: "Very strong"}


def number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def evaluation(*sources):
    values = {}
    for source in sources:
        for obj in (source.get("summaryDTO") or {}, source):
            for key in ("directWorkoutRpe", "directWorkoutFeel"):
                v = number(obj.get(key))
                if v is not None:
                    values.setdefault(key, v)
    out = {}
    rpe = values.get("directWorkoutRpe")
    if rpe is not None and 1 <= rpe <= 100:
        out["Session RPE"] = rpe if rpe <= 10 else rpe / 10
    feel = values.get("directWorkoutFeel")
    if feel in FEEL:
        out["Session Feel"] = FEEL[feel]
    return out


def exercise_name(item):
    options = [e for e in item.get("exercises") or [] if isinstance(e, dict)]
    best = max(options, key=lambda x: number(x.get("probability")) or 0, default={})
    for name in (best.get("name"), best.get("exerciseName"), item.get("exerciseName"),
                 best.get("category"), item.get("category")):
        if isinstance(name, str) and name.strip().upper() not in ("", "UNKNOWN", "OTHER"):
            return name.strip().replace("_", " ").title()
    return "Unidentified exercise"


def set_clock(item, activity, session):
    """Display a reported set start in the configured zone. Never infer from reps/rest."""
    for field in ("startTimeGMT", "startTime", "startTimeLocal"):
        raw = item.get(field)
        if raw is None:
            continue
        try:
            if isinstance(raw, (float, int)) or str(raw).isdigit():
                stamp = float(raw)
                moment = datetime.fromtimestamp(stamp / 1000 if stamp > 1e11 else stamp, UTC)
            else:
                if len(str(raw).strip()) <= 10:
                    continue
                moment = datetime.fromisoformat(str(raw).strip())
            if moment.tzinfo:
                candidates = [moment.astimezone(UTC)]
            else:
                # Some exports omit the offset. Compare both clock bases with
                # the activity start rather than blindly applying a UTC shift.
                candidates = []
                if field != "startTimeGMT":
                    local_start = activity.get("startTimeLocal")
                    if local_start:
                        local = datetime.fromisoformat(local_start).replace(tzinfo=None)
                        candidates.append(session.astimezone(UTC) + (moment - local))
                    else:
                        candidates.append(moment.replace(tzinfo=session.tzinfo).astimezone(UTC))
                if field != "startTimeLocal":
                    candidates.append(moment.replace(tzinfo=UTC))
            elapsed = number(activity.get("elapsedDuration"))
            limit = elapsed + 60 if elapsed else 24 * 3600
            valid = [t for t in candidates if -5 <= (t - session).total_seconds() <= limit]
            if valid:
                closest = min(valid, key=lambda t: abs(t - session))
                return closest.astimezone(session.tzinfo).strftime("%H:%M:%S")
        except (ValueError, TypeError, OverflowError, OSError):
            continue
    return None


def active_sets(payload, activity=None, session=None):
    entries = payload.get("exerciseSets") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("Unexpected Garmin exercise set response")
    counts = Counter()
    order = 0
    for item in entries:
        if str(item.get("setType")).upper() != "ACTIVE":
            continue
        name = exercise_name(item)
        counts[name] += 1
        order += 1
        grams = number(item.get("weight"))
        clock = set_clock(item, activity, session) if session is not None else None
        yield {
            **({"Set Time": clock} if clock else {}),
            "Exercise": name, "Order": order, "Set": counts[name],
            "Weight (lb)": round(grams / 453.59237, 2) if grams is not None else None,
            "Reps": number(item.get("repetitionCount")),
            "Duration (s)": number(item.get("duration")),
        }


def prop(key, value):
    kind = TYPES[key]
    if kind in ("rich_text", "title"):
        value = [{"text": {"content": value[:2000]}}] if value else []
    elif kind == "select":
        value = {"name": value}
    elif kind == "date":
        value = {"start": value}
    return {kind: value}


def write(notion, db, existing, values):
    changes = {}
    for name, value in values.items():
        if existing and get_prop(existing["properties"], name, TYPES[name]) == value:
            continue
        changes[name] = prop(name, value)
    if not changes:
        return "unchanged"
    time.sleep(0.36)
    for attempt in range(4):
        try:
            if existing:
                notion.pages.update(page_id=existing["id"], properties=changes)
                return "updated"
            notion.pages.create(parent={"database_id": db}, properties=changes)
            return "created"
        except Exception as error:
            if getattr(error, "status", None) != 429 or attempt == 3:
                raise
            time.sleep(2 ** (attempt + 1))


def sync_one(garmin, notion, db, activity, date, totals, include_clock=False):
    aid = str(activity["activityId"])
    link = "https://connect.garmin.com/modern/activity/" + aid
    sets = list(active_sets(garmin.get_activity_exercise_sets(int(aid)), activity, date if include_clock else None))
    if not sets:
        logger.warning("No active sets for Garmin activity %s. Check the sets in Garmin Connect.", aid)
        return
    ratings = evaluation(activity)
    if len(ratings) < 2:
        try:
            ratings = evaluation(garmin.get_activity(int(aid)) or {}, activity)
        except Exception as error:
            logger.warning("Session rating unavailable (%s). Continuing with sets.", type(error).__name__)
    pages = fetch_all_pages(notion, db, {"property": "Garmin Set Key",
                                        "rich_text": {"starts_with": aid + ":"}})
    existing = {}
    for page in pages:
        props = page["properties"]
        key = get_prop(props, "Garmin Set Key", "rich_text")
        if key in existing:
            raise ValueError("Duplicate Garmin Set Key")
        existing[key] = page
    for row in sets:
        key = f"{aid}:{row['Order']}"
        page = existing.pop(key, None)
        if page and get_prop(page["properties"], "Source", "select") != "Garmin":
            totals["protected"] += 1
            continue
        if include_clock:
            totals["timed" if "Set Time" in row else "untimed"] += 1
        values = {
            **row, **ratings, "Date": date.date().isoformat(),
            "Session": activity.get("activityName") or "Strength Training",
            "Garmin Link": link, "Garmin Set Key": key, "Source": "Garmin",
        }
        totals[write(notion, db, page, values)] += 1
    if existing:
        logger.warning("Activity %s has %d extra rows. Review removed sets in Notion.", aid, len(existing))


def sync_strength(garmin, notion, settings, activities=None):
    db = settings.strength_db_id
    schema = notion.databases.retrieve(database_id=db)["properties"]
    include_clock = schema.get("Set Time", {}).get("type") == "rich_text"
    if not include_clock:
        logger.info("For individual start times, add Set Time as a Text property in Strength Sets.")
    invalid = [f"{name} ({kind})" for name, kind in FIELDS.items()
               if schema.get(name, {}).get("type") != kind]
    if invalid:
        logger.error("Fix Strength Sets columns before importing: %s", ", ".join(invalid))
        raise ValueError("Invalid Strength Sets database")
    start = datetime.now(settings.timezone).date() - timedelta(days=settings.strength_days - 1)
    totals = Counter()
    seen = set()
    if activities is None:
        activities = garmin.get_activities(0, settings.fetch_limit)
    for activity in activities:
        kind = (activity.get("activityType") or {}).get("typeKey")
        aid = activity.get("activityId")
        if kind not in ("strength_training", "strength") or not aid or aid in seen:
            continue
        try:
            date = gmt_to_local(activity["startTimeGMT"], settings.timezone)
            if date.date() < start:
                continue
            seen.add(aid)
            sync_one(garmin, notion, db, activity, date, totals, include_clock)
        except Exception as error:
            logger.error("Strength activity %s failed (%s).", aid, type(error).__name__)
            totals["failed"] += 1
            if "TooManyRequests" in type(error).__name__ or getattr(error, "status", None) == 429:
                break
    logger.info("Strength Sets: %d sessions, %d created, %d updated, %d unchanged, %d protected.",
                len(seen), totals["created"], totals["updated"], totals["unchanged"], totals["protected"])
    if include_clock:
        logger.info("Set Time: %d reported starts, %d without a usable start.", totals["timed"], totals["untimed"])
    if totals["failed"]:
        raise RuntimeError("Some sessions failed. Retry after checking the logs.")
