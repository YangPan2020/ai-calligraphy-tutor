"""Align independently confirmed handwriting to one numbered source passage."""
from collections import defaultdict
import json
from pathlib import Path
from .numbered_reference import numbered_index


def load_passage_entries(root, work):
    path = numbered_index(Path(root), work)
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


def expected_passage_entries(readings, entries, matched):
    """Suggest a position when two nearby anchors agree on a continuous run."""
    by_number = {entry['number']: entry for entry in entries}
    suggestions = {}
    for i in range(len(readings)):
        if i in matched:
            continue
        anchors = sorted((j for j in matched if abs(j-i) <= 4),key=lambda j:abs(j-i))
        if len(anchors) < 2:
            continue
        offsets = {matched[j]['number']-j for j in anchors}
        if len(offsets) != 1:
            continue
        entry = by_number.get(i+offsets.pop())
        if entry and entry.get('ref_id') and entry.get('character'):
            suggestions[i] = entry
    return suggestions


def nearby_reference_hints(readings, entries, matched):
    """Find same-character candidates near trusted anchors, never score from these hints."""
    anchors = sorted((i, entry['page']) for i, entry in matched.items()
                     if type(entry.get('page')) is int)
    if len(anchors) < 2:
        return {}
    by_char = defaultdict(list)
    for entry in entries:
        if entry.get('character') and type(entry.get('page')) is int:
            by_char[entry['character']].append(entry)
    hints = {}
    for i, (candidate, reading) in enumerate(readings):
        if i in matched:
            continue
        neighbors = sorted(anchors, key=lambda anchor: abs(anchor[0] - i))[:2]
        if abs(neighbors[1][0] - i) > 4:
            continue
        pages = {page for _, page in neighbors}
        if max(pages) - min(pages) > 1:
            continue
        found = [entry for char in {candidate, reading} - {None, ''}
                 for entry in by_char[char]
                 if min(abs(entry['page'] - page) for page in pages) <= 1]
        if found:
            hints[i] = sorted(found, key=lambda entry: (
                min(abs(entry['page'] - page) for page in pages), entry['number']))
    return hints

