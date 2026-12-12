import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

import numpy as np

from automatic_tutor import assess_page
from passage_match import align_passage


def entries(number, text):
    return [{"work": "颜勤礼碑", "number": number + offset, "character": char,
             "ref_id": f"r{number + offset}"} for offset, char in enumerate(text)]


class PassageMatchTests(unittest.TestCase):
    def test_repeated_glyph_uses_surrounding_text(self):
        source = entries(8, "好屬文") + entries(1366, "不幸短命通明好屬文項")
        status, found = align_passage("通明好屬文項", source)
        self.assertEqual(status, "matched")
        self.assertEqual([entry["number"] for entry in found.values()], list(range(1370, 1376)))

    def test_omission_and_wrong_reading_never_get_a_reference(self):
        source = entries(1366, "不幸短命通明好屬文項")
        status, found = align_passage("不幸短通日好屬文項", source)
        self.assertEqual(status, "matched")
        self.assertEqual(found[3]["number"], 1370)
        self.assertNotIn(4, found)
        self.assertEqual(found[5]["number"], 1372)

    def test_equally_plausible_passages_do_not_pick_first(self):
        source = entries(10, "不幸短命") + entries(20, "不幸短命")
        self.assertEqual(align_passage("不幸短命", source), ("ambiguous", {}))

    def test_one_glyph_is_insufficient_to_locate_a_page(self):
        self.assertEqual(align_passage([None, "不", None], entries(10, "不幸短命")), ("unresolved", {}))

    def test_page_uses_exact_ids_and_records_missing_crop(self):
        source = entries(1366, "不幸短命") + entries(1540, "不")
        source[1]["ref_id"] = None
        crop = np.full((60, 60, 3), 255, np.uint8)
        items = [(char, (0, 0, 60, 60), crop) for char in "不幸短命"]
        with TemporaryDirectory() as temporary, patch('automatic_tutor.evaluate', return_value={}) as evaluate:
            root = Path(temporary)
            (root / "numbered-glyphs.json").write_text(json.dumps(source), "utf-8")
            library = Mock(root=root)
            library.load.return_value = crop, "故宫博物院"
            verify = Mock(side_effect=list("不幸短命"))
            folder = root / "session"
            result = list(assess_page(crop, "颜勤礼碑", folder, library, "local", Event(),
                                      recognize=lambda _: items, verify=verify, whole_page=True))
            library.find.assert_not_called()
            self.assertEqual([call.args[0] for call in library.load.call_args_list],
                             ["r1366", "r1368", "r1369"])
            self.assertEqual(verify.call_count, 4)
            self.assertIsNone(evaluate.call_args_list[1].args[1])
            self.assertEqual(result[1]["reference_resolution"], "passage_missing")
            self.assertEqual(result[1]["reference_number"], 1367)
            self.assertEqual(json.loads((folder / "passage.json").read_text("utf-8"))["status"], "matched")

