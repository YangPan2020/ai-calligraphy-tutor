"""Read completed local practice reports, including reports from V0.3."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
from tempfile import NamedTemporaryFile


def read_json_object(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def merge_practice_record(captured, report):
    if report.get('status') == 'PENDING':
        report = {}
    record = {**captured, **report}
    if report and 'error' not in report:
        record.pop('error', None)
    if captured and not record.get('reference_source'):
        record['reference_source'] = captured.get('reference_source', '')
    return record


def practice_history(root, work=None, character=None):
    root = root.resolve()
    folders = {}
    for pattern in ("*/report.json", "*/attempts/*/report.json", "*/attempts/*/capture.json"):
        for path in root.glob(pattern):
            if path.resolve().is_relative_to(root):
                folders.setdefault(path.parent, set()).add(path.name)
    records = []
    for folder, filenames in folders.items():
        captured = read_json_object(folder / "capture.json") if "capture.json" in filenames else {}
        report = read_json_object(folder / "report.json") if "report.json" in filenames else {}
        report = merge_practice_record(captured, report)
        if not report:
            continue
        if (not report.get("work") or not report.get("character")
                or (work is not None and report["work"] != work)
                or (character is not None and report["character"] != character)):
            continue
        created = report.get("created_at") or folder.relative_to(root).parts[0]
        records.append((created, folder, report))
    return sorted(records, key=lambda row: (row[0], str(row[1])), reverse=True)


def recent_live_practice(root, limit=30):
    """Use capture metadata to find live attempts, including pre-marker archives."""
    root = root.resolve()
    paths = (path for path in root.glob('*/attempts/*/capture.json')
             if path.resolve().is_relative_to(root))
    def order(path):
        attempt = path.parent.name
        return (path.parents[2].name, int(attempt) if attempt.isdecimal() else -1, attempt)
    rows = {}
    for path in sorted(paths, key=order, reverse=True):
        captured = read_json_object(path)
        if not (captured.get('live_practice') or (path.parents[2] / 'tracking.json').is_file()):
            continue
        record = merge_practice_record(captured, read_json_object(path.with_name('report.json')))
        if record.get('work') and record.get('character'):
            rows[path.parent] = record
            if len(rows) == limit:
                break
    return rows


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
    if not any((folder / name).is_file() for name in ("report.json", "capture.json")):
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
