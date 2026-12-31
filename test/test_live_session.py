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
from calligraphy_tutor.automatic_tutor import assess_page, capture_gap, live_ocr_crop, read_live_character, same_character
from calligraphy_tutor.speech_output import speak
from calligraphy_tutor.writing_tracker import WritingUpdate


class LiveWorkerTests(unittest.TestCase):
    def test_clipping_visible_in_original_blocks_scoring_after_masking(self):
        original = np.full((84,91,3),245,np.uint8)
        cv2.line(original,(25,37),(90,37),(68,68,68),12)
        cleaned = original.copy()
        cleaned[:,80:] = 255
        verify = Mock(return_value='晚')
        with tempfile.TemporaryDirectory() as directory, patch('calligraphy_tutor.automatic_tutor.evaluate') as evaluate:
            items = list(assess_page(cleaned,'颜勤礼碑',Path(directory)/'attempt',Mock(),'local',Event(),
                  recognize=lambda _: [('晚',(0,0,91,84),cleaned)], verify=verify,
                  selection={'character':'晚','number':1634,'ref_id':'sample'},
                  tracking={'finish_event':'settled_glyph'},capture_source=original))
        evaluate.assert_not_called()
        verify.assert_not_called()
        self.assertEqual(items[0]['report']['status'],'LIVE_GLYPH_UNCONFIRMED')
        self.assertEqual(items[0]['report']['capture_gap'],'右侧笔画')

    def test_shadow_capture_sends_isolated_ink_to_the_first_recognition(self):
        frame = np.full((80,90,3),255,np.uint8)
        cv2.rectangle(frame,(24,21),(64,59),(15,15,15),4)
        original = frame.copy()
        original[:,45:] //= 3
        tracking = {'finish_event':'settled_glyph', 'shadow_compensated':True}
        with patch('calligraphy_tutor.automatic_tutor.verify_character', return_value='田') as read:
            self.assertEqual(read_live_character(frame,original,tracking,None,'local',Event()),'田')
        np.testing.assert_array_equal(read.call_args.args[0],live_ocr_crop(frame))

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

    def test_page_capture_retains_native_pixels_around_detected_paper(self):
        ui = self.ui
        frame = np.random.default_rng(3).integers(0,256,(240,400,3),dtype=np.uint8)
        ui.frame, ui.frame_time = frame, time.monotonic()
        with patch.object(ui, 'detect_camera_paper', return_value=(30,20,330,190)), \
                patch.object(ui, 'submit_auto') as submit:
            ui.capture_page()
        self.assertTrue(submit.call_args.kwargs['whole_page'])
        np.testing.assert_array_equal(submit.call_args.args[0], frame[8:222,18:372])

    def test_camera_title_updates_when_measured_stream_rate_arrives(self):
        ui = self.ui
        frame = np.zeros((100,180,3),np.uint8)
        ui.frame, ui.frame_time = frame, 1.0
        ui.preview_time = 2.0
        ui.cap.latest.return_value = (2.0,frame,None)
        ui.cap.format_name, ui.cap.fps = 'YUY2',5.6
        ui.cap.resolution = ui.camera_resolution
        ui.cap.control_result = ui.cap.zoom_view_result = None
        with patch.object(ui,'update_writing'), patch.object(ui,'update_paper_zoom'):
            ui.tick()
        title = ui.camera_panel.cget('text')
        self.assertIn('YUY2',title)
        self.assertIn('5.6 帧/秒',title)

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
        third = second.copy()
        cv2.rectangle(third, (110,190), (127,208), (10,10,10), 2)

        for i, frame in enumerate([blank]*7 + [first]*14 + [second]*14 + [third]*14, 1):
            ui.frame = frame
            ui.update_writing(i/10)

        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(len(ui.live_pending), 2)
        self.assertEqual(len(ui.live_history), 3)
        self.assertTrue(all((folder/'practice.png').is_file() for folder in ui.live_history))
        self.assertFalse(ui.auto_cancel.is_set())
        self.assertGreater(ui.last_capture_box[1][1], 180)
        with patch('calligraphy_tutor.app.read_live_character', return_value='略') as read, \
                patch('calligraphy_tutor.app.assess_page', return_value=()):
            for stamp in (5.1,5.3,5.5):
                self.jobs.pop(0)()
                ui.update_auto()
                ui.update_writing(stamp)
        crops = [call.args[2] for call in read.call_args_list]
        self.assertEqual(len(crops), 3)
        self.assertTrue(all(crop['finish_event'] == 'settled_glyph' for crop in crops))
        self.assertLess(crops[0]['glyph_bbox_xywh'][1], crops[1]['glyph_bbox_xywh'][1])
        self.assertLess(crops[1]['glyph_bbox_xywh'][1], crops[2]['glyph_bbox_xywh'][1])
        self.assertFalse(ui.live_pending)
        self.assertFalse(ui.busy)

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

    def test_manual_picker_redraws_on_same_frame_and_keeps_isolated_edge_pixels(self):
        from calligraphy_tutor.engine import read_image

        ui = self.ui
        ui.root.deiconify()
        ui.root.update()
        previous = self.submit()
        errors = []
        ui.root.report_callback_exception = lambda kind, exc, tb: errors.append(exc)
        # The selected glyph has a tapered tip and an isolated shadow at the edges.
        frame = np.full((480, 640, 3), 245, np.uint8)
        frame[375:465, 190:280] = self.frame
        frame[440, 190] = (104, 135, 143)
        frame[452, 279] = (171, 181, 185)
        ui.frame = frame.copy()
        ui.frame_time = time.monotonic()
        ui.recapture_button.invoke()
        ui.root.update()
        window = ui.recapture_window
        canvas, buttons = window.winfo_children()
        hint, cancel, confirm = buttons.winfo_children()
        ui.frame.fill(255)  # The camera has moved on.

        def draw(x, y, x2, y2):
            canvas.event_generate('<ButtonPress-1>', x=x, y=y)
            canvas.event_generate('<B1-Motion>', x=x2, y=y2)
            canvas.event_generate('<ButtonRelease-1>', x=x2, y=y2)
            confirm.invoke()
            ui.root.update()
            self.assertEqual(errors, [])

        draw(190, 375, 200, 385)
        self.assertIn('太小', hint.cget('text'))
        draw(206, 375, 280, 465)
        self.assertIn('左', hint.cget('text'))
        self.assertIs(ui.roi_window, window)
        self.assertFalse(previous.is_set())
        self.assertEqual(len(self.jobs), 1)
        draw(280, 465, 190, 375)
        self.assertIsNone(ui.roi_window)
        self.assertIsNone(ui.recapture_window)
        self.assertFalse(window.winfo_exists())
        self.assertTrue(previous.is_set())
        self.assertEqual(len(self.jobs), 2)
        self.assertIn('已框取', ui.practice_status.get())
        expected = frame[375:465, 190:280]
        np.testing.assert_array_equal(ui.finalview._source, cv2.cvtColor(expected, cv2.COLOR_BGR2RGB))
        np.testing.assert_array_equal(read_image(ui.live_history_folders[0]/'practice.png'), expected)

    def test_zoom_slider_and_wheel_submit_latest_value_and_follow_the_driver(self):
        ui = self.ui
        camera = ui.cap
        camera.controls = {'zoom': (100, None)}
        camera.zoom_view_result = None
        ui.update_camera_zoom()
        self.assertTrue(ui.camera_zoom_scale.instate(('disabled',)))
        ui.frame = np.zeros((480,640,3), np.uint8)
        ui.roi = (150,100,380,240)
        ui.rotate_preview = True
        ui.update_camera_zoom()
        self.assertFalse(ui.camera_zoom_scale.instate(('disabled',)))
        self.assertEqual(ui.camera_zoom_value.get(), 100)
        with patch('calligraphy_tutor.app.time.monotonic', return_value=50):
            ui.wheel_camera_zoom(Mock(num=0, delta=120))
            self.assertEqual(ui.camera_zoom_value.get(), 105)
            ui.wheel_camera_zoom(Mock(num=5, delta=0))
            self.assertEqual(ui.camera_zoom_value.get(), 100)
            ui.camera_zoom_scale.set(117)
            ui.camera_zoom_scale.set(123)
            ui.update_camera_zoom()
        camera.request_control.assert_not_called()
        with patch('calligraphy_tutor.app.time.monotonic', return_value=51):
            ui.update_camera_zoom()
        camera.request_control.assert_called_once_with(action='zoom_view', value=(123, (110,140,380,240)))
        ui.update_camera_zoom()
        self.assertTrue(ui.camera_zoom_pending)
        camera.controls = {'zoom': (120, None)}
        camera.zoom_view_result = ui.last_control_result = ('zoom', True, '变焦已设为 120。')
        ui.update_camera_zoom()
        self.assertFalse(ui.camera_zoom_pending)
        self.assertEqual(ui.camera_zoom_value.get(), 120)
        ui.writer = Mock()
        ui.update_camera_zoom()
        self.assertTrue(ui.camera_zoom_scale.instate(('disabled',)))
        ui.writer = None

    def test_drag_on_zoom_track_enlarges_preview_when_camera_cannot_report_zoom(self):
        ui = self.ui
        ui.root.attributes('-alpha', 0)
        ui.root.deiconify()
        ui.root.update()
        frame = np.full((480,640,3), 240, np.uint8)
        cv2.rectangle(frame, (150,100), (430,340), (20,20,20), 4)
        ui.frame, ui.frame_time = frame, time.monotonic()
        ui.roi = (150,100,280,240)
        ui.cap.controls = {'zoom': (None, None)}
        ui.cap.control_result = ui.cap.zoom_view_result = None
        ui.cap.resolution = ui.camera_resolution
        ui.cap.latest.return_value = (ui.frame_time+1, frame, None)
        ui.update_camera_zoom()
        ui.root.update_idletasks()
        scale = ui.camera_zoom_scale
        self.assertFalse(scale.instate(('disabled',)))
        self.assertEqual(ui.camera_zoom_label.cget('text'), '预览')
        left, y = scale.coords(1)
        right, _ = scale.coords(2.5)
        self.assertGreater(right, left)
        scale.event_generate('<ButtonPress-1>', x=(left+right)//2, y=y)
        scale.event_generate('<B1-Motion>', x=right, y=y)
        scale.event_generate('<ButtonRelease-1>', x=right, y=y)
        self.assertEqual(ui.camera_preview_zoom, 2.5)
        view_bounds = ui.camera_preview_region(frame)
        self.assertEqual(view_bounds, (162,124,256,192))
        with patch.object(ui, 'update_writing'), patch.object(ui, 'camera_preview', wraps=ui.camera_preview) as preview:
            ui.tick()
        self.assertEqual(preview.call_args.args[0].shape, (192,256,3))
        self.assertIs(ui.frame, frame)
        np.testing.assert_array_equal(ui.crop(), frame[100:340,150:430])
        ui.cap.request_control.assert_not_called()
        ui.preview.event_generate('<MouseWheel>', delta=-120)
        self.assertAlmostEqual(ui.camera_preview_zoom, 2.42)
        scale.event_generate('<ButtonPress-1>', x=left, y=y)
        self.assertEqual(ui.camera_preview_region(frame), (0,0,640,480))

    def test_rejected_zoom_in_keeps_the_gesture_as_preview_zoom(self):
        ui = self.ui
        ui.frame = np.zeros((480,640,3), np.uint8)
        ui.cap.controls = {'zoom': (0, None)}
        ui.cap.zoom_view_result = None
        ui.update_camera_zoom()
        with patch('calligraphy_tutor.app.time.monotonic', side_effect=[50, 51]):
            ui.camera_zoom_scale.set(40)
            ui.update_camera_zoom()
        ui.cap.request_control.assert_called_once_with(action='zoom_view', value=(40, None))
        ui.cap.zoom_view_result = ui.last_control_result = ('zoom', False, '设备未改变变焦。')
        ui.update_camera_zoom()
        self.assertFalse(ui.camera_zoom_pending)
        self.assertAlmostEqual(ui.camera_preview_zoom, 1.6)
        self.assertAlmostEqual(ui.camera_zoom_value.get(), 1.6)
        self.assertIn('预览变焦', ui.status.get())
        ui.update_camera_zoom()
        ui.cap.request_control.assert_called_once()

    def test_paper_zoom_waits_for_stable_sheet_and_translates_region(self):
        ui = self.ui
        ui.frame = np.zeros((480,640,3), np.uint8)
        ui.roi = (150,100,380,240)
        ui.rotate_preview = True
        for _ in range(3):
            ui.paper_preview_scan = 0.
            ui.update_paper_zoom()
        ui.cap.request_control.assert_called_once_with(action='paper_zoom', value=((110,140,380,240), True))
        self.assertEqual(ui.frame.shape, (480,640,3))
        ui.cap.paper_zoom_result = 'edge'
        for _ in range(3):
            ui.paper_preview_scan = 0.
            ui.update_paper_zoom()
        self.assertEqual(ui.cap.request_control.call_count, 1)
        ui.roi = (110,130,380,240)
        for _ in range(3):
            ui.paper_preview_scan = 0.
            ui.update_paper_zoom()
        self.assertEqual(ui.cap.request_control.call_count, 2)
        ui.cap.request_control.assert_called_with(action='paper_zoom', value=((150,110,380,240), True))

    def test_manual_glyph_overlay_updates_before_review(self):
        ui = self.ui
        self.submit()
        old = ui.overlayview._source.tobytes()
        select = self.pick_current()
        with patch('calligraphy_tutor.app.study_overlay', return_value=np.full_like(self.frame, 111)) as overlay:
            select(3,3,84,84)
        np.testing.assert_array_equal(overlay.call_args.kwargs['original_practice'], self.frame[3:87,3:87])
        self.assertNotEqual(ui.overlayview._source.tobytes(), old)
        np.testing.assert_array_equal(ui.overlayview._source, np.full_like(self.frame, 111))
        self.assertTrue(ui.busy)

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
            self.assertFalse(ui.live_pending)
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
        self.assertFalse(token.is_set())
        self.assertEqual(len(self.jobs),1)
        self.assertEqual(len(ui.live_pending),1)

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
