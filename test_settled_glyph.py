import unittest

import cv2
import numpy as np

from automatic_tutor import live_ocr_crop
from writing_tracker import WritingTracker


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
