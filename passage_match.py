"""Align independently confirmed handwriting to one numbered source passage."""
from collections import defaultdict
import json
from pathlib import Path


def load_passage_entries(root, work):
    path = Path(root) / "numbered-glyphs.json"
    if not path.is_file():
        return []
    return [entry for entry in json.loads(path.read_text("utf-8")) if entry["work"] == work and not entry.get("passage_excluded")]


def align_passage(readings, entries):
    """Return a passage decision and the numbered entry for each supported reading.

    A short omission can separate anchors. Substitutions and blank readings are
    never assigned a glyph. Close competing alignments are treated as ambiguous.
    """
    positions = defaultdict(list)
    for entry in sorted(entries, key=lambda entry: entry["number"]):
        if entry.get("character"):
            positions[entry["character"]].append(entry["number"])
    states = {}
    for index, character in enumerate(readings):
        for number in positions.get(character, ()):
            paths = [(6, ((index, number),))]
            for previous_index in range(max(0, index - 4), index):
                for previous_number in range(number - 7, number):
                    skipped_readings = index - previous_index - 1
                    skipped_entries = number - previous_number - 1
                    if skipped_readings + skipped_entries > 6:
                        continue
                    gain = 6 - skipped_readings - skipped_entries
                    if not skipped_readings and not skipped_entries:
                        gain += 2
                    for score, path in states.get((previous_index, previous_number), ()):
                        paths.append((score + gain, path + ((index, number),)))
            # Keep a competing predecessor when two paths merge at the same anchor.
            paths.sort(reverse=True)
            states[index, number] = paths[:2]
    confirmed = sum(bool(char) for char in readings)
    candidates = sorted(
        (candidate for paths in states.values() for candidate in paths
         if len(candidate[1]) >= max(3, (confirmed + 1) // 2)),
        reverse=True,
    )
    if not candidates:
        return "unresolved", {}
    best_score, best_path = candidates[0]
    selected = dict(best_path)
    for score, path in candidates[1:]:
        if score < best_score - 3:
            break
        other = dict(path)
        if not any(other.get(index) == number for index, number in best_path):
            return "ambiguous", {}
        for index in selected.keys() & other.keys():
            if selected[index] != other[index]:
                del selected[index]
    by_number = {entry["number"]: entry for entry in entries}
    return "matched", {index: by_number[number] for index, number in selected.items()}

