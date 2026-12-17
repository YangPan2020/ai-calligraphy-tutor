"""Retrieve explicit profile-linked source notes for local evidence assembly."""
import json
from .paths import PROJECT_ROOT

SOURCE_NOTES = PROJECT_ROOT / "knowledge" / "sources.json"


def lookup(profile_id):
    with SOURCE_NOTES.open(encoding="utf-8") as file:
        records = json.load(file)
    return [record for record in records if record["profile_id"] == profile_id]
