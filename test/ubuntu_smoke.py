"""Ubuntu desktop smoke with real Tk, OpenCV and SQLite but no USB camera or AI."""
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import font
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calligraphy_tutor import app
from calligraphy_tutor.camera_settings import CameraSettings
from calligraphy_tutor.recording import verify_recording


def main():
    if not sys.platform.startswith('linux') or app.CAMERA_BACKENDS != {'V4L2': cv2.CAP_V4L2}:
        raise RuntimeError('需要 Linux 和 V4L2 后端')
    for key in ('CAMERA_PREVIEW', 'AUTO_TUTOR', 'WINDOWS_CAMERA', 'REVIEW_SAMPLE'):
        os.environ.pop('CALLIGRAPHY_' + key, None)
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        app.DATA = folder / 'sessions'
        root = tk.Tk()
        errors = []
        root.report_callback_exception = lambda kind, error, tb: errors.append(error)
        try:
            ui = app.App(root)
            ui.char.set('十')
            root.update()
            print('Tk', root.tk.call('info', 'patchlevel'), '字体', font.Font(root, family=app.UI_FONT).actual('family'))
            canvas = np.full((240, 320, 3), 255, np.uint8)
            cv2.putText(canvas, 'H', (80,180), cv2.FONT_HERSHEY_SIMPLEX, 5, (0,0,0), 10)
            sample = folder / '合成 习作.png'
            app.save_image(sample, canvas)
            with patch.object(app.filedialog, 'askopenfilename', return_value=str(sample)), \
                    patch.object(app.messagebox, 'showerror', side_effect=RuntimeError('图片导入失败')):
                ui.load_final()
            settings = CameraSettings(ui)
            root.update()
            if ui.cap is not None or ui.final is None or errors:
                raise RuntimeError(f'桌面或图片导入异常 {errors}')
            settings.destroy()
            writer = cv2.VideoWriter(str(folder / 'practice.avi'), cv2.VideoWriter_fourcc(*'MJPG'), 10, (320,240))
            try:
                for _ in range(5):
                    writer.write(canvas)
            finally:
                writer.release()
            if not verify_recording(folder, [0,.1,.2,.3,.4], (320,240))['verified_first_frame_readable']:
                raise RuntimeError('MJPG 回放失败')
            print('Tk 主窗口、镜头设置、合成图片导入、合成录像编解码通过')
        finally:
            root.destroy()


if __name__ == '__main__':
    main()
