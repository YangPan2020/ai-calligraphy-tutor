"""Retrieve explicit profile-linked source notes for local evidence assembly."""
import json
from pathlib import Path

SOURCE_NOTES = Path(__file__).resolve().parent / "knowledge" / "sources.json"


def lookup(profile_id):
    with SOURCE_NOTES.open(encoding="utf-8") as file:
        records = json.load(file)
    return [record for record in records if record["profile_id"] == profile_id]
