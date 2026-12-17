"""Read completed local practice reports, including reports from V0.3."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3


def practice_history(root, work, character):
    paths = [*root.glob("*/report.json"), *root.glob("*/attempts/*/report.json")]
    records = []
    for path in paths:
        if not path.resolve().is_relative_to(root.resolve()):
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (not isinstance(report, dict) or report.get("status") == "PENDING"
                or report.get("work") != work or report.get("character") != character):
            continue
        created = report.get("created_at") or path.relative_to(root).parts[0]
        records.append((created, path.parent, report))
    return sorted(records, key=lambda row: (row[0], str(row[1])), reverse=True)


def reference_digest(report):
    if report.get("mode") != "exact_reference":
        return None
    return next((asset.get("sha256") for asset in report.get("evidence", [])
                 if asset.get("id") == "R"), None)


def feedback_for_reference(root, work, character, digest):
    """Select the latest teacher note and self-assessment for the exact sample."""
    if root is None or not digest:
        return []
    root = Path(root).resolve()
    database = root / "feedback.sqlite"
    if not database.is_file():
        return []

    notes = {}
    matching_attempts = {}
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True,
                                     timeout=0.1)) as connection:
            for note_id, attempt, role, note in connection.execute(
                "SELECT id, attempt, role, note FROM practice_feedback "
                "WHERE role IN ('teacher', 'learner') ORDER BY id DESC"
            ):
                if role in notes or not note.strip():
                    continue
                if attempt not in matching_attempts:
                    path = (root / attempt / "report.json").resolve()
                    if not path.is_relative_to(root):
                        matching_attempts[attempt] = False
                        continue
                    try:
                        report = json.loads(path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        matching_attempts[attempt] = False
                        continue
                    matching_attempts[attempt] = (
                        isinstance(report, dict)
                        and report.get("status") != "PENDING"
                        and report.get("work") == work
                        and report.get("character") == character
                        and reference_digest(report) == digest
                    )
                if matching_attempts[attempt]:
                    notes[role] = {"id": note_id, "role": role, "note": note.strip()[:120]}
                    if len(notes) == 2:
                        break
    except sqlite3.Error:
        return []
    return [notes[role] for role in ("teacher", "learner") if role in notes]


def compare_reports(previous, current):
    """Calculate changes only for the same image, profile, and algorithm."""
    def version_key(report):
        ref = reference_digest(report)
        version = report.get("geometry_version")
        if not ref or not version:
            return None
        return (report.get("work"), report.get("character"), ref, version,
                report.get("profile_schema_version"))

    key = version_key(previous)
    if key is None or key != version_key(current):
        return None
    before = previous.get("metrics", {}).get("同字对比", {})
    after = current.get("metrics", {}).get("同字对比", {})
    return {name: round(value - before[name], 4) for name, value in after.items()
            if type(value) in (int, float) and type(before.get(name)) in (int, float)}


def add_feedback(root, folder, role, note):
    relative = folder.resolve().relative_to(root.resolve())
    if role not in ("learner", "teacher") or not note.strip():
        raise ValueError("反馈需要角色和文字")
    if not (folder / "report.json").is_file():
        raise ValueError("找不到被评价的练习报告")
    with closing(sqlite3.connect(root / "feedback.sqlite")) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS practice_feedback (
                id INTEGER PRIMARY KEY, attempt TEXT NOT NULL, role TEXT NOT NULL,
                note TEXT NOT NULL, created_at TEXT NOT NULL
            )
        """)
        connection.execute(
            "INSERT INTO practice_feedback(attempt,role,note,created_at) VALUES(?,?,?,?)",
            (relative.as_posix(), role, note.strip(), datetime.now(timezone.utc).isoformat()),
        )


def list_feedback(root, folder):
    relative = folder.resolve().relative_to(root.resolve()).as_posix()
    database = root / "feedback.sqlite"
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute(
            "SELECT role, note, created_at FROM practice_feedback WHERE attempt=? ORDER BY id",
            (relative,),
        ).fetchall()
