import unittest
from unittest.mock import patch

import cv2
import numpy as np

from calligraphy_tutor.automatic_tutor import capture_gap, live_ocr_crop
from calligraphy_tutor.comparison import ink_mask
from calligraphy_tutor.writing_tracker import WritingTracker, _recover_capture_edges, isolate_new_ink


class LiveCharacterTests(unittest.TestCase):
    def test_visible_ink_from_clipped_target_does_not_join_the_next_glyph(self):
        paper = np.full((198,352,3),245,np.uint8)
        clipped = paper.copy()
        cv2.putText(clipped,'H',(49,29),0,1.55,(55,55,55),6)
        next_word = clipped.copy()
        cv2.putText(next_word,'H',(49,70),0,1.55,(55,55,55),6)
        tracker = WritingTracker()
        frames = [paper]*8 + [clipped]*15
        prior = [tracker.update(frame,i*.18,expected_aspect=.8) for i,frame in enumerate(frames)]
        self.assertFalse(any(update.completed for update in prior))
        self.assertIn('边缘',prior[-1].status)
        tracker.reset(keep_sheet=True)
        after = [tracker.update(frame,(i+len(frames))*.18,expected_aspect=.8)
                 for i,frame in enumerate([clipped]*5+[next_word]*20)]
        captures = [update for update in after if update.completed]
        self.assertEqual(len(captures),1)
        self.assertGreaterEqual(captures[0].glyph[1],32)
        self.assertEqual(captures[0].clipped_sides,())

    def test_small_paper_shift_does_not_absorb_a_new_glyph_into_old_ink(self):
        page = np.full((198,352,3),240,np.uint8)
        for text, origin in (('E',(26,55)),('H',(249,51)),('E',(246,133)),('H',(25,163))):
            cv2.putText(page,text,origin,0,1.3,(20,20,20),5)
        written = page.copy()
        cv2.putText(written,'H',(150,108),0,1.45,(105,105,105),6)
        transform = np.float32([[1,0,4],[0,1,3]])
        shifted = cv2.warpAffine(written,transform,written.shape[1::-1],borderMode=cv2.BORDER_REPLICATE)
        tracker = WritingTracker()
        scout = tracker.settled
        with patch.object(scout,'_align_sheet',wraps=scout._align_sheet) as align:
            frames = [page]*8 + [shifted]*17
            captures = [u for i,f in enumerate(frames) if (u:=tracker.update(f,i*.18,expected_aspect=.8)).completed]
        align.assert_called_once()
        self.assertEqual(len(captures),1)
        self.assertGreater(captures[0].glyph[0],145)
        self.assertLess(captures[0].glyph[0]+captures[0].glyph[2],210)

    def test_slow_uneven_camera_captures_two_grey_glyphs_near_right_edge(self):
        paper = np.full((198,352,3),244,np.uint8)
        first = paper.copy()
        cv2.putText(first,'H',(290,69),0,1.3,(142,142,142),6)
        both = first.copy()
        cv2.putText(both,'H',(288,134),0,1.3,(142,142,142),6)
        tracker = WritingTracker()
        times = np.cumsum([.18,.18,.35]*5)
        frames = [paper]*5 + [first]*5 + [both]*5
        updates = [tracker.update(frame,stamp,expected_aspect=.8) for frame,stamp in zip(frames,times)]
        found = [u for u in updates if u.completed]
        self.assertEqual(len(found),2)
        self.assertLess(found[0].glyph[1],70)
        self.assertGreater(found[1].glyph[1],90)
        self.assertTrue(all(not u.clipped_sides for u in found))

    def test_recovers_continuing_native_stroke_and_flags_physical_frame_edge(self):
        frame = np.full((155,190,3),245,np.uint8)
        cv2.line(frame,(60,80),(146,80),(65,65,65),9)
        cv2.line(frame,(170,40),(170,110),(65,65,65),9)
        box = (51,57,84,45)
        support = (frame[57:102,51:135,0] < 180).astype(np.uint8)
        (x,y,w,h), repaired, clipped = _recover_capture_edges(frame,box,support)
        self.assertGreater(x+w,150)
        self.assertLess(x+w,165)
        self.assertTrue(repaired[80-y,146-x])
        self.assertEqual(clipped,())
        _, _, clipped = _recover_capture_edges(frame[:,:135],box,support)
        self.assertIn('右',clipped)

    def test_adjacent_older_ink_at_crop_edge_does_not_flag_the_current_stroke(self):
        frame = np.full((130,180,3),245,np.uint8)
        cv2.line(frame,(63,80),(109,80),(65,65,65),8)
        cv2.line(frame,(94,5),(94,50),(65,65,65),10)
        box = (48,43,81,62)
        support = np.zeros((62,81),np.uint8)
        cv2.line(support,(15,37),(61,37),1,8)
        self.assertEqual(_recover_capture_edges(frame,box,support)[2],())

    def test_fixed_bracket_shadow_with_edge_jitter_keeps_only_new_ink(self):
        paper = np.full((198,352,3),235,np.uint8)
        shadowed = paper.copy()
        cv2.line(shadowed,(167,89),(316,14),(91,84,73),11)
        cv2.rectangle(shadowed,(126,66),(176,117),(77,70,63),-1)
        shifted = cv2.warpAffine(shadowed,np.float32([[1,0,2],[0,1,1]]),
                                 (352,198),borderValue=(235,235,235))
        mask = np.zeros(paper.shape[:2],np.uint8)
        cv2.putText(mask,'H',(117,110),0,1.25,1,5)
        written = shifted.copy()
        written[mask != 0] = (written[mask != 0]*.27).astype(np.uint8)
        tracker = WritingTracker()
        frames = [shadowed]*8 + [shifted]*14 + [written]*19 + [written]*10
        updates = [tracker.update(frame,i/10,expected_aspect=1) for i,frame in enumerate(frames)]
        self.assertIsNotNone(tracker.fixed_shadow)
        self.assertFalse(any(u.completed for u in updates[:22]))
        captures = [u for u in updates[22:] if u.completed]
        self.assertEqual(len(captures),1)
        capture = captures[0]
        self.assertTrue(capture.shadow_compensated)
        x,y,w,h = capture.glyph
        np.testing.assert_array_equal(capture.capture, written[y:y+h,x:x+w])
        wanted = mask[y:y+h,x:x+w] != 0
        found = capture.ink_mask != 0
        self.assertGreater(np.count_nonzero(wanted & found)/mask.sum(), .87)
        self.assertLess(np.count_nonzero(found & ~wanted), mask.sum()*.55)

    def test_border_shadow_does_not_merge_with_a_glyph_written_without_a_visible_tip(self):
        blank = np.full((198,352,3),235,np.uint8)
        shadow = blank.copy()
        cv2.line(shadow,(4,193),(248,193),(18,18,18),2)
        finished = shadow.copy()
        cv2.putText(finished,'H',(31,185),0,1.5,(16,16,16),6)
        tracker = WritingTracker()
        updates = [tracker.update(frame,i/10,expected_aspect=1) for i,frame in enumerate(
            [blank]*7 + [shadow]*7 + [finished]*20)]
        self.assertTrue(all(update.brush_tip is None for update in updates))
        captures = [update for update in updates if update.completed]
        self.assertEqual(len(captures),1)
        x,y,w,h = captures[0].glyph
        self.assertLess(w,55)
        self.assertTrue(captures[0].ink_mask[184-y,37-x])
        self.assertFalse(captures[0].ink_mask[-1].any())
        self.assertTrue(any(update.ink_mask is not None and not update.completed
                            for update in updates[15:20]))

    def test_grouping_padding_at_roi_edge_is_safe_only_for_wholly_visible_ink(self):
        blank = np.full((198,352,3),235,np.uint8)
        for baseline, expected in ((193,1), (199,0)):
            with self.subTest(baseline=baseline):
                written = blank.copy()
                cv2.putText(written,'H',(31,baseline),0,1.5,(16,16,16),6)
                tracker = WritingTracker()
                updates = [tracker.update(frame,i/10,expected_aspect=1) for i,frame in enumerate(
                    [blank]*7 + [written]*20)]
                self.assertEqual(sum(u.completed for u in updates),expected)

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

    def test_numbered_glyph_revises_after_late_strokes_but_not_after_cover(self):
        blank = np.full((264,352,3),235,np.uint8)
        partial = blank.copy()
        cv2.rectangle(partial,(90,90),(111,131),(18,18,18),4)
        cv2.line(partial,(100,90),(100,131),(18,18,18),3)
        cv2.line(partial,(115,106),(131,87),(18,18,18),4)
        cv2.line(partial,(122,93),(142,106),(18,18,18),4)
        finished = partial.copy()
        cv2.rectangle(finished,(119,119),(138,136),(18,18,18),4)
        covered = finished.copy()
        covered[85:145,108:151] = (125,144,202)
        tracker = WritingTracker()
        sequence = [blank]*6+[partial]*14+[finished]*19+[covered]*6+[finished]*15
        done = [u for i,f in enumerate(sequence)
                if (u:=tracker.update(f,i/10,expected_aspect=1.1)).completed]
        self.assertEqual(len(done),2)
        x,y,w,h = done[-1].glyph
        self.assertLess(x,90)
        self.assertGreater(y+h,136)
        self.assertTrue(done[-1].ink_mask[119-y,127-x])
        self.assertTrue(done[-1].ink_mask[100-y,90-x])

    def test_short_pause_and_lighter_strokes_give_one_complete_capture(self):
        blank = np.full((264,352,3),225,np.uint8)
        partial = blank.copy()
        cv2.rectangle(partial,(110,80),(150,122),(76,76,76),4)
        finished = partial.copy()
        cv2.line(finished,(111,101),(149,101),(76,76,76),5)
        tracker = WritingTracker()
        frames = [blank]*6+[partial]*6+[finished]*20
        done = [u for i,f in enumerate(frames)
                if (u:=tracker.update(f,i/10,expected_aspect=1)).completed]
        self.assertEqual(len(done),1)
        x,y,_,_ = done[0].glyph
        self.assertTrue(done[0].ink_mask[101-y,130-x])

    def test_slide_to_next_target_does_not_reclassify_covered_paper(self):
        blank = np.full((264,352,3),235,np.uint8)
        first = blank.copy()
        cv2.putText(first,'H',(110,90),0,1.5,(16,16,16),6)
        sleeve = first.copy()
        sleeve[103:225,84:230] = 12
        second = first.copy()
        cv2.putText(second,'H',(110,145),0,1.5,(16,16,16),6)
        tracker = WritingTracker()
        def collect(frames,offset):
            return [u.glyph for i,f in enumerate(frames)
                    if (u:=tracker.update(f,offset+i/10,expected_aspect=1)).completed]
        self.assertEqual(len(collect([blank]*7+[first]*13,0)),1)
        tracker.reset(keep_sheet=True)
        hits = collect([sleeve]*4+[first]*7+[second]*16,2)
        self.assertEqual(len(hits),1)
        self.assertGreater(hits[0][1],100)

    def test_two_adjacent_characters_with_touching_halos_stay_separate(self):
        blank = np.full((264,352,3),235,np.uint8)
        upper = blank.copy()
        cv2.rectangle(upper,(124,40),(166,81),(16,16,16),4)
        both = upper.copy()
        cv2.rectangle(both,(124,90),(166,131),(16,16,16),4)
        tracker = WritingTracker()
        frames = [blank]*7+[upper]*15+[both]*22
        hits = [u.glyph for i,f in enumerate(frames)
                if (u:=tracker.update(f,i/10,expected_aspect=1)).completed]
        self.assertEqual(len(hits),2)
        self.assertGreater(hits[1][1],81)
        self.assertLess(hits[1][3],60)

    def test_first_view_of_sleeve_is_released_only_after_paper_is_visible(self):
        blank = np.full((264,352,3),235,np.uint8)
        sleeve = blank.copy()
        sleeve[95:190,78:210] = 12
        written = blank.copy()
        cv2.putText(written,'H',(110,150),0,1.5,(16,16,16),6)
        for duration,count in [(6,0),(20,1)]:
            tracker = WritingTracker()
            frames = [sleeve]*4+[blank]*duration+[written]*16
            done = [u for i,f in enumerate(frames)
                    if (u:=tracker.update(f,i/10,expected_aspect=1)).completed]
            self.assertEqual(len(done),count)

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

    def test_three_close_copies_in_one_column_are_captured_individually(self):
        paper = np.full((198,352,3),236,np.uint8)
        frames = [paper]*8
        for y in (57,80,103):
            hand = paper.copy()
            cv2.ellipse(hand,(176,y+13),(24,12),0,0,360,(125,144,202),-1)
            frames.extend([hand]*4)
            paper = paper.copy()
            strokes = (((136,y),(149,y)), ((130,y+6),(155,y+6)),
                       ((144,y+1),(141,y+11)), ((141,y+10),(132,y+19)), ((142,y+9),(155,y+19)))
            for start,end in strokes:
                cv2.line(paper,start,end,(24,24,24),2)
            frames.extend([paper]*12)
        tracker = WritingTracker()
        captures = [hit for i,frame in enumerate(frames + [paper]*20)
                    if (hit := tracker.update(frame, i/10, expected_aspect=1.25)).completed]
        self.assertEqual(len(captures), 3)
        self.assertEqual([hit.glyph[1] for hit in captures], [53,76,99])
        self.assertTrue(all(hit.glyph[3] < 32 for hit in captures))

    def test_same_frame_candidates_do_not_submit_in_succession(self):
        from calligraphy_tutor.settled_glyph import SettledGlyphDetector

        detector = SettledGlyphDetector()
        blank = np.full((264,352,3),235,np.uint8)
        skin = np.zeros(blank.shape[:2],np.uint8)
        older = blank.copy()
        cv2.putText(older,'H',(180,147),0,1.5,(16,16,16),6)
        both = older.copy()
        cv2.putText(both,'H',(54,100),0,1.5,(16,16,16),6)
        for _ in range(6):
            self.assertIsNone(detector.update(blank,skin,1))
        events = [hit for _ in range(18) if (hit := detector.update(both,skin,1))]
        self.assertEqual(len(events), 1)
        self.assertLess(events[0][0][0], 100)
        newer = both.copy()
        cv2.putText(newer,'H',(101,215),0,1.5,(16,16,16),6)
        events = [hit for _ in range(16) if (hit := detector.update(newer,skin,1))]
        self.assertEqual(len(events), 1)
        self.assertGreater(events[0][0][1], 150)

    def test_existing_ink_does_not_reenter_after_local_glare(self):
        from calligraphy_tutor.settled_glyph import SettledGlyphDetector

        detector = SettledGlyphDetector()
        blank = np.full((264,352,3),235,np.uint8)
        old = blank.copy()
        cv2.putText(old,'H',(180,147),0,1.5,(16,16,16),6)
        skin = np.zeros(blank.shape[:2],np.uint8)
        for frame in [old]*6 + [blank]*6 + [old]*14:
            self.assertIsNone(detector.update(frame, skin, 1))
        both = old.copy()
        cv2.putText(both,'H',(54,100),0,1.5,(16,16,16),6)
        events = [hit for _ in range(16) if (hit := detector.update(both,skin,1))]
        self.assertEqual(len(events), 1)
        self.assertLess(events[0][0][0], 100)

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


class DetachedInkTests(unittest.TestCase):
    def setUp(self):
        self.blank = np.full((264,352,3),235,np.uint8)
        self.body = self.blank.copy()
        for a,b in [((123,90),(123,116)), ((136,108),(100,137)), ((144,104),(145,109))]:
            cv2.line(self.body,a,b,(16,16,16),6)
        self.dot = self.blank.copy()
        cv2.circle(self.dot,(102,103),3,(16,16,16),-1)
        self.complete = np.minimum(self.body,self.dot)

    def capture(self, frames):
        tracker = WritingTracker()
        captures = []
        for i,frame in enumerate(frames):
            u = tracker.update(frame,i/10,expected_aspect=1.04)
            if u.completed:
                x,y,w,h = u.glyph
                image = isolate_new_ink(frame[y:y+h,x:x+w],u.ink_mask)
                restored = np.full_like(frame,255)
                restored[y:y+h,x:x+w] = image
                captures.append(restored[:,:,0] < 100)
        return captures

    def test_two_distant_dots_join_the_stem_but_never_submit_on_their_own(self):
        tracker = WritingTracker()
        right = self.blank.copy()
        cv2.ellipse(right,(156,116),(5,6),0,0,360,(12,12,12),-1)
        full = right.copy()
        cv2.ellipse(full,(120,116),(4,5),0,0,360,(12,12,12),-1)
        cv2.line(full,(138,98),(138,132),(12,12,12),7)
        ref = full[70:145,90:170].copy()
        ref[3:72,3:5] = 10
        mask = ink_mask(ref,reference=True)
        self.assertEqual(mask.shape, (43,46))
        marks = tracker.settled.side_marks(mask)
        self.assertEqual(len(marks),2)
        frames = [self.blank]*6+[right]*15+[full]*22
        hits = [u for i,f in enumerate(frames)
                if (u:=tracker.update(f,i/10,expected_aspect=46/43,expected_marks=marks)).completed]
        self.assertEqual(len(hits),1)
        x,y,w,h = hits[0].glyph
        self.assertLess(x,116)
        self.assertGreater(x+w,161)
        self.assertTrue(hits[0].ink_mask[116-y,120-x])
        self.assertTrue(hits[0].ink_mask[116-y,156-x])
        self.assertFalse(hits[0].ink_mask[116-y,147-x])

    def test_split_glyph_waits_through_a_pause_in_either_writing_order(self):
        first = self.blank.copy()
        cv2.rectangle(first,(90,91),(111,123),(12,12,12),5)
        cv2.line(first,(98,86),(98,130),(12,12,12),4)
        second = self.blank.copy()
        cv2.rectangle(second,(127,83),(146,137),(12,12,12),5)
        cv2.line(second,(130,101),(143,101),(12,12,12),4)
        cv2.line(second,(130,119),(143,119),(12,12,12),4)
        full = np.minimum(first, second)
        reference = full[60:159,66:171]
        mask = ink_mask(reference)
        aspect = mask.shape[1]/mask.shape[0]
        for half in (first, second):
            with self.subTest(start_left=half is first):
                tracker = WritingTracker()
                self.assertTrue(tracker.settled.has_separate_sides(mask))
                waiting = False
                hits = []
                for i,frame in enumerate([self.blank]*8+[half]*30+[full]*20):
                    update = tracker.update(frame,i/10,expected_aspect=aspect,expected_sides=True)
                    waiting |= tracker.settled.waiting_for_side
                    if update.completed:
                        hits.append((i,update))
                self.assertTrue(waiting)
                self.assertEqual(len(hits),1)
                i,update = hits[0]
                self.assertGreaterEqual(i,38)
                x,y,w,h = update.glyph
                self.assertTrue(update.ink_mask[95-y,90-x])
                self.assertTrue(update.ink_mask[95-y,146-x])
                self.assertFalse(update.ink_mask[95-y,119-x])
                self.assertEqual(capture_gap(half[60:159,66:171], reference, '頔'), '左右部件')
                self.assertIsNone(capture_gap(full[y:y+h,x:x+w], reference, '頔'))

    def test_late_dot_beyond_original_crop_replaces_the_partial_glyph(self):
        tracker = WritingTracker()
        body = self.blank.copy()
        cv2.rectangle(body,(122,90),(156,132),(10,10,10),4)
        full = body.copy()
        cv2.circle(full,(106,108),5,(10,10,10),-1)
        mask = ink_mask(full)
        marks = tracker.settled.side_marks(mask)
        frames = [self.blank]*7+[body]*15+[full]*20
        hits = [u for i,f in enumerate(frames)
                if (u:=tracker.update(f,i/10,expected_aspect=1.2,expected_marks=marks)).completed]
        self.assertEqual(len(hits),2)
        self.assertGreater(hits[0].glyph[0],106)
        x,y,w,h = hits[1].glyph
        self.assertLess(x,101)
        self.assertTrue(hits[1].ink_mask[108-y,106-x])

    def test_detached_first_dot_is_preserved_without_filling_gaps(self):
        captures = self.capture([self.blank]*6+[self.dot]*10+[self.complete]*20)
        self.assertEqual(len(captures),1)
        np.testing.assert_array_equal(captures[0],self.complete[:,:,0] < 100)

    def test_late_small_dot_revises_whole_glyph_once(self):
        captures = self.capture([self.blank]*6+[self.body]*15+[self.complete]*25)
        self.assertEqual(len(captures),2)
        np.testing.assert_array_equal(captures[0],self.body[:,:,0] < 100)
        np.testing.assert_array_equal(captures[1],self.complete[:,:,0] < 100)

    def test_existing_dot_and_noise_are_excluded(self):
        noisy = self.complete.copy()
        noisy[115,102] = 0
        captures = self.capture([self.dot]*6+[noisy]*20)
        self.assertEqual(len(captures),1)
        np.testing.assert_array_equal(captures[0],self.body[:,:,0] < 100)

    def test_transient_dot_does_not_change_the_committed_ink(self):
        captures = self.capture([self.blank]*6+[self.body]*8+[self.complete]+[self.body]*18)
        self.assertEqual(len(captures),1)
        np.testing.assert_array_equal(captures[0],self.body[:,:,0] < 100)
