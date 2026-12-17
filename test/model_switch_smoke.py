"""Exercise both model selections in one desktop session using generated glyphs."""
import json
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from threading import Event

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor import app
from calligraphy_tutor.vision_adapter import DEFAULT_MODEL

QWEN4 = 'qwen4:35b-a3b'


def wait_for_batch(root, ui):
    until = time.monotonic() + 420
    while ui.busy and time.monotonic() < until:
        root.update()
        time.sleep(.035)
    if ui.busy:
        raise RuntimeError('Automatic review exceeded test budget')
    return ui.auto_items


def main():
    with tempfile.TemporaryDirectory(dir=ROOT / 'data') as directory:
        app.DATA = Path(directory) / 'sessions'
        root = tk.Tk()
        root.withdraw()
        ui = app.App(root)
        try:
            assert ui.model.get() == DEFAULT_MODEL, ui.model.get()
            font = ImageFont.truetype('C:/Windows/Fonts/simkai.ttf', 260)
            paper_image = Image.new('RGB', (480, 800), (250, 250, 250))
            draw = ImageDraw.Draw(paper_image)
            for char, y in (('書', 200), ('法', 600)):
                draw.text((240, y), char, font=font, fill=(24, 24, 24), anchor='mm')
            paper = np.array(paper_image)
            sample = paper[:400].copy()
            for model in (DEFAULT_MODEL, QWEN4):
                ui.model.set(model)
                for page, frame in ((False, sample), (True, paper)):
                    ui.auto_cancel = Event()
                    start = time.monotonic()
                    tracking = None if page else {'finish_event': 'settled_glyph'}
                    ui.submit_auto(frame, tracking=tracking, whole_page=page)
                    items = wait_for_batch(root, ui)
                    observed = [{k: item['report'].get(k) for k in ('character', 'model', 'status', 'error', 'validation_error')}
                                for item in items]
                    result = { 'model': model, 'whole_page': page, 'seconds': round(time.monotonic()-start, 1),
                               'results': observed, 'status': ui.status.get() }
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                    expected = list('書法' if page else '書')
                    assert [item['char'] for item in items] == expected, result
                    assert all(item['confirmed'] and item['report']['model'] == model and
                               item['report']['status'] == 'MODEL_REPORT_VALIDATED' for item in items), result
        finally:
            ui.close()


if __name__ == '__main__':
    main()
