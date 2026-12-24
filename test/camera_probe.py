"""Check camera access from the current desktop session without writing pictures."""
import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calligraphy_tutor.capture import AUTO, CAMERA_BACKENDS, CAMERA_START_TIMEOUT, RESOLUTIONS, Camera


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--backend", choices=CAMERA_BACKENDS, default=next(iter(CAMERA_BACKENDS)))
    parser.add_argument("--resolution", choices=RESOLUTIONS, default=AUTO)
    args = parser.parse_args()
    camera = Camera(args.index, CAMERA_BACKENDS[args.backend], resolution=args.resolution)
    try:
        started = time.monotonic()
        preview_reported = False
        ready_at = None
        while True:
            _, frame, error = camera.latest()
            elapsed = time.monotonic() - started
            if error:
                print(f"{args.backend} {args.index}: {error}")
                return 1
            if frame is not None:
                height, width = frame.shape[:2]
                if ready_at is None:
                    ready_at = elapsed
                    codec = camera.format_name or "format unavailable"
                    print(f"{args.backend} {args.index}: {width} x {height} {codec} ready in {elapsed:.2f} s")
                if camera.fps is not None:
                    print(f"Measured capture: {camera.fps:.1f} fps")
                    return 0
                if elapsed - ready_at >= 3:
                    print("No sustained stream after the first frame")
                    return 1
            if not preview_reported and camera.startup_preview is not None:
                preview_reported = True
                print(f"{args.backend} {args.index}: initial preview in {elapsed:.2f} s")
            if ready_at is None and elapsed >= CAMERA_START_TIMEOUT:
                print(f"{args.backend} {args.index}: no usable frame in {elapsed:.2f} s")
                return 1
            time.sleep(.05)
    finally:
        camera.close(2)


if __name__ == "__main__":
    raise SystemExit(main())
