"""Replay a local camera recording through the desktop tracker at its sampling cadence."""
import argparse
import json
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calligraphy_tutor.automatic_tutor import live_ocr_crop, verify_character
from calligraphy_tutor.writing_tracker import WritingTracker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path)
    parser.add_argument('--rotate-180', action='store_true')
    parser.add_argument('--ocr', action='store_true', help='Read completed characters with the local default model')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    cap = cv2.VideoCapture(str(args.video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not np.isfinite(fps) or fps <= 0:
        raise SystemExit('Cannot open recording or determine frame rate.')
    cv2.setNumThreads(1)
    tracker = WritingTracker()
    latencies, events = [], []
    frame_index = 0
    step = max(1, int(np.ceil(fps*.075)))
    tip_frames = preview_frames = 0
    try:
        while cap.grab():
            index = frame_index
            frame_index += 1
            if index % step:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                raise RuntimeError(f'Cannot decode frame {index}')
            if args.rotate_180:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            start = time.perf_counter()
            result = tracker.update(frame,index/fps)
            latencies.append((time.perf_counter()-start)*1000)
            tip_frames += result.brush_tip is not None
            preview_frames += tracker.settled.preview is not None
            if not result.completed:
                continue
            x,y,w,h = result.glyph
            event = dict(seconds=round(index/fps,2),box=list(result.glyph),cue=result.finish_event)
            if args.ocr:
                crop = frame[y:y+h,x:x+w]
                start = time.perf_counter()
                event['reading'] = verify_character(live_ocr_crop(crop),cancel=threading.Event())
                event['ocr_seconds'] = round(time.perf_counter()-start,3)
            events.append(event)
    finally:
        cap.release()
    if not latencies:
        raise SystemExit('No frames decoded.')
    report = dict(source_frames=frame_index,sampled_frames=len(latencies),tip_frames=tip_frames,
                  local_ink_preview_frames=preview_frames,p50_ms=round(np.median(latencies),2),
                  p95_ms=round(np.percentile(latencies,95),2),events=events)
    output = json.dumps(report,indent=2,ensure_ascii=False)
    if args.report:
        args.report.write_text(output+'\n',encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
