import unittest

import cv2
import numpy as np

from calligraphy_tutor.writing_tracker import WritingTracker, find_moving_brush, find_paper, hand_color, isolate_new_ink, sleeve_mask


class WritingTrackerTests(unittest.TestCase):
    def setUp(self):
        self.base = np.full((480,640,3),72,np.uint8)
        self.base[65:440,89:555] = 244
        cv2.putText(self.base,'A',(118,138),cv2.FONT_HERSHEY_SIMPLEX,1.5,(0,0,0),4)
        self.tracker = WritingTracker()

    def feed(self, frame, begin, end, manual=None):
        return [self.tracker.update(frame,idx/10,manual) for idx in range(begin,end)]

    def test_completion_uses_visible_transition_instead_of_time_between_frames(self):
        written = self.base.copy()
        cv2.line(written,(285,240),(377,240),(14,14,14),8)
        cv2.line(written,(337,208),(337,301),(14,14,14),8)
        captures_by_cadence = []
        for step in (.045,.43):
            tracker = WritingTracker()
            captured = []
            for i in range(33):
                frame = self.base if i < 8 else written
                update = tracker.update(frame,i*step,manual=(95,69,450,361))
                if update.completed:
                    captured.append((i,update.finish_event))
            captures_by_cadence.append(captured)
        self.assertEqual(len(captures_by_cadence[0]),1)
        self.assertEqual(captures_by_cadence[0],captures_by_cadence[1])

    def test_isolation_preserves_light_ink_but_leaves_paper_gaps_white(self):
        crop = np.full((24,24,3),248,np.uint8)
        support = np.zeros((24,24),np.uint8)
        support[5:19,5:19] = 1
        crop[6:18,6:18] = 35
        crop[8:16,8:16] = 212
        crop[11:13,11:13] = 248
        result = isolate_new_ink(crop,support)
        self.assertEqual(result[7,7,0],35)
        self.assertTrue(212 <= result[9,9,0] < 255)
        self.assertEqual(result[12,12,0],255)
        self.assertEqual(result[3,3,0],255)

    def test_paper_and_existing_ink(self):
        x,y,w,h = find_paper(self.base)
        self.assertGreater(x,70)
        self.assertGreater(y,50)
        self.assertLess(x+w,575)
        self.assertLess(y+h,460)
        updates = self.feed(self.base,0,55)
        self.assertTrue(all(not event.completed and event.count == 0 for event in updates))

    def test_two_settled_strokes_emit_only_the_recent_glyph_once(self):
        self.feed(self.base,0,8)
        first = self.base.copy()
        cv2.line(first,(290,260),(380,260),(13,13,13),7)
        updates = self.feed(first,8,15)
        self.assertTrue(any(event.tip for event in updates))
        self.assertEqual(updates[-1].count,1)
        second = first.copy()
        cv2.line(second,(332,221),(332,315),(13,13,13),8)
        completed = [event for event in self.feed(second,15,55) if event.completed]
        self.assertEqual(len(completed),1)
        self.assertEqual(completed[0].count,2)
        x,y,w,h = completed[0].glyph
        self.assertGreater(x,240)
        self.assertLessEqual(x,290)
        self.assertGreaterEqual(x+w,380)
        self.assertLessEqual(y,221)
        self.assertGreaterEqual(y+h,315)

    def test_ink_revealed_after_hand_moves_is_not_used_as_baseline(self):
        self.feed(self.base,0,8)
        hidden = self.base.copy()
        hidden[155:358,204:453] = 45
        self.assertTrue(all(not event.completed for event in self.feed(hidden,8,25)))
        written = self.base.copy()
        cv2.line(written,(255,241),(373,263),(15,15,15),9)
        events = self.feed(written,25,55)
        self.assertEqual(sum(event.completed for event in events),1)
        self.assertTrue(any(event.completed and event.count==1 for event in events))

    def test_motion_away_from_ink_does_not_block_ready_or_completion(self):
        written = self.base.copy()
        cv2.line(written,(285,240),(377,240),(14,14,14),8)
        cv2.line(written,(337,208),(337,301),(14,14,14),8)
        updates = []
        for i in range(42):
            frame = (self.base if i < 9 else written).copy()
            if i % 2:
                frame[107:161,146:197] = 175
            updates.append(self.tracker.update(frame,i/10))
        self.assertTrue(any(update.status=='已准备，可以书写。' for update in updates[:9]))
        captured = [update for update in updates if update.completed]
        self.assertEqual(len(captured),1)
        self.assertGreater(captured[0].glyph[0],250)

    def test_dark_moving_tip_is_linked_to_the_right_hand(self):
        first = np.full((128,200,3),230,np.uint8)
        first[48:103,12:52]=(74,102,167)
        first[38:73,130:163]=(74,102,167)
        second = first.copy()
        second[38:73,130:163]=230
        second[42:80,135:168]=(74,102,167)
        cv2.circle(second,(117,67),3,(20,20,20),-1)
        old = cv2.cvtColor(first,cv2.COLOR_BGR2GRAY)
        new = cv2.cvtColor(second,cv2.COLOR_BGR2GRAY)
        moving = (cv2.absdiff(old,new)>21).astype('uint8')
        self.assertEqual(find_moving_brush(new,old,moving,hand_color(second),None,46),(117,67))
        self.assertIsNone(find_moving_brush(new,new,np.zeros_like(moving),hand_color(second),None,46))

    def test_wrist_direction_rejects_black_sleeve(self):
        previous = np.full((150,240,3),235,np.uint8)
        previous[60:116,15:43]=(95,119,190)
        previous[53:99,138:171]=(95,119,190)
        current = previous.copy()
        current[53:99,138:171]=235
        current[58:109,130:169]=(95,119,190)
        current[70:125,174:224]=(20,20,20)
        cv2.circle(current,(115,78),4,(18,18,18),-1)
        old = cv2.cvtColor(previous,cv2.COLOR_BGR2GRAY)
        gray = cv2.cvtColor(current,cv2.COLOR_BGR2GRAY)
        moving = (cv2.absdiff(gray,old)>21).astype('uint8')
        skin = hand_color(current)
        sleeve = sleeve_mask(gray,skin,62)
        self.assertTrue(sleeve[99,200])
        self.assertFalse(sleeve[78,115])
        self.assertEqual(find_moving_brush(gray,old,moving,skin,None,62,sleeve),(115,78))

    def test_stationary_brush_lifted_without_ink_is_not_submitted(self):
        self.feed(self.base,0,8)
        hover = self.base.copy()
        cv2.circle(hover,(294,243),4,(10,10,10),-1)
        self.feed(hover,8,15)
        finished = self.feed(self.base,15,45)
        self.assertFalse(any(event.completed for event in finished))

    def test_skin_colored_foreground_does_not_create_a_stroke(self):
        self.feed(self.base,0,8)
        covered = self.base.copy()
        for x in (240,271,311):
            cv2.line(covered,(x,193),(x+45,299),(74,99,157),13)
        updates = self.feed(covered,8,32) + self.feed(self.base,32,50)
        self.assertFalse(any(event.glyph or event.completed for event in updates))

    def test_paper_shift_does_not_turn_existing_ink_into_a_new_glyph(self):
        paper = self.base.copy()
        for label,x,y in (('AB',175,180),('CD',389,192),('EF',171,343),('GH',378,363)):
            cv2.putText(paper,label,(x,y),cv2.FONT_HERSHEY_SIMPLEX,1.7,(10,10,10),4)
        self.feed(paper,0,8)
        displacement = np.float32([[1,0,18],[0,1,11]])
        moved = cv2.warpAffine(paper,displacement,(640,480),borderMode=cv2.BORDER_REPLICATE)
        self.assertFalse(any(event.completed for event in self.feed(moved,8,28)))
        finished = moved.copy()
        cv2.line(finished,(280,258),(378,258),(10,10,10),8)
        cv2.line(finished,(324,211),(324,310),(10,10,10),8)
        events = [event for event in self.feed(finished,28,58) if event.completed]
        self.assertEqual(len(events),1)
        x,y,w,h = events[0].glyph
        self.assertGreater(x,220)
        self.assertLess(w,165)

    def test_remote_dark_shape_cannot_enlarge_current_letter(self):
        self.feed(self.base,0,8)
        written = self.base.copy()
        cv2.line(written,(282,240),(382,240),(14,14,14),8)
        cv2.line(written,(329,207),(329,309),(14,14,14),8)
        events = []
        for i in range(8,42):
            frame = written.copy()
            if i%2:
                frame[148:213,448:527] = 24
            current = self.tracker.update(frame,i/10)
            if current.glyph is not None:
                x,y,w,h = current.glyph
                self.assertLess(x+w,435)
                self.assertLess(w,175)
                self.assertEqual(current.ink_mask.shape,(h,w))
                isolated = isolate_new_ink(frame[y:y+h,x:x+w],current.ink_mask)
                self.assertTrue((isolated[current.ink_mask==0]==255).all())
            if current.completed:
                events.append(current)
        self.assertEqual(len(events),1)

    def test_manual_region_and_transient_occlusion(self):
        manual = (200,150,265,240)
        updates = self.feed(self.base,0,10,manual)
        self.assertEqual(updates[-1].paper,manual)
        obscured = self.base.copy()
        obscured[155:358,204:453] = 40
        results = self.feed(obscured,10,16,manual)
        results += self.feed(self.base,16,52,manual)
        self.assertFalse(any(event.completed or event.count for event in results))
