import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

import numpy as np

from calligraphy_tutor.automatic_tutor import assess_page
from calligraphy_tutor.passage_match import align_passage, nearby_reference_hints


def entries(number, text):
    return [{"work": "颜勤礼碑", "number": number + offset, "character": char,
             "ref_id": f"r{number + offset}"} for offset, char in enumerate(text)]


class PassageMatchTests(unittest.TestCase):
    def test_nearby_hints_recover_cross_page_out_of_order_and_conflicting_reading(self):
        source = entries(100, '天地玄黃宇宙洪荒')
        for entry in source:
            entry['page'] = 7 if entry['number'] <= 102 else 8
        source[3]['ref_id'] = None
        readings = [('天','天'), ('地','地'), ('黃','黃'), ('玄','玄'),
                    ('宇','宇'), ('宙','宙'), ('洪','洪'), ('夢','荒')]
        matched = {i: source[j] for i,j in [(0,0), (1,1), (3,2), (4,4), (5,5), (6,6)]}
        hints = nearby_reference_hints(readings, source, matched)
        self.assertEqual(hints[2], [source[3]])
        self.assertIsNone(hints[2][0]['ref_id'])
        self.assertEqual(hints[7], [source[7]])
        self.assertEqual(nearby_reference_hints(readings, source, {6: source[6]}), {})

    def test_nearby_hints_keep_multiple_occurrences_and_exclude_distant_pages(self):
        source = entries(1, '天地人人人')
        for entry, page in zip(source, (5,5,5,6,9)):
            entry['page'] = page
        hints = nearby_reference_hints([('天','天'), ('地','地'), ('人','人')], source,
                                       {0: source[0], 1: source[1]})
        self.assertEqual([e['number'] for e in hints[2]], [3,4])

    def test_unique_candidate_can_have_visual_overlay_without_scoring_reference(self):
        from test.tutor_smoke import glyph
        crop = glyph(190)
        with TemporaryDirectory() as temporary, patch('calligraphy_tutor.automatic_tutor.evaluate', return_value={}) as review, \
             patch('calligraphy_tutor.automatic_tutor.verify_against_reference', return_value=False):
            root = Path(temporary)
            library = Mock(root=root)
            library.load.return_value = (glyph(171), 'fixture')
            source = entries(10, '天地玄黃')
            for entry in source:
                entry['page'] = 7
            for extra in ([], [{**source[-1], 'number': 99, 'page': 8}]):
                (root/'numbered-glyphs.json').write_text(json.dumps(source+extra), 'utf-8')
                items = [(c, (0, 0, 360, 360), crop) for c in '天地玄黃']
                results = list(assess_page(crop, '颜勤礼碑', root/f'case-{len(extra)}', library,
                                           'local', Event(), recognize=lambda _: items,
                                           verify=Mock(side_effect=list('天地玄王')), whole_page=True))
                item = results[-1]
                self.assertFalse(item['has_reference'])
                self.assertIsNone(review.call_args.args[1])
                self.assertFalse((item['folder']/'overlay.jpg').exists())
                self.assertEqual((item['folder']/'nearby-overlay.jpg').is_file(), not extra)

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
        with TemporaryDirectory() as temporary, patch('calligraphy_tutor.automatic_tutor.evaluate', return_value={}) as evaluate:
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



    def test_full_page_keeps_first_confirmed_copy_in_first_seen_order(self):
        crop = np.full((60, 60, 3), 255, np.uint8)
        items = [(char, (i, 0, i + 60, 60), crop)
                 for i, char in enumerate("不幸不短幸命")]
        with TemporaryDirectory() as temporary, patch('calligraphy_tutor.automatic_tutor.evaluate', return_value={}):
            root = Path(temporary)
            source = entries(1366, "不幸短命")
            (root / "numbered-glyphs.json").write_text(json.dumps(source), "utf-8")
            library = Mock(root=root)
            library.load.return_value = crop, "故宫博物院"
            folder = root / "session"
            verify = Mock(side_effect=list("不辛短幸命"))
            result = list(assess_page(crop, "颜勤礼碑", folder, library, "local", Event(),
                                      recognize=lambda _: items, verify=verify, whole_page=True))
            self.assertEqual(verify.call_count, 5)
            self.assertEqual([item["char"] for item in result], list("不幸短命"))
            self.assertEqual([item["box"][0] for item in result], [0, 4, 3, 5])
            self.assertEqual([item["reference_number"] for item in result], list(range(1366, 1370)))
            self.assertTrue(all(item["total"] == 4 and item["detection_count"] == 6 for item in result))
            passage = json.loads((folder / "passage.json").read_text("utf-8"))
            self.assertEqual(len(passage["observations"]), 6)
            self.assertEqual([item["capture_index"] for item in passage["glyphs"]], [1, 5, 4, 6])

    def test_full_page_without_numbered_index_keeps_unconfirmed_first_crop(self):
        crop = np.full((60, 60, 3), 255, np.uint8)
        items = [("幸", (i, 0, i + 60, 60), crop) for i in range(2)]
        with TemporaryDirectory() as temporary, patch('calligraphy_tutor.automatic_tutor.evaluate', return_value={}):
            root = Path(temporary)
            library = Mock(root=root)
            result = list(assess_page(crop, "颜勤礼碑", root / "session", library, "local", Event(),
                                      recognize=lambda _: items, verify=lambda _: "辛", whole_page=True))
            self.assertEqual(len(result), 1)
            self.assertFalse(result[0]["confirmed"])
            self.assertEqual(result[0]["box"][0], 0)
            library.find.assert_not_called()

    def test_context_rechecks_conflicting_readings_at_a_numbered_position(self):
        from test.tutor_smoke import glyph
        crop = glyph(190)
        source = entries(65,'懿文碩學為')
        with TemporaryDirectory() as directory:
            root = Path(directory)
            library = Mock(root=root)
            library.load.return_value = (crop,'fixture')
            (root/'numbered-glyphs.json').write_text(json.dumps(source),'utf-8')
            items = [(c,(0,0,360,360),crop) for c in '懿文頑學為']
            with patch('calligraphy_tutor.automatic_tutor.evaluate', return_value={}), patch(
                    'calligraphy_tutor.automatic_tutor.verify_against_reference',return_value=True) as verify:
                results = list(assess_page(crop,'颜勤礼碑',root/'session',library,'local',Event(),
                    recognize=lambda _: items,verify=Mock(side_effect=list('懿文頌學為')),
                    whole_page=True))
            result = results[2]
            self.assertEqual(result['char'],'碩')
            self.assertEqual(result['reference_number'],67)
            self.assertEqual(result['context_review']['reading'],'頌')
            verify.assert_called_once()
