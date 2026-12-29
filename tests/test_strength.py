"""Offline checks against simulated Garmin responses and an in-memory Notion table."""
import sys
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

with patch.dict(sys.modules, notion_client=Mock(), garminconnect=Mock()), patch.object(sys, "path", ["src", *sys.path]):
    from garmin_to_notion.syncers.strength import FIELDS, active_sets, evaluation, prop, sync_strength
    from garmin_to_notion.syncers.activities import _build_properties
    from garmin_to_notion.notion_helpers import discover_databases


class StrengthTests(unittest.TestCase):
    def setUp(self):
        pause = patch("time.sleep")
        pause.start()
        self.addCleanup(pause.stop)
        self.config = SimpleNamespace(strength_db_id="db", timezone=UTC, strength_days=30, fetch_limit=100)
        self.g = Mock()
        self.n = Mock()
        self.n.databases.retrieve.return_value = {"properties": {k: {"type": t} for k,t in FIELDS.items()}}
        self.activity = dict(activityId=111, startTimeGMT=datetime.now(UTC).isoformat(),
                             activityType={"typeKey":"strength_training"}, activityName="Push")
        self.g.get_activities.return_value = [self.activity, self.activity,
            dict(self.activity, activityId=112, startTimeGMT="2018-01-01 09:00:00"),
            dict(self.activity, activityId=113, activityType={"typeKey":"running"})]
        self.g.get_activity.return_value = {"summaryDTO":{"directWorkoutFeel":0, "directWorkoutRpe":8}}
        self.lift = dict(setType="ACTIVE", weight=61235, repetitionCount=8, duration=28.5,
                         exercises=[{"name":"BENCH_PRESS","probability":0.9},{"name":"FLY","probability":0.1}])
        self.g.get_activity_exercise_sets.return_value = {"exerciseSets":[
            self.lift, {"setType":"REST"}, dict(self.lift, repetitionCount=6),
            dict(setType="ACTIVE", exercises=[{"category":"PLANK"}], duration=30, weight=0)]}
        self.rows = {"manual":{"id":"manual","properties":{
            "Exercise":prop("Exercise","Bench Press"), "Date":prop("Date", self.activity["startTimeGMT"][:10]),
            "Source":prop("Source","Manual")}}}
        def query(database_id, filter, **kwargs):
            prefix=filter["rich_text"]["starts_with"]
            return {"results":[r for r in self.rows.values() if r["id"].startswith(prefix)]}
        def create(parent,properties):
            key=properties["Garmin Set Key"]["rich_text"][0]["text"]["content"]
            self.assertNotIn(key,self.rows)
            self.rows[key]={"id":key,"properties":properties}
        def update(page_id, properties):
            self.rows[page_id]["properties"].update(properties)
        self.n.databases.query.side_effect=query
        self.n.pages.create.side_effect=create
        self.n.pages.update.side_effect=update

    def sync(self):
        sync_strength(self.g,self.n,self.config)

    def test_sets(self):
        self.sync()
        self.g.get_activity_exercise_sets.assert_called_once_with(111)
        self.assertEqual(len(self.rows),4)
        a,b,c=[self.rows["111:"+str(i)]["properties"] for i in (1,2,3)]
        self.assertEqual(a["Exercise"],prop("Exercise","Bench Press"))
        self.assertEqual(a["Weight (lb)"]["number"],135)
        self.assertEqual(a["Session Feel"],prop("Session Feel","Very weak"))
        self.assertEqual(a["Session RPE"]["number"],8)
        self.assertEqual(b["Set"]["number"],2)
        self.assertEqual(c["Set"]["number"],1)
        self.assertEqual(c["Duration (s)"]["number"],30)
        self.assertEqual(c["Weight (lb)"]["number"],0)
        self.assertIsNone(c["Reps"]["number"])

    def test_repeat_and_edit(self):
        self.sync()
        self.sync()
        self.n.pages.update.assert_not_called()
        self.lift["repetitionCount"]=12
        self.sync()
        self.n.pages.update.assert_called_once_with(page_id="111:1", properties={"Reps":{"number":12}})
        self.assertEqual(self.n.pages.create.call_count,3)

    def test_manual_and_notes(self):
        self.sync()
        row=self.rows["111:1"]["properties"]
        row["Source"]=prop("Source","Manual")
        row["Notes"]="Keep"
        self.lift["repetitionCount"]=12
        self.sync()
        self.assertEqual(row["Reps"]["number"],8)
        self.assertEqual(row["Notes"],"Keep")
        self.assertEqual(len(self.rows["manual"]["properties"]),3)

    def test_schema(self):
        del self.n.databases.retrieve.return_value["properties"]["Reps"]
        with self.assertRaises(ValueError):
            self.sync()
        self.n.pages.create.assert_not_called()

    def test_no_ratings(self):
        self.g.get_activity.side_effect=RuntimeError()
        self.sync()
        self.assertNotIn("Session Feel",self.rows["111:1"]["properties"])
        self.assertEqual(evaluation({"directWorkoutRpe":70,"directWorkoutFeel":75}),
                         {"Session RPE":7,"Session Feel":"Strong"})

    def test_missing_load(self):
        self.assertIsNone(next(active_sets([dict(self.lift,weight=-1)]))["Weight (lb)"])

    def test_discovery(self):
        self.n.search.side_effect=[dict(results=[],has_more=True,next_cursor="next"),
            dict(results=[dict(id="db",title=[{"plain_text":"Strength Sets"}])])]
        self.assertEqual(discover_databases(self.n)["strength_db_id"],"db")

    def test_activity_without_pace(self):
        p=_build_properties(dict(self.activity,averageSpeed=None,distance=None,trainingEffectLabel=None),self.config)
        self.assertEqual(p["Type"]["select"]["name"],"Strength")

    def test_second_session(self):
        self.g.get_activities.return_value.append(dict(self.activity,activityId=222))
        self.sync()
        self.assertIn("222:1",self.rows)
        self.assertEqual(len(self.rows),7)

    def test_strength_cli(self):
        import os
        with patch.dict(sys.modules, notion_client=Mock(), garminconnect=Mock()), patch.object(sys, "path", ["src", *sys.path]):
            from garmin_to_notion import __main__ as cli, clients
            ids = dict.fromkeys(["NOTION_DB_ID", "NOTION_STEPS_DB_ID", "NOTION_SLEEP_DB_ID",
                                 "NOTION_PR_DB_ID", "NOTION_SUMMARY_DB_ID", "NOTION_WORKOUTS_DB_ID",
                                 "NOTION_STRENGTH_DB_ID", "NOTION_TOKEN"],"db")
            with patch.dict(os.environ,ids,clear=True), patch.object(sys,"argv",["app","strength"]), patch.object(cli,"setup_logging"), patch.object(clients,"init_clients",return_value=SimpleNamespace(garmin=self.g,notion=self.n)):
                cli.main()
                self.assertEqual(self.n.pages.create.call_count,3)
                self.g.get_activities.assert_called_once_with(0,1000)
