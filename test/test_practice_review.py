from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

from calligraphy_tutor.practice_review import write_review, score
from calligraphy_tutor.writing_tracker import WritingTracker


class PracticeReviewTests(unittest.TestCase):
    def test_detached_long_stroke_completes_the_upper_marks(self):
        blank = np.full((264,352,3),240,np.uint8)
        upper = blank.copy()
        cv2.line(upper,(40,107),(45,111),(10,10,10),5)
        cv2.line(upper,(61,115),(47,122),(10,10,10),5)
        cv2.line(upper,(26,118),(33,116),(10,10,10),4)
        full = upper.copy()
        cv2.line(full,(23,132),(75,145),(10,10,10),7)
        tracker = WritingTracker()
        done = []
        for i,frame in enumerate([blank]*7+[upper]*14+[full]*18):
            result = tracker.update(frame,i*.1,expected_aspect=1.3,expected_base=.87)
            if result.completed:
                done.append(result)
        self.assertEqual(len(done),1)
        x,y,_,_ = done[0].glyph
        for u,v in [(40,107),(61,115),(26,118),(75,145)]:
            self.assertTrue(done[0].ink_mask[v-y,u-x])
        self.assertFalse(done[0].ink_mask[128-y,50-x])

    def test_all_records_visible_and_only_verified_scores_summarized(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            valid = dict(work='颜勤礼碑',character='舒',mode='exact_reference',status='CANCELLED',
                         match_score={'version':'shape-v1','value':63},
                         metrics={'习作':{'宽高比':1.12},'参考':{'宽高比':.93}})
            partial = dict(valid,status='LIVE_GLYPH_UNCONFIRMED',character='之',error='<script>bad()</script>')
            self.assertIsNone(score(partial))
            path = write_review([('20261218-190000-auto',folder,partial),
                                 ('2026-12-18 19:21:01',folder,valid)],folder)
            text = path.read_text('utf8')
            self.assertEqual(text.count('<article '),2)
            self.assertIn('1 次有效评分',text)
            self.assertIn('宽高比偏宽',text)
            self.assertIn('识字待确认',text)
            self.assertNotIn('<script>bad()',text)
            self.assertIn('2026-12-18 19:00:00',text)
