"""Portable integration checks. No attached camera or model is needed."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch, Mock

import cv2
import numpy as np

from calligraphy_tutor import app, platform_support as desktop
from calligraphy_tutor.camera_controls import apply_control, read_controls
from calligraphy_tutor.camera_settings import CameraSettings
from calligraphy_tutor.history import write_json_atomic
from calligraphy_tutor.speech_output import speak


class DesktopTests(unittest.TestCase):
    def test_native_backends_only(self):
        linux = desktop.camera_backends('linux')
        windows = desktop.camera_backends('win32')
        self.assertEqual(linux, {'V4L2': cv2.CAP_V4L2})
        self.assertEqual(desktop.choose_backend('自动', linux), (cv2.CAP_V4L2, None))
        self.assertEqual(desktop.choose_backend('自动', windows), (cv2.CAP_DSHOW, cv2.CAP_MSMF))
        self.assertEqual(desktop.choose_backend('MSMF', windows), (cv2.CAP_MSMF, None))

    def test_device_list_is_numeric_and_hotpluggable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('video2', 'video10', 'video0', 'video-by-id', 'video'):
                (root / name).touch()
            self.assertEqual(desktop.video_indices(root), ['0', '2', '10'])
            (root / 'video2').unlink()
            self.assertEqual(desktop.video_indices(root), ['0', '10'])

    def test_opens_unicode_local_files_as_one_argument(self):
        with TemporaryDirectory() as directory, patch.object(desktop, 'IS_WINDOWS', False), \
                patch.object(desktop.subprocess, 'Popen') as popen:
            path = Path(directory) / '临写 报告 (二) & 叠图.html'
            path.touch()
            desktop.open_local(path)
            self.assertEqual(popen.call_args.args[0], ['xdg-open', str(path.resolve())])
            self.assertFalse(popen.call_args.kwargs.get('shell', False))
            with self.assertRaises(FileNotFoundError):
                desktop.open_local(path.with_suffix('.missing'))

    def test_offline_mandarin_uses_utf8_stdin(self):
        with patch('calligraphy_tutor.speech_output.IS_LINUX', True), \
                patch('calligraphy_tutor.speech_output.subprocess.Popen') as popen:
            process = popen.return_value.__enter__.return_value
            process.returncode = process.poll.return_value = 0
            speak('临写「流」')
            self.assertEqual(popen.call_args.args[0][:3], ['espeak-ng', '-v', 'cmn'])
            process.stdin.write.assert_called_once_with('临写「流」'.encode())

    def test_linux_desktop_and_device_preferences(self):
        linux = desktop.camera_backends('linux')
        with TemporaryDirectory() as directory, patch.object(app, 'DATA', Path(directory)/'sessions'), \
                patch.object(app, 'IS_WINDOWS', False), patch.object(app, 'IS_LINUX', True), \
                patch.object(app, 'CAMERA_BACKENDS', linux), patch.object(app, 'Camera') as camera, \
                patch.dict(os.environ, {'CALLIGRAPHY_CAMERA_INDEX':'2','CALLIGRAPHY_CAMERA_PREVIEW':'0',
                                        'CALLIGRAPHY_AUTO_TUTOR':'0','CALLIGRAPHY_REVIEW_SAMPLE':'',
                                        'CALLIGRAPHY_WINDOWS_CAMERA':'1'}):
            write_json_atomic(Path(directory)/'camera-settings.json',
                              {'controls':{'2':{'DSHOW':{'contrast':3},'V4L2':{'contrast':60}}}})
            root = tk.Tk()
            root.withdraw()
            try:
                ui = app.App(root)
                dialog = CameraSettings(ui)
                root.update_idletasks()
                self.assertEqual(dialog.feed.get(), '尚未连接摄像头')
                refresh_id = dialog.refresh_id
                dialog.destroy()
                self.assertNotIn(refresh_id, root.tk.call('after', 'info'))
                camera.assert_not_called()
                self.assertTrue(ui.open_cam())
                self.assertEqual(camera.call_args.args, (2, cv2.CAP_V4L2))
                self.assertIsNone(camera.call_args.kwargs['fallback_backend'])
                self.assertEqual(camera.call_args.kwargs['initial_controls'], {})
                ui.frame = np.zeros((20,20,3), np.uint8)
                ui.cap.active_backend = cv2.CAP_V4L2
                ui.cap.index = 2
                ui.cap.overrides = {'contrast':60}
                ui.save_camera_defaults()
                ui.cap = None
                self.assertTrue(ui.open_cam())
                self.assertEqual(camera.call_args.kwargs['initial_controls'],
                                 {cv2.CAP_V4L2:{'contrast':60}})
            finally:
                root.destroy()
            self.assertIsNone(ui.tick_id)


class ExposureTests(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        self.device.getBackendName.return_value = 'V4L2'
        self.mode = cv2.CAP_PROP_AUTO_EXPOSURE
        self.values = {self.mode:3, cv2.CAP_PROP_EXPOSURE:160, cv2.CAP_PROP_AUTOFOCUS:1,
                       cv2.CAP_PROP_FOCUS:80}
        self.device.get.side_effect = lambda prop: self.values.get(prop, -1)
        self.device.set.side_effect = self.set_property

    def set_property(self, prop, value):
        self.values[prop] = value
        return True

    def test_manual_and_auto_modes_are_distinct_from_focus(self):
        self.assertEqual(read_controls(self.device)['exposure'], (160, True))
        self.assertTrue(apply_control(self.device, 'exposure', 'lock')[0])
        self.assertEqual(self.values[self.mode], 1)
        self.assertEqual(read_controls(self.device)['exposure'], (160, False))
        self.assertTrue(apply_control(self.device, 'exposure', 'auto')[0])
        self.assertEqual(self.values[self.mode], 3)
        self.assertTrue(apply_control(self.device, 'focus', 'lock')[0])
        self.assertEqual(self.values[cv2.CAP_PROP_AUTOFOCUS], 0)

    def test_unsupported_mode_falls_back_and_failed_set_restores_auto(self):
        self.values[self.mode] = 1
        self.device.set.side_effect = lambda p,v: p == self.mode and v != 3 and self.set_property(p,v)
        self.assertTrue(apply_control(self.device, 'exposure', 'auto')[0])
        self.assertEqual(self.values[self.mode], 0)
        self.assertFalse(apply_control(self.device, 'exposure', 'set', 300)[0])
        self.assertEqual(self.values[self.mode], 0)
