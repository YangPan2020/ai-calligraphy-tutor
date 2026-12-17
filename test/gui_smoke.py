"""GUI integration using generated images, real Tk and a real local model."""
from pathlib import Path
import argparse
import json
import os
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor import app
from calligraphy_tutor.engine import save_image
from test.tutor_smoke import glyph


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3-vl:4b-instruct")
    parser.add_argument("--record-fixture", action="store_true")
    parser.add_argument("--camera-preview", action="store_true",
                        help="Verify frames from the real camera during model review without saving them.")
    args = parser.parse_args()
    if args.camera_preview and args.record_fixture:
        parser.error('Choose either --camera-preview or --record-fixture')
    os.environ["CALLIGRAPHY_ENGINE"] = "ollama"
    os.environ["CALLIGRAPHY_MODEL"] = args.model
    (ROOT / "data").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "data") as directory:
        folder = Path(directory)
        app.DATA = folder / "sessions"
        reference = folder / "reference.jpg"
        work = folder / "practice.jpg"
        save_image(reference, glyph(174))
        save_image(work, glyph(196))
        root = tk.Tk()
        try:
            ui = app.App(root)
            ui.char.set("十")
            ui.source.set("软件验收生成图，非原帖")
            with patch.object(app.filedialog, "askopenfilename", return_value=str(reference)):
                ui.load_ref()
            if args.record_fixture:
                class FixtureCamera:
                    def latest(self):
                        return time.monotonic(), glyph(196), None

                    def close(self, timeout=0):
                        return True

                ui.cap = FixtureCamera()
                ui.roi = (0, 0, 360, 360)
                root.update()
                until = time.monotonic() + 0.1
                while ui.frame is None and time.monotonic() < until:
                    root.update()
                    time.sleep(0.01)
                ui.start()
                until = time.monotonic() + 1
                while time.monotonic() < until:
                    root.update()
                    time.sleep(0.02)
                ui.stop()
                if not (ui.folder / "practice.avi").is_file():
                    raise RuntimeError("Fixture recording is missing")
            else:
                with patch.object(app.filedialog, "askopenfilename", return_value=str(work)):
                    ui.load_final()
            with patch.object(app.messagebox, "askyesno", return_value=True):
                ui.analyze()
            deadline = time.monotonic() + (220 if args.model == 'qwen4:35b-a3b' else 125)
            if args.camera_preview:
                if not ui.busy:
                    raise RuntimeError('Model review did not start')
                ui.open_cam()
                preview_deadline = time.monotonic() + 8
                frame_stamps = set()
                while ui.busy and time.monotonic() < preview_deadline and len(frame_stamps) < 3:
                    root.update()
                    if ui.frame is not None and ui.preview.image is not None:
                        frame_stamps.add(ui.frame_time)
                    time.sleep(0.03)
                if len(frame_stamps) < 3:
                    raise RuntimeError('No live preview during review: ' + ui.preview.cget('text'))
                height, width = ui.frame.shape[:2]
                print(f'PASS: physical camera preview during review ({width} x {height})', flush=True)
                ui.close_camera()
            while ui.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.03)
            if ui.busy:
                raise RuntimeError("Application analysis did not complete")
            output = ui.output.get("1.0", "end")
            if "下一轮练习" not in output:
                raise RuntimeError(output[:240])
            if not all((ui.attempt / name).is_file() for name in ("report.json", "overlay.jpg")):
                raise RuntimeError("The report or overlay is missing")
            report = json.loads((ui.attempt / "report.json").read_text("utf-8"))
            overlay = next(item for item in report["evidence"] if item["id"] == "O")
            if len(overlay["transform"]["regions"]) != 4:
                raise RuntimeError("Overlay regions were not archived")
            app.add_feedback(app.DATA, ui.attempt, "teacher", "合成回归反馈")
            detail = ui.view_practice(root, ui.attempt, report)
            contents = [child.get("1.0", "end") for frame in detail.winfo_children()
                        for child in frame.winfo_children() if isinstance(child, tk.Text)]
            if not any("下一轮练习" in text and "合成回归反馈" in text for text in contents):
                raise RuntimeError("History did not render the exercise and feedback")
            if args.record_fixture:
                recording = json.loads((ui.folder / "recording.json").read_text("utf-8"))
                if not recording["verified_first_frame_readable"] or recording["frames_written"] < 2:
                    raise RuntimeError("Fixture video playback check failed")
                print("PASS: synthetic camera feed recorded and decoded")
            print("PASS: GPU tutor, overlay transform, archive, history viewer and feedback")
        finally:
            root.destroy()


if __name__ == "__main__":
    main()
