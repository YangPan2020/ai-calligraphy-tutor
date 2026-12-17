import unittest

import cv2
import numpy as np

from calligraphy_tutor.automatic_tutor import live_ocr_crop
from calligraphy_tutor.writing_tracker import WritingTracker


class LiveCharacterTests(unittest.TestCase):
    def test_padding_keeps_camera_pixels_and_proportions(self):
        crop = np.full((21,35,3),218,np.uint8)
        crop[5:15,7:10] = 12
        padded = live_ocr_crop(crop)
        self.assertEqual(padded.shape,(51,51,3))
        np.testing.assert_array_equal(padded[15:36,8:43],crop)
        self.assertTrue(np.all(padded[:15] == 255))

    def test_moving_holder_then_withdrawal_submits_clean_glyph_once(self):
        base = np.full((264,352,3),235,np.uint8)
        cv2.putText(base,'H',(35,103),0,1.4,(16,16,16),5)
        hand = base.copy()
        cv2.ellipse(hand,(210,150),(27,17),0,0,360,(125,144,202),-1)
        cv2.line(hand,(182,125),(240,157),(25,54,97),6)
        cv2.line(hand,(174,122),(183,126),(10,10,10),3)
        written = base.copy()
        cv2.putText(written,'H',(156,146),0,1.5,(16,16,16),6)
        tracker = WritingTracker()
        frames = [base]*7+[hand]*4+[written]*12+[hand]*2+[written]*12
        updates = [tracker.update(frame,i/10) for i,frame in enumerate(frames)]
        done = [u for u in updates if u.completed]
        self.assertTrue(tracker.settled.had_hand)
        self.assertEqual(len(done),1)
        self.assertEqual(done[0].finish_event,'settled_glyph')
        x,y,w,h = done[0].glyph
        self.assertTrue(x<=162<x+w and y<=143<y+h)
        self.assertLess(w,50)

    def test_clipped_dark_sleeve_does_not_submit(self):
        blank = np.full((264,352,3),230,np.uint8)
        frame = blank.copy()
        frame[170:240,270:337] = (125,144,202)
        frame[190:,295:] = 12
        tracker = WritingTracker()
        updates = [tracker.update(f,i/10) for i,f in enumerate([blank]*6+[frame]*18+[blank]*15)]
        self.assertFalse(any(u.completed for u in updates))

    def test_second_copy_of_same_glyph_is_captured_at_its_new_position(self):
        from calligraphy_tutor.settled_glyph import SettledGlyphDetector

        detector = SettledGlyphDetector()
        page = np.full((264,352,3),235,np.uint8)
        skin = np.zeros(page.shape[:2],np.uint8)
        for _ in range(5):
            detector.update(page,skin)
        for y in (85,155):
            cv2.putText(page,'H',(130,y),0,1.5,(16,16,16),6)
            events = [result for _ in range(10) if (result := detector.update(page,skin))]
            self.assertEqual(len(events),1)
            self.assertLess(abs(y-(events[0][0][1]+events[0][0][3])),12)

    def test_brief_occlusion_cannot_make_old_glyph_new(self):
        from calligraphy_tutor.settled_glyph import SettledGlyphDetector

        detector = SettledGlyphDetector()
        page = np.full((264,352,3),235,np.uint8)
        cv2.putText(page,'H',(200,95),0,1.5,(16,16,16),6)
        skin = np.zeros(page.shape[:2],np.uint8)
        for _ in range(6):
            self.assertIsNone(detector.update(page,skin))
        exposed = page.copy()
        exposed[50:108,197:250] = 235
        self.assertIsNone(detector.update(exposed,skin))
        for _ in range(8):
            self.assertIsNone(detector.update(page,skin))
        written = page.copy()
        cv2.putText(written,'H',(115,95),0,1.5,(16,16,16),6)
        events = [glyph for _ in range(10) if (glyph := detector.update(written,skin))]
        self.assertEqual(len(events),1)
        self.assertLess(events[0][0][0],150)
