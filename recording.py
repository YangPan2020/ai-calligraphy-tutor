"""Persist real frame timings and check the saved video can be decoded."""
import json

import cv2


def verify_recording(folder, timestamps, size, nominal_fps=10):
    video = cv2.VideoCapture(str(folder / "practice.avi"))
    try:
        readable, frame = video.read()
        readable = bool(readable and frame.shape[:2][::-1] == size)
    finally:
        video.release()
    span = timestamps[-1] - timestamps[0] if len(timestamps) > 1 else 0
    summary = {
        "schema_version": 1,
        "codec": "MJPG",
        "nominal_fps": nominal_fps,
        "dimensions": list(size),
        "frames_written": len(timestamps),
        "capture_span_seconds": round(span, 3),
        "measured_write_fps": round((len(timestamps)-1)/span, 3) if span > 0 else None,
        "verified_first_frame_readable": readable,
    }
    (folder / "recording.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
