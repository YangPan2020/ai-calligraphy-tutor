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
from calligraphy_tutor.automatic_tutor import DEFAULT_MODEL, capture_gap, read_live_character
from calligraphy_tutor.comparison import ink_mask
from calligraphy_tutor.library import Library
from calligraphy_tutor.numbered_reference import browse_all_positions, read_numbered_entries
from calligraphy_tutor.writing_tracker import WritingTracker, isolate_new_ink


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path)
    parser.add_argument('--rotate-180', action='store_true')
    parser.add_argument('--ocr', action='store_true', help='Read completed characters with the local default model')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--sample-step', type=int, help='Sample every Nth input frame')
    parser.add_argument('--phase', type=int, default=0, help='First sampled frame, zero based')
    parser.add_argument('--work', help='Copybook title for numbered live mode')
    parser.add_argument('--start-number', type=int, help='First reference number')
    parser.add_argument('--interval', type=int, help='Force the next target every N video seconds')
    args = parser.parse_args()
    if args.sample_step is not None and args.sample_step < 1:
        parser.error('--sample-step must be positive')
    if args.interval is not None and (args.interval < 1 or not args.work):
        parser.error('--interval requires a positive duration and --work')
    if bool(args.work) != (args.start_number is not None):
        parser.error('Use --work together with --start-number')
    entries = []
    if args.work:
        lib = Library(Path(__file__).resolve().parents[1]/'data'/'references')
        all_positions = browse_all_positions(args.work)
        entries = sorted((e for e in read_numbered_entries(lib,args.work)
                          if e['number'] >= args.start_number and (all_positions or e['ref_id'])),
                         key=lambda e:e['number'])
        if not entries or entries[0]['number'] != args.start_number:
            parser.error('Start number is unavailable for this work')
    cap = cv2.VideoCapture(str(args.video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not np.isfinite(fps) or fps <= 0:
        raise SystemExit('Cannot open recording or determine frame rate.')
    cv2.setNumThreads(1)
    tracker = WritingTracker()
    latencies, events = [], []
    frame_index = 0
    step = args.sample_step or max(1, int(np.ceil(fps*.075)))
    if not 0 <= args.phase < step:
        cap.release()
        parser.error('--phase must be in [0, sample-step)')
    current = None
    entry = reference = aspect = None
    base = 0
    marks = ()
    sides = False
    tip_frames = preview_frames = 0
    try:
        while cap.grab():
            index = frame_index
            frame_index += 1
            if index % step != args.phase:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                raise RuntimeError(f'Cannot decode frame {index}')
            if args.rotate_180:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            if entries:
                position = min(int(index/fps/args.interval),len(entries)-1) if args.interval else 0
                if position != current:
                    tracker.reset(keep_sheet=True)
                    current = position
                    entry = entries[current]
                    reference = aspect = None
                    base = 0
                    marks = ()
                    sides = False
                    if entry['ref_id']:
                        reference,_ = lib.load(entry['ref_id'])
                        try:
                            mask = ink_mask(reference,character=entry['character'],reference=True)
                        except ValueError:
                            pass
                        else:
                            marks = tracker.settled.side_marks(mask)
                            aspect = mask.shape[1]/mask.shape[0]
                            sides = aspect >= .78 and tracker.settled.has_separate_sides(mask)
                            base = tracker.settled.base_span(mask)
            start = time.perf_counter()
            result = tracker.update(frame,index/fps,expected_aspect=aspect,expected_base=base,
                                    expected_marks=marks,expected_sides=sides)
            latencies.append((time.perf_counter()-start)*1000)
            tip_frames += result.brush_tip is not None
            preview_frames += tracker.settled.preview is not None
            if not result.completed:
                continue
            x,y,w,h = result.glyph
            event = dict(seconds=round(index/fps,2),box=list(result.glyph),cue=result.finish_event)
            crop = result.capture if result.capture is not None else frame[y:y+h,x:x+w]
            isolated = isolate_new_ink(crop,result.ink_mask)
            if entry:
                event.update(target=entry['character'],number=entry['number'])
                if reference is not None:
                    event['possible_gap'] = capture_gap(isolated,reference,entry['character'])
            if args.ocr:
                start = time.perf_counter()
                tracking = {'finish_event':result.finish_event}
                event['reading'] = read_live_character(isolated,crop,tracking,
                    entry if reference is not None else None,DEFAULT_MODEL,threading.Event())
                event['tracking'] = tracking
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
