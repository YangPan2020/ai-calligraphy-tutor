"""Desktop live-session boundaries, using synthetic images and delayed workers."""
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import cv2
import numpy as np

from calligraphy_tutor.app import App
from calligraphy_tutor.automatic_tutor import read_live_character
from calligraphy_tutor.speech_output import speak
from calligraphy_tutor.writing_tracker import WritingUpdate


class LiveWorkerTests(unittest.TestCase):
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
        self.enterContext(patch('calligraphy_tutor.app.DATA', Path(self.enterContext(tempfile.TemporaryDirectory()))))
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
        self.enterContext(patch('calligraphy_tutor.app.threading.Thread', side_effect=delayed))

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
            self.assertEqual(ui.reference_countdown.get(),'剩余 30 秒')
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
                self.assertEqual(ui.reference_countdown.get(),'剩余 30 秒')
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
