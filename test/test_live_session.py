"""Desktop live-session boundaries, using synthetic images and delayed workers."""
from contextlib import ExitStack
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import cv2
import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.automatic_tutor import capture_gap, read_live_character, same_character
from calligraphy_tutor.speech_output import speak
from calligraphy_tutor.writing_tracker import WritingUpdate


class LiveWorkerTests(unittest.TestCase):
    def test_manual_retry_reads_a_tighter_crop_without_relabeling_it(self):
        frame = np.full((100,140,3), 235, np.uint8)
        cv2.rectangle(frame, (50,31), (88,66), (15,15,15), 4)
        for expected in ('略', '田', None):
            tracking = {'finish_event': 'manual_glyph'}
            with patch('calligraphy_tutor.automatic_tutor.verify_character',
                       side_effect=[None, expected]) as read:
                reading = read_live_character(frame, frame, tracking, {'character':'略'}, 'local', Event())
            self.assertEqual(reading, expected)
            self.assertEqual(read.call_count, 2)
            self.assertLess(read.call_args.args[0].shape[0], read.call_args_list[0].args[0].shape[0])

    def test_retry_is_blind_and_only_confirms_an_observed_reading(self):
        original = np.full((80,90,3),232,np.uint8)
        clean = np.full_like(original,255)
        target = {'character':'侍'}
        for readings,expected in ((['待','侍'],'侍'), (['待','時'],'待'), (['侍'],'侍')):
            tracking = {'finish_event':'settled_glyph'}
            with patch('calligraphy_tutor.automatic_tutor.verify_character',side_effect=readings) as read:
                reading = read_live_character(clean,original,tracking,target,'local',Event())
            self.assertEqual(reading,expected)
            self.assertEqual(read.call_count,len(readings))
            self.assertTrue(all(call.args[1:] == ('local',) for call in read.call_args_list))
            if len(readings)==2:
                self.assertEqual(tracking['camera_reading'],readings[0])
                self.assertEqual(tracking['isolated_reading'],readings[1])

    def test_final_transcription_is_blind_and_retains_disagreement(self):
        original = np.full((65,90,3),232,np.uint8)
        clean = np.full_like(original,255)
        target = {'character':'兄', 'ref_id':'sample'}
        for response,expected in [('兄','兄'),('兊','児'),('兄弟','児'),('？','児')]:
            tracking = {'finish_event':'settled_glyph'}
            with patch('calligraphy_tutor.automatic_tutor.verify_character',side_effect=['児','兊']), \
                    patch('calligraphy_tutor.automatic_tutor.image_query',return_value=response) as query:
                self.assertEqual(read_live_character(clean,original,tracking,target,'local',Event()),expected)
                self.assertNotIn('兄',query.call_args.args[1])
                self.assertEqual(query.call_args.args[0].shape,(384,384,3))
                self.assertEqual(tracking['camera_reading'],'児')

    def test_three_disagreements_need_camera_support_to_change_the_reading(self):
        original = np.full((65,90,3),232,np.uint8)
        clean = np.full_like(original,255)
        target = {'character':'君','ref_id':'sample'}
        for fourth,expected in [('兄','兄'),('君','児'),('？','児')]:
            tracking = {'finish_event':'settled_glyph'}
            with patch('calligraphy_tutor.automatic_tutor.verify_character',side_effect=['児','兊']), \
                    patch('calligraphy_tutor.automatic_tutor.image_query',side_effect=['兄',fourth]) as query:
                self.assertEqual(read_live_character(clean,original,tracking,target,'local',Event()),expected)
                self.assertNotIn('君',query.call_args.args[1])
                self.assertEqual(query.call_count,2)

    def test_no_more_transcriptions_after_cancellation(self):
        cancel = Event()
        def read(*args, **kwargs):
            cancel.set()
            return '入'
        frame = np.full((50,80,3),231,np.uint8)
        with patch('calligraphy_tutor.automatic_tutor.verify_character',side_effect=read), \
                patch('calligraphy_tutor.automatic_tutor.image_query') as query:
            read_live_character(frame,frame,{'finish_event':'manual_glyph'},
                                {'character':'人','ref_id':'x'},'local',cancel)
            query.assert_not_called()

    def test_empty_detached_dot_region_and_broad_base(self):
        partial = np.full((100,100,3),255,np.uint8)
        for a,b in [((50,12),(50,57)),((62,45),(16,87)),((77,33),(81,41))]:
            cv2.line(partial,a,b,(10,10,10),7)
        complete = partial.copy()
        cv2.circle(complete,(21,38),6,(10,10,10),-1)
        self.assertEqual(capture_gap(partial,complete,'少'),'左部独立点画')
        shifted = partial.copy()
        cv2.circle(shifted,(27,44),5,(10,10,10),-1)
        self.assertIsNone(capture_gap(shifted,complete,'少'))
        top = np.full_like(partial,255)
        cv2.line(top,(19,10),(35,20),(0,0,0),7)
        cv2.line(top,(74,20),(54,39),(0,0,0),7)
        full = top.copy()
        cv2.line(full,(10,53),(88,72),(0,0,0),11)
        self.assertEqual(capture_gap(top,full,'之'),'下方长笔画')
        self.assertIsNone(capture_gap(full,full,'之'))

    def test_variants_do_not_merge_similar_characters(self):
        self.assertTrue(same_character('絕','絶'))
        for target,seen in [('兄','児'),('侍','待'),('人','入'),('杲','呆')]:
            self.assertFalse(same_character(target,seen))

    def test_cancel_speech_only_stops_current_reader(self):
        cancel = Event()
        with patch('calligraphy_tutor.speech_output.subprocess.Popen') as popen:
            process = popen.return_value.__enter__.return_value
            process.poll.return_value = None
            process.wait.side_effect = lambda **kwargs: cancel.set()
            speak('测试',cancel=cancel)
            process.terminate.assert_called_once()
            speak('测试',cancel=cancel)
            popen.assert_called_once()


class LiveSessionTests(unittest.TestCase):
    def setUp(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(lambda: (root.update_idletasks(), root.destroy()))
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch('calligraphy_tutor.app.DATA', Path(stack.enter_context(tempfile.TemporaryDirectory()))))
        with patch.object(App, 'tick'):
            ui = self.ui = App(root)
        ui.cap = Mock()
        ui.numbered_entries = {
            i: dict(work='颜勤礼碑', number=i, character=c, page=1, position='测试', ref_id=str(i))
            for i,c in enumerate('略書',1)}
        self.frame = np.full((90,90,3),245,np.uint8)
        cv2.rectangle(self.frame,(16,15),(70,72),(10,10,10),6)
        ui.use_numbered_glyph(ui.numbered_entries[1], self.frame, self.frame, '测试')
        ui.reference_auto_enabled.set(True)
        ui.toggle_live()
        self.jobs = []
        def delayed(*, target, daemon):
            return Mock(start=lambda: self.jobs.append(target))
        stack.enter_context(patch('calligraphy_tutor.app.threading.Thread', side_effect=delayed))

    def test_page_keys_change_the_reference_and_preserve_live_mode(self):
        ui = self.ui
        ui.root.deiconify()
        ui.root.update()

        def press(widget, key):
            widget.focus_force()
            ui.root.update()
            widget.event_generate(f'<KeyPress-{key}>')

        with patch('calligraphy_tutor.app.load_glyph',
                   return_value=(self.frame, self.frame, '测试')) as load:
            press(ui.root, 'Prior')
            load.assert_not_called()
            self.assertIn('首字', ui.status.get())

            press(ui.root, 'Next')
            self.assertEqual(ui.char.get(), '書')
            press(ui.next_reference_button, 'Next')
            self.assertIn('末字', ui.status.get())
            self.assertEqual(load.call_count, 1)
            self.assertEqual(ui.reference_countdown.get(), '剩余 45 秒')
            self.assertTrue(ui.live_enabled)

            press(ui.output, 'Prior')
            self.assertEqual(ui.char.get(), '略')
            press(ui.live_history_list, 'Next')
            self.assertEqual(ui.char.get(), '書')
            press(ui.reference_duration, 'Prior')
            self.assertEqual(ui.char.get(), '略')
            self.assertTrue(ui.live_enabled)
            self.assertEqual(load.call_count, 4)

    def test_page_key_during_feedback_replaces_only_live_work(self):
        ui = self.ui
        ui.root.deiconify()
        ui.root.update()
        ui.output.focus_force()
        ui.root.update()
        token = self.submit()
        with patch('calligraphy_tutor.app.load_glyph', return_value=(self.frame,self.frame,'测试')):
            ui.output.event_generate('<KeyPress-Next>')
            self.assertTrue(token.is_set())
            self.assertEqual(ui.char.get(),'書')
            self.assertTrue(ui.live_enabled)
            for modifier in ('Control', 'Shift', 'Alt'):
                ui.output.event_generate(f'<{modifier}-KeyPress-Prior>')
                self.assertEqual(ui.char.get(),'書')
            ui.live_button.grab_set()
            ui.output.event_generate('<KeyPress-Prior>')
            self.assertEqual(ui.char.get(),'書')
            ui.live_button.grab_release()
            ui.busy = True
            ui.output.event_generate('<KeyPress-Prior>')
            self.assertEqual(ui.char.get(),'書')
            ui.busy = False
            ui.output.event_generate('<KeyPress-Prior>')
            self.assertEqual(ui.char.get(),'略')

    def test_arrow_keys_navigate_without_stealing_input_or_list_navigation(self):
        ui = self.ui
        ui.root.deiconify()
        entry = tk.Entry(ui.root)
        entry.place(x=20, y=20)
        ui.root.update()

        def press(widget, key):
            widget.focus_force()
            ui.root.update()
            widget.event_generate(f'<KeyPress-{key}>', state=0x40000)

        with patch('calligraphy_tutor.app.load_glyph',
                   return_value=(self.frame, self.frame, '测试')):
            for widget in (entry, ui.live_history_list, ui.reference_duration):
                press(widget, 'Down')
                self.assertEqual(ui.char.get(), '略')
            ui.root.update()
            ui.root.tk.call('ttk::combobox::Unpost', str(ui.reference_duration))
            ui.refview.event_generate('<Button-1>', x=12, y=12)
            ui.refview.event_generate('<ButtonRelease-1>', x=12, y=12)
            ui.root.update()
            self.assertIs(ui.root.focus_get(), ui.refview)
            ui.refview.event_generate('<KeyPress-Down>', state=0x40000)
            self.assertEqual(ui.char.get(), '書')
            press(ui.output, 'Up')
            self.assertEqual(ui.char.get(), '略')
            self.assertTrue(ui.live_enabled)

    def submit(self):
        ui = self.ui
        ui.auto_cancel = Event()
        ui.submit_auto(self.frame, tracking={'finish_event':'settled_glyph'}, capture_source=self.frame)
        self.assertIsNotNone(ui.overlayview._source)
        return ui.auto_cancel

    def snapshot(self):
        ui = self.ui
        return (ui.char.get(), ui.practice_status.get(), ui.overlay_heading.cget('text'),
                ui.finalview._source.tobytes(),ui.overlayview._source.tobytes(),
                ui.output.get('1.0','end'),ui.auto_list.get(0,'end'))

    def test_preview_and_review_keep_original_colour_and_fine_ink(self):
        from calligraphy_tutor.engine import read_image

        ui = self.ui
        original = self.frame.copy()
        original[14,20:65] = (198,206,228)
        original[18,20:65] = (124,133,141)
        original[19,20:65] = (232,235,241)
        ui.auto_cancel = Event()
        ui.submit_auto(self.frame, tracking={'finish_event':'settled_glyph'}, capture_source=original)
        rgb = cv2.cvtColor(original, cv2.COLOR_BGR2RGB)
        np.testing.assert_array_equal(ui.finalview._source, rgb)
        with patch('calligraphy_tutor.app.read_live_character', return_value=None):
            self.jobs.pop()()
        ui.update_auto()
        np.testing.assert_array_equal(ui.finalview._source, rgb)
        _, path, _, _ = ui.practice_review_assets(ui.auto_items[0]['folder'])
        self.assertEqual(path.name, 'practice.png')
        np.testing.assert_array_equal(read_image(path), original)

    def test_compact_numbered_glyphs_queue_ocr_without_manual_recapture(self):
        ui = self.ui
        reference = np.full_like(self.frame, 245)
        cv2.rectangle(reference, (34,15), (70,70), (10,10,10), 4)
        cv2.circle(reference, (17,38), 6, (10,10,10), -1)
        ui.use_numbered_glyph(ui.numbered_entries[1], reference, reference, '测试', keep_live=True)
        self.assertTrue(ui.numbered_marks)

        blank = np.full((352,352,3), 245, np.uint8)
        first = blank.copy()
        cv2.rectangle(first, (110,90), (127,108), (10,10,10), 2)
        second = first.copy()
        cv2.rectangle(second, (110,140), (127,158), (10,10,10), 2)

        for i, frame in enumerate([blank]*7 + [first]*14 + [second]*14, 1):
            ui.frame = frame
            ui.update_writing(i/10)

        self.assertEqual(len(self.jobs), 2)
        self.assertEqual(len(ui.live_history), 2)
        self.assertGreater(ui.last_capture_box[1][1], 130)
        with patch('calligraphy_tutor.app.read_live_character', return_value='略') as read:
            with patch('calligraphy_tutor.app.assess_page', return_value=()):
                self.jobs[-1]()
        self.assertEqual(read.call_args.args[2]['finish_event'], 'settled_glyph')

    def pick_current(self):
        ui = self.ui
        ui.frame = self.frame.copy()
        ui.frame_time = time.monotonic()
        with patch.object(ui, 'choose_roi') as choose:
            ui.recapture_button.invoke()
        return choose.call_args.args[-1]

    def test_recapture_uses_frozen_frame_without_changing_writing_area(self):
        ui = self.ui
        ui.roi = (2,2,86,86)
        token = self.submit()
        select = self.pick_current()
        ui.frame.fill(245)
        select(3,3,84,84)
        self.assertTrue(token.is_set())
        self.assertEqual(ui.roi,(2,2,86,86))
        self.assertEqual(len(self.jobs),2)
        np.testing.assert_array_equal(ui.finalview._source,self.frame[3:87,3:87])

    def test_recapture_rejects_clipped_strokes_and_stale_targets(self):
        ui = self.ui
        select = self.pick_current()
        select(16,10,68,72)
        self.assertFalse(self.jobs)
        with patch('calligraphy_tutor.app.load_glyph',return_value=(self.frame,self.frame,'测试')):
            ui.step_reference(1,timed=True)
        select(3,3,84,84)
        self.assertEqual(ui.char.get(),'書')
        self.assertFalse(self.jobs)
        select = self.pick_current()
        ui.toggle_live()
        select(3,3,84,84)
        self.assertFalse(self.jobs)

    def test_manual_recapture_survives_deadline_and_shows_its_own_result(self):
        ui = self.ui
        self.submit()
        with patch('calligraphy_tutor.app.read_live_character', return_value=None):
            self.jobs.pop()()
        ui.update_auto()
        self.assertEqual(ui.current_report['status'], 'LIVE_GLYPH_UNCONFIRMED')
        deadline = ui.reference_timer.deadline
        ui.frame,ui.frame_time = self.frame.copy(),time.monotonic()
        picker = Mock()
        with patch('calligraphy_tutor.app.time.monotonic', return_value=deadline - 1), \
                patch('calligraphy_tutor.app.pick_roi',return_value=picker) as pick:
            ui.frame_time = deadline - 1
            ui.recapture_button.invoke()
        finished = pick.call_args.args[-1]
        with patch('calligraphy_tutor.app.time.monotonic', return_value=deadline + 1), \
                patch('calligraphy_tutor.app.load_glyph', return_value=(self.frame,self.frame,'测试')):
            ui.update_reference_timer()
            self.assertIs(ui.roi_window,picker)
            self.assertEqual(ui.char.get(),'略')
            finished((3,3,84,84))
        token = ui.auto_cancel
        with patch('calligraphy_tutor.app.time.monotonic', return_value=deadline + 10):
            ui.update_reference_timer()
            with patch.object(ui.live_tracker, 'update', return_value=WritingUpdate(
                    glyph=(0,0,90,90), ink_mask=np.ones((90,90), np.uint8), completed=True)):
                ui.update_writing(deadline + 10)
            self.assertFalse(token.is_set())
            self.assertEqual(len(self.jobs), 1)
            with patch('calligraphy_tutor.app.read_live_character', return_value='田'):
                self.jobs.pop()()
            ui.update_auto()
            ui.update_reference_timer()
            self.assertGreater(ui.reference_timer.deadline, deadline + 10)
        self.assertIn('手动框取', ui.output.get('1.0','end'))
        self.assertEqual(ui.current_report['detected'], '田')
        self.assertTrue(ui.live_enabled)
        with patch('calligraphy_tutor.app.time.monotonic', return_value=ui.reference_timer.deadline), \
                patch('calligraphy_tutor.app.load_glyph', return_value=(self.frame,self.frame,'测试')):
            ui.update_reference_timer()
        self.assertEqual(ui.char.get(), '書')

    def test_incomplete_capture_keeps_preview_even_when_reading_matches(self):
        ui = self.ui
        self.submit()
        with patch('calligraphy_tutor.app.read_live_character',return_value='略'), \
                patch.object(ui.library,'load',return_value=(self.frame,'测试')), \
                patch('calligraphy_tutor.automatic_tutor.capture_gap',return_value='下方长笔画'), \
                patch('calligraphy_tutor.automatic_tutor.evaluate') as evaluate:
            self.jobs.pop()()
            ui.update_auto()
            evaluate.assert_not_called()
        self.assertEqual(ui.current_report['status'],'LIVE_GLYPH_UNCONFIRMED')
        self.assertIn('下方长笔画',ui.practice_status.get())
        self.assertIsNotNone(ui.overlayview._source)
        self.assertIn('不计分',ui.overlay_heading.cget('text'))

    def test_comparison_and_review_divider_follows_left_pane_when_resized(self):
        ui = self.ui
        ui.root.deiconify()
        camera = ui.preview.master.master
        practice = ui.finalview.master.master
        overlay = ui.overlayview.master.master
        review = ui.output.master.master
        for size in ('960x710', '1180x840', '1500x900', '960x710'):
            with self.subTest(size=size):
                ui.root.geometry(size)
                ui.root.update()
                self.assertEqual(review.winfo_rooty(), camera.winfo_rooty())
                self.assertEqual(practice.winfo_rooty()+practice.winfo_height(),
                                 overlay.winfo_rooty()+overlay.winfo_height())
                self.assertEqual(review.winfo_height(), camera.winfo_height())
                self.assertGreater(ui.output.winfo_height(), 100)

    def test_recent_history_is_visible_at_minimum_window_size(self):
        ui = self.ui
        self.submit()
        ui.root.geometry('960x710')
        ui.root.deiconify()
        ui.root.update()
        self.assertTrue(ui.live_history_list.winfo_viewable())
        self.assertIsNotNone(ui.live_history_list.bbox(0))
        self.assertGreater(ui.live_history_list.winfo_height(), 30)
        ui.toggle_live()
        self.assertTrue(ui.live_history_list.winfo_viewable())
        ui.history_switch.invoke()
        ui.root.update_idletasks()
        self.assertTrue(ui.auto_list.winfo_viewable())
        ui.history_switch.invoke()
        self.assertIn('略 #0001', ui.live_history_list.get(0))

    def test_recent_attempts_survive_switch_stop_and_repeat(self):
        ui = self.ui
        self.submit()
        first = ui.live_history_list.get(0)
        self.assertIn('略', first)
        self.assertIn('#0001', first)
        ui.use_numbered_glyph(ui.numbered_entries[2], self.frame, self.frame, '测试', keep_live=True)
        self.assertEqual(ui.live_history_list.get(0), first)
        self.submit()
        ui.toggle_live()
        self.assertTrue(ui.live_history_list.winfo_manager())
        ui.arm_live()
        self.submit()
        ui.toggle_live()
        rows = ui.live_history_list.get(0, 'end')
        self.assertEqual(len(rows), 3)
        self.assertTrue(all('書' in row for row in rows[:2]))
        ui.root.deiconify()
        ui.root.update()
        ui.live_history_list.selection_set(2)
        snapshot = self.snapshot()
        windows = ui.root.winfo_children()
        ui.live_history_list.event_generate('<<ListboxSelect>>')
        ui.root.update_idletasks()
        self.assertEqual(ui.root.winfo_children(), windows)
        self.assertEqual(ui.char.get(), '書')
        self.assertIn('略', ui.output.get('1.0','end'))
        self.assertIn('历史习作', ui.practice_status.get())
        self.assertIsNotNone(ui.refview._source)
        self.assertIsNotNone(ui.finalview._source)
        self.assertIsNotNone(ui.overlayview._source)
        self.assertIn('不计分', ui.overlay_heading.cget('text'))
        ui.history_switch.invoke()
        self.assertEqual(self.snapshot(), snapshot)

    def test_recent_history_reloads_in_new_window_and_can_reselect_original(self):
        ui = self.ui
        self.submit()
        ui.toggle_live()
        root = tk.Toplevel(ui.root)
        self.addCleanup(root.destroy)
        with patch.object(App, 'tick'):
            reopened = App(root)
        self.assertIn('略 #0001', reopened.live_history_list.get(0))
        reopened.live_history_list.selection_set(0)
        reopened.open_live_history_result()
        button = reopened.history_repeat_button
        with patch('calligraphy_tutor.app.read_numbered_entries', return_value=list(ui.numbered_entries.values())), \
             patch('calligraphy_tutor.app.load_position', return_value=(self.frame, self.frame, '测试')):
            button.invoke()
        self.assertEqual(reopened.char.get(), '略')
        self.assertFalse(reopened.live_enabled)

    def test_unselected_live_capture_is_preserved_when_not_recognized(self):
        ui = self.ui
        ui.char.set('')
        ui.auto_cancel = Event()
        ui.submit_auto(self.frame, tracking={'finish_event': 'settled_glyph'}, capture_source=self.frame)
        self.assertIn('待识字', ui.live_history_list.get(0))
        with patch('calligraphy_tutor.app.read_live_character', return_value=None):
            self.jobs.pop()()
        ui.update_auto()
        self.assertEqual(ui.live_history_list.size(), 1)

    def test_adjacent_reading_suggests_correction_without_advancing(self):
        ui = self.ui
        self.submit()
        with patch('calligraphy_tutor.app.read_live_character',return_value='書'):
            self.jobs.pop()()
        ui.update_auto()
        self.assertEqual(ui.char.get(),'略')
        self.assertIn('下一字',ui.output.get('1.0','end'))
        self.assertIn('框取本字',ui.output.get('1.0','end'))

    def test_live_history_updates_one_saved_row_when_report_arrives(self):
        ui = self.ui
        self.submit()
        with patch('calligraphy_tutor.app.read_live_character', return_value='瞰'):
            self.jobs.pop()()
        ui.update_auto()
        self.assertEqual(ui.live_history_list.size(), 1)
        self.assertIn('识字待确认', ui.live_history_list.get(0))

    def test_stop_freezes_review_and_timer_until_restart(self):
        ui = self.ui
        token = self.submit()
        ui.output.insert('end','保留点评')
        before = self.snapshot()
        ui.live_pending.append(object())
        old_queue = ui.auto_events
        ui.toggle_live()
        self.assertTrue(token.is_set())
        self.assertFalse(ui.busy or ui.live_enabled or ui.live_pending)
        old_queue.put(('error','stale'))
        old_queue.put(('complete',None))
        ui.update_auto()
        with patch('calligraphy_tutor.app.time.monotonic', return_value=ui.reference_timer.deadline + 100):
            ui.update_reference_timer()
            self.assertEqual(self.snapshot(),before)
            self.assertEqual(ui.reference_countdown.get(),'已暂停')
            ui.toggle_live()
            self.assertEqual(ui.reference_countdown.get(),'剩余 45 秒')
            self.assertTrue(ui.live_enabled)
            self.assertEqual(ui.char.get(),'略')

    def test_forced_switch_discards_worker_even_if_it_finishes_after_next_submit(self):
        ui = self.ui
        token = self.submit()
        ui.speech_active = True
        speech = ui.speech_cancel
        ui.live_tracker.count = 1
        ui.live_pending.append(object())
        ui.live_tracker.settled.pending[(1,2,3,4)] = 1
        snapshots = []
        def finish_after_deadline(*args, **kwargs):
            with patch('calligraphy_tutor.app.time.monotonic', return_value=ui.reference_timer.deadline), \
                    patch('calligraphy_tutor.app.load_glyph', return_value=(self.frame,self.frame,'测试')):
                ui.update_reference_timer()
                self.assertEqual(ui.reference_countdown.get(),'剩余 45 秒')
            self.assertTrue(token.is_set())
            self.assertTrue(speech.is_set())
            self.assertEqual(ui.char.get(),'書')
            self.assertFalse(ui.live_pending or ui.busy or ui.live_tracker.writing)
            self.assertTrue(ui.live_enabled)
            self.assertIsNone(ui.overlayview._source)
            self.submit()
            snapshots.append(self.snapshot())
            kwargs['update']({'report':{},'char':'略'})
            return [{'report':{},'char':'略'}]
        with patch('calligraphy_tutor.app.read_live_character',return_value='略'), \
                patch('calligraphy_tutor.app.assess_page',side_effect=finish_after_deadline):
            self.jobs[0]()
        self.assertEqual(len(snapshots),1)
        before = snapshots[0]
        ui.update_auto()
        self.assertTrue(ui.busy)
        self.assertEqual(self.snapshot(),before)

    def test_misread_preview_survives_fragments_and_late_stroke_replaces_it(self):
        ui = self.ui
        self.submit()
        with patch('calligraphy_tutor.app.read_live_character',return_value='瞰'), \
                patch('calligraphy_tutor.automatic_tutor.evaluate') as evaluate:
            self.jobs.pop()()
            ui.update_auto()
            evaluate.assert_not_called()
        self.assertEqual(ui.current_report['status'],'LIVE_GLYPH_UNCONFIRMED')
        self.assertIn('不计分',ui.overlay_heading.cget('text'))
        before = self.snapshot()
        ui.frame = self.frame.copy()
        ui.live_tracker.update = Mock(return_value=WritingUpdate(
            glyph=(0,0,9,8),ink_mask=np.ones((8,9),np.uint8)))
        ui.update_writing(1)
        self.assertEqual(self.snapshot(),before)
        ui.live_tracker.update.return_value = WritingUpdate(
            glyph=(0,0,90,90),ink_mask=np.ones((90,90),np.uint8),completed=True)
        ui.overlay_hold_until = float('inf')
        ui.update_writing(2)
        self.assertTrue(ui.busy)
        token = ui.auto_cancel
        ui.update_writing(3)
        self.assertTrue(token.is_set())
        self.assertEqual(len(self.jobs),2)
        self.assertFalse(ui.live_pending)

    def test_stop_also_detaches_a_manual_review(self):
        ui = self.ui
        ui.busy = True
        ui.cancel_token = Event()
        results = ui.results
        ui.toggle_live()
        self.assertTrue(ui.cancel_token.is_set())
        self.assertIsNot(ui.results,results)
        self.assertFalse(ui.busy)

    def test_tiny_preview_cannot_fill_practice_panel(self):
        ui = self.ui
        ui.frame = np.full((480,640,3),240,np.uint8)
        ui.live_tracker.update = Mock(return_value=WritingUpdate(
            glyph=(200,170,24,19),ink_mask=np.ones((19,24),np.uint8)))
        ui.update_writing(1)
        self.assertIsNone(ui.finalview._source)
