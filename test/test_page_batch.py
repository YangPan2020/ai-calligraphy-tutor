import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

import cv2
import numpy as np

from calligraphy_tutor.automatic_tutor import assess_page, recognize_page, valid_glyphs


class PageBatchTests(unittest.TestCase):
    def test_batch_recovers_a_detached_stroke_outside_the_model_box(self):
        page = np.full((250,400,3),242,np.uint8)
        cv2.rectangle(page,(90,60),(137,153),(27,27,27),8)
        cv2.line(page,(165,63),(165,147),(23,23,23),9)
        cv2.rectangle(page,(218,60),(284,153),(27,27,27),8)
        def box(x,y,right,bottom):
            return [round(x*1000/400),round(y*1000/250),round(right*1000/400),round(bottom*1000/250)]
        detections = [{'char':'訓','box':box(75,48,155,162)},
                      {'char':'日','box':box(209,49,292,161)}]
        items = list(valid_glyphs(page,detections,whole_page=True))
        self.assertEqual(len(items),2)
        _,(x,y,right,bottom),crop = items[0]
        self.assertGreater(right,170)
        self.assertLess(right,210)
        np.testing.assert_array_equal(crop,page[y:bottom,x:right])

    def test_batch_flags_ink_cut_off_by_the_camera_before_reading_or_scoring(self):
        page = np.full((180,240,3),245,np.uint8)
        cv2.rectangle(page,(65,-12),(117,75),(15,15,15),8)
        box = (45,0,136,95)
        crop = page[:95,45:136]
        with TemporaryDirectory() as directory, patch('calligraphy_tutor.automatic_tutor.evaluate') as evaluate:
            from unittest.mock import Mock
            library = Mock(root=Path(directory))
            verify = Mock(return_value='日')
            items = list(assess_page(page,'颜勤礼碑',Path(directory)/'batch',library,'local',Event(),
                                     recognize=lambda _: [('日',box,crop)],verify=verify,whole_page=True))
            verify.assert_not_called()
            evaluate.assert_not_called()
            self.assertTrue((items[0]['folder']/'final.jpg').is_file())
        self.assertFalse(items[0]['confirmed'])
        self.assertEqual(items[0]['report']['clipped_edges'],['上'])

    def test_qwen4_page_uses_specialist_boxes_and_verification_with_qwen4_review(self):
        crop = np.full((60, 60, 3), 255, np.uint8)
        selection = 'qwen4:35b-a3b'
        with TemporaryDirectory() as directory, \
             patch('calligraphy_tutor.automatic_tutor.recognize_page', return_value=[('書', (0, 0, 60, 60), crop)]) as detect, \
             patch('calligraphy_tutor.automatic_tutor.verify_character', return_value='書') as verify, \
             patch('calligraphy_tutor.automatic_tutor.evaluate', return_value={}) as evaluate:
            from unittest.mock import Mock
            library = Mock(root=Path(directory))
            library.find.return_value = []
            items = list(assess_page(crop, '颜勤礼碑', Path(directory)/'session', library,
                                     selection, Event(), whole_page=True))
        self.assertEqual(len(items), 1)
        self.assertEqual(detect.call_args.args[1], 'qwen3-vl:4b-instruct')
        self.assertEqual(verify.call_args.args[1], 'qwen3-vl:4b-instruct')
        self.assertEqual(evaluate.call_args.args[7], selection)

    def test_wen_variant_preserves_identity_but_a_water_radical_is_incomplete(self):
        from calligraphy_tutor.automatic_tutor import same_character
        self.assertTrue(same_character('温','溫'))
        for fragment in ('氵','一','日',None):
            self.assertFalse(same_character('温',fragment))

    def test_unconfirmed_live_crop_does_not_start_evaluation(self):
        crop = np.full((60,60,3),255,np.uint8)
        with TemporaryDirectory() as directory, patch('calligraphy_tutor.automatic_tutor.evaluate') as evaluate:
            result = list(assess_page(crop,'颜勤礼碑',Path(directory)/'attempt',None,'local',Event(),
                                      recognize=lambda _: [('頒',(0,0,60,60),crop)],verify=lambda _: '詮',
                                      selection={'character':'頒','number':1456},tracking={'ink_events':2}))
            evaluate.assert_not_called()
            self.assertEqual(result[0]['report']['status'],'LIVE_GLYPH_UNCONFIRMED')
            self.assertTrue((result[0]['folder']/'final.jpg').is_file())

    def test_page_batch_keeps_repeated_characters_and_sorts_vertically(self):
        page = np.zeros((480,640,3),np.uint8)
        crop = page[:70,:70]
        items = [('人',(90,240,159,310),crop),('十',(390,260,459,330),crop),
                 ('大',(95,100,164,170),crop),('十',(396,110,465,180),crop)]
        with patch('calligraphy_tutor.automatic_tutor.image_query',return_value='{"items":[]}') as call:
            with patch('calligraphy_tutor.automatic_tutor.valid_glyphs',return_value=items):
                ordered = recognize_page(page,'local',whole_page=True)
        self.assertEqual([item[0] for item in ordered],['十','十','大','人'])
        self.assertEqual([item[1][1] for item in ordered],[110,260,100,240])
        self.assertIn('40',call.call_args.args[1])

    def test_full_detection_retries_saturated_page_in_two_overlapping_parts(self):
        page = np.zeros((480,640,3),np.uint8)
        crop = page[:70,:70]
        page_items = [('人',(90,240,159,310),crop)]
        left_items = [('人',(90,240,159,310),crop)]
        right_items = [('十',(98,120,177,195),crop)]
        with patch('calligraphy_tutor.automatic_tutor.image_query',side_effect=['{"items":['+','.join('{}' for _ in range(40))+']}','{"items":[]}','{"items":[]}']) as call:
            with patch('calligraphy_tutor.automatic_tutor.valid_glyphs',side_effect=[page_items,left_items,right_items]):
                ordered = recognize_page(page,'local',whole_page=True)
        self.assertEqual(call.call_count,3)
        self.assertEqual([item[0] for item in ordered],['十','人'])
        self.assertGreater(ordered[0][1][0],320)
