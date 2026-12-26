import json
import threading
import time
import unittest

import numpy as np

from calligraphy_tutor.automatic_tutor import StablePage, recognize_target
from unittest.mock import patch
from calligraphy_tutor.capture import Camera
from calligraphy_tutor.report_contract import validate_report


class CaptureTests(unittest.TestCase):
    def test_disconnect_invalidates_frame_and_releases(self):
        released = threading.Event()

        class Device:
            def isOpened(self):
                return True

            def set(self, *_):
                pass

            def read(self):
                return False, None

            def release(self):
                released.set()

        camera = Camera(0, 0, factory=lambda *_: Device())
        self.assertTrue(released.wait(1))
        self.assertTrue(camera.close(1))
        stamp, frame, error = camera.latest()
        self.assertIsNone(stamp)
        self.assertIsNone(frame)
        self.assertIn("读取失败", error)


    def test_falls_back_after_failed_first_frame(self):
        first_released = threading.Event()
        second_read = threading.Event()
        frame = np.zeros((2160, 3840, 3), np.uint8)
        calls = []

        class Device:
            def __init__(self, backend):
                self.backend = backend

            def isOpened(self):
                return True

            def read(self):
                if self.backend == 1:
                    return False, None
                second_read.set()
                return True, frame

            def release(self):
                if self.backend == 1:
                    first_released.set()

        def factory(index, backend):
            if backend == 2:
                self.assertTrue(first_released.is_set())
            calls.append((index, backend))
            return Device(backend)

        camera = Camera(0, 1, factory, fallback_backend=2)
        try:
            self.assertTrue(second_read.wait(1))
            deadline = time.monotonic() + 1
            while camera.latest()[1] is None and time.monotonic() < deadline:
                time.sleep(.01)
        finally:
            self.assertTrue(camera.close(1))
        self.assertEqual(calls, [(0, 1), (0, 2)])
        self.assertEqual(camera.active_backend, 2)
        self.assertIs(camera.latest()[1], frame)


class StablePageTests(unittest.TestCase):
    def test_small_camera_noise_does_not_keep_resetting_stability(self):
        rng = np.random.default_rng(4)
        frame = np.full((96, 128, 3), 235, dtype=np.uint8)
        frame[20:80, 44:84] = 20
        page = StablePage()
        for time in (0, .25, .5, .75, 1, 1.25):
            noisy = np.clip(frame.astype(int) + rng.integers(-6, 7, frame.shape), 0, 255).astype(np.uint8)
            self.assertFalse(page.sample(noisy, time))
        self.assertTrue(page.sample(frame, 1.5))
        self.assertFalse(page.sample(frame, 2))


class TargetRecognitionTests(unittest.TestCase):
    def test_locator_box_can_touch_a_stroke_tip(self):
        page = np.full((200,200,3),255,dtype=np.uint8)
        page[92:104,66:150] = 0
        page[65:140,94:106] = 0
        with patch('calligraphy_tutor.automatic_tutor.image_query', return_value='{"box":[250,250,750,750]}'):
            result = recognize_target(page,'十','local')
        self.assertEqual(result[0][:2],('十',(50,50,150,150)))
        self.assertTrue((result[0][2][0]==255).all())


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "target_check": "无法确认",
            "strengths": [],
            "issues": [],
            "next_exercise": {"focus": "布白", "steps": ["重写一次"], "success_check": "检查空白分布"},
            "limitations": ["单张照片"],
        }

    def test_valid_with_no_issues(self):
        self.assertEqual(validate_report(json.dumps(self.report), [{"id": "F"}]), self.report)

    def test_unknown_evidence(self):
        self.report["issues"] = [{
            "location": "左上", "observation": "间距较窄", "comparison": "",
            "uncertainty": "纸纹可见", "suggestion": "留出间隔", "evidence_ids": ["K9"],
        }]
        with self.assertRaisesRegex(ValueError, "不存在"):
            validate_report(json.dumps(self.report), [{"id": "F"}])
import tempfile
from pathlib import Path

from calligraphy_tutor.attempt import Attempt
from calligraphy_tutor.history import practice_history


class AttemptHistoryTests(unittest.TestCase):
    def test_state_order_is_enforced(self):
        with tempfile.TemporaryDirectory() as folder:
            attempt = Attempt(Path(folder))
            with self.assertRaises(ValueError):
                attempt.advance("REPORTED")
            attempt.advance("QUALITY_CHECK")
            attempt.advance("RETAKE_REQUIRED")
            self.assertEqual(attempt.state, "RETAKE_REQUIRED")

    def test_history_ignores_pending_and_other_works(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for index, (work, status) in enumerate([
                ("颜勤礼碑", "MODEL_REPORT_VALIDATED"),
                ("颜勤礼碑", "PENDING"),
                ("竹山堂连句", "MODEL_REPORT_VALIDATED"),
            ]):
                path = root / str(index) / "attempts" / "new" / "report.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({"work": work, "character": "書", "status": status}), "utf-8")
            records = practice_history(root, "颜勤礼碑", "書")
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0][1], root / "0" / "attempts" / "new")
from calligraphy_tutor.history import compare_reports


class HistoryComparisonTests(unittest.TestCase):
    def test_comparable_only_with_identical_reference_and_algorithm(self):
        first = {
            "mode": "exact_reference", "work": "颜勤礼碑", "character": "十",
            "geometry_version": "geometry-1", "profile_schema_version": 1,
            "evidence": [{"id": "R", "sha256": "ref-a"}],
            "metrics": {"同字对比": {"归一化轮廓交并比": 0.5}}
        }
        second = {**first, "metrics": {"同字对比": {"归一化轮廓交并比": 0.6}}}
        self.assertEqual(compare_reports(first, second), {"归一化轮廓交并比": 0.1})
        wrong = {**second, "evidence": [{"id": "R", "sha256": "ref-b"}]}
        self.assertIsNone(compare_reports(first, wrong))
class RecordingTests(unittest.TestCase):
    def test_mjpg_round_trip_preserves_frame_metadata(self):
        import cv2
        import numpy as np
        from calligraphy_tutor.recording import verify_recording
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            writer = cv2.VideoWriter(str(folder / "practice.avi"),
                                     cv2.VideoWriter_fourcc(*"MJPG"), 10, (160, 120))
            try:
                self.assertTrue(writer.isOpened())
                for value in (10, 60, 120):
                    writer.write(np.full((120, 160, 3), value, dtype=np.uint8))
            finally:
                writer.release()
            result = verify_recording(folder, [0.0, 0.1, 0.2], (160, 120))
            self.assertTrue(result["verified_first_frame_readable"])
            self.assertEqual(result["measured_write_fps"], 10)
class CancellationTests(unittest.TestCase):
    def test_cancellation_during_request_cannot_publish_report(self):
        import cv2
        import numpy as np
        from calligraphy_tutor.engine import evaluate
        from unittest.mock import Mock
        image = np.full((200, 200, 3), 255, np.uint8)
        cv2.line(image, (40, 100), (160, 100), (0, 0, 0), 12)
        cv2.line(image, (100, 40), (100, 160), (0, 0, 0), 12)
        cancel = threading.Event()
        session = Mock()
        def reply(*args, **kwargs):
            cancel.set()
            raise InterruptedError('cancelled during transport')
        session.post.side_effect = reply
        with tempfile.TemporaryDirectory() as folder:
            report = evaluate(image,None,[],"颜勤礼碑","十","",folder,session=session,cancel=cancel)
            self.assertEqual(report["status"], "CANCELLED")
            states = [json.loads(row)["state"] for row in (Path(folder)/"events.jsonl").read_text().splitlines()]
            self.assertNotIn("REPORTED", states)
            self.assertIn("CANCELLED", states)
class FeedbackTests(unittest.TestCase):
    def test_feedback_is_separate_and_scoped_to_attempt(self):
        from calligraphy_tutor.history import add_feedback, list_feedback
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            selected = root / "first"
            selected.mkdir()
            report = selected / "report.json"
            report.write_text("{}", encoding="utf-8")
            self.assertEqual(list_feedback(root, selected), [])
            add_feedback(root, selected, "teacher", "重写时让中竖对准字心")
            self.assertEqual(list_feedback(root, selected)[0][:2],
                             ("teacher", "重写时让中竖对准字心"))
            self.assertEqual(list_feedback(root, root / "other"), [])
            self.assertEqual(report.read_text(encoding="utf-8"), "{}")
class ReportPlaceholderTests(unittest.TestCase):
    def test_placeholder_is_not_a_valid_character_check(self):
        with self.assertRaisesRegex(ValueError, '目标字核对'):
            validate_report('{"target_check":" 未完成。 "}', [{'id':'F'}])
class WindowsCameraPhotoTests(unittest.TestCase):
    def test_photo_selection_excludes_preexisting_pictures_and_video(self):
        from calligraphy_tutor.windows_camera import new_photos, photo_snapshot
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            existing = folder / 'existing.jpg'
            existing.write_bytes(b'old')
            baseline = photo_snapshot(folder)
            existing.write_bytes(b'edited')
            taken = folder / 'new.jpg'
            taken.write_bytes(b'new')
            (folder / 'new.mp4').write_bytes(b'video')
            (folder / 'empty.png').touch()
            self.assertEqual(new_photos(folder, baseline), [taken])
class AutomaticTutorTests(unittest.TestCase):
    def test_stable_frame_is_only_emitted_once(self):
        import cv2
        import numpy as np
        from calligraphy_tutor.automatic_tutor import StablePage
        page = np.full((200, 220, 3), 240, np.uint8)
        cv2.rectangle(page,(60,40),(80,150),(20,20,20),-1)
        detection = StablePage()
        self.assertFalse(detection.sample(page,0))
        self.assertFalse(detection.sample(page,1))
        self.assertTrue(detection.sample(page,2))
        self.assertFalse(detection.sample(page,3))
        changed = cv2.flip(page,1)
        self.assertFalse(detection.sample(changed,4))
        self.assertTrue(detection.sample(changed,6))

    def test_disagreement_cannot_select_an_exact_reference(self):
        import numpy as np
        from unittest.mock import Mock,patch
        from calligraphy_tutor.automatic_tutor import assess_page
        crop = np.full((60,80,3), 250, np.uint8)
        library = Mock()
        with tempfile.TemporaryDirectory() as directory, patch('calligraphy_tutor.automatic_tutor.evaluate',return_value={}) as entry:
            folder = Path(directory)/'attempts'
            results = list(assess_page(crop,'颜勤礼碑',folder,library,'test',threading.Event(),
                           recognize=lambda _: [('下',(0,0,80,60),crop)],verify=lambda _: '卜'))
            self.assertFalse(results[0]['has_reference'])
            self.assertFalse(results[0]['confirmed'])
            library.find.assert_not_called()
            self.assertIsNone(entry.call_args.args[1])
class StudyOutputTests(unittest.TestCase):
    def test_identical_glyph_scores_100_and_damaged_reference_is_not_scored(self):
        from calligraphy_tutor.comparison import compare
        from calligraphy_tutor.engine import geometry
        from test.tutor_smoke import glyph
        from calligraphy_tutor.study_scoring import match_score,study_overlay
        example=glyph(175)
        metrics={'习作':geometry(example),'参考':geometry(example),'同字对比':compare(example,example)[0]}
        self.assertEqual(match_score(metrics,'')['value'],100)
        self.assertIsNone(match_score(metrics,'原拓有断裂')['value'])
        self.assertEqual(study_overlay(example,example).shape,(320,320,3))

    def test_voice_summary_uses_score_and_one_exercise(self):
        from calligraphy_tutor.speech_output import summary_for
        report={'character':'下','match_score':{'value':80},'structured':{
            'issues':[],'next_exercise':{'steps':['保持中竖的位置。','第二句。']}}}
        output=summary_for(report)
        self.assertIn('80分',output)
        self.assertIn('保持中竖',output)
        self.assertNotIn('第二句',output)

    def test_auto_worker_waits_for_next_character(self):
        from calligraphy_tutor.automatic_tutor import assess_page
        from unittest.mock import Mock,patch
        import numpy as np
        crop = np.full((60,80,3),250,np.uint8)
        advance,cancel=threading.Event(),threading.Event()
        library = Mock()
        library.find.return_value=[]
        with tempfile.TemporaryDirectory() as directory, patch('calligraphy_tutor.automatic_tutor.evaluate',return_value={}):
            stream=assess_page(crop,'颜勤礼碑',Path(directory)/'page',library,'test',cancel,
                               recognize=lambda _: [('下',(0,0,80,60),crop)]*2,
                               verify=lambda _: '下', advance=advance)
            self.assertEqual(next(stream)['index'],1)
            collected=[]
            worker=threading.Thread(target=lambda: collected.append(next(stream)),daemon=True)
            worker.start()
            try:
                worker.join(.05)
                self.assertTrue(worker.is_alive())
                advance.set()
                worker.join(1)
                self.assertEqual(collected[0]['index'],2)
            finally:
                cancel.set()
                advance.set()
                worker.join(1)
