"""Garmin and Notion client initialization."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from garminconnect import Garmin as GarminClient
from notion_client import Client as NotionClient

from garmin_to_notion.config import Settings


@dataclass
class Clients:
    garmin: GarminClient
    notion: NotionClient


def init_clients(settings: Settings) -> Clients:
    store = Path(os.getenv("GARMIN_TOKENSTORE", "~/.garmin-notion-local")).expanduser()
    if not (store / "garmin_tokens.json").is_file():
        raise SystemExit("Missing Garmin session. Run setup-garmin.cmd for Actions or generate_tokens.py --local.")
    garmin = GarminClient()
    try:
        garmin.login(str(store))
    except Exception as error:
        raise SystemExit(
            f"Garmin session failed ({type(error).__name__}). Check Garmin service availability. "
            "If access expired or was revoked, repeat Garmin setup."
        ) from None
    return Clients(garmin=garmin, notion=NotionClient(auth=settings.notion_token))


def init_notion_only(settings: Settings) -> NotionClient:
    return NotionClient(auth=settings.notion_token)
