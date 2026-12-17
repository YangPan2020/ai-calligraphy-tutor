"""Check camera access from the current Windows session without writing pictures."""
import argparse
from pathlib import Path
import sys
import time

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calligraphy_tutor.capture import Camera


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--backend", choices=("DSHOW", "MSMF"), default="DSHOW")
    args = parser.parse_args()
    camera = Camera(args.index, getattr(cv2, "CAP_" + args.backend))
    try:
        started = time.monotonic()
        while time.monotonic()-started < 5:
            _, frame, error = camera.latest()
            if error:
                print(f"{args.backend} {args.index}: {error}")
                return 1
            if frame is not None:
                height, width = frame.shape[:2]
                print(f"{args.backend} {args.index}: {width} x {height} frame available")
                return 0
            time.sleep(.05)
        print(f"{args.backend} {args.index}: no frame in 5 seconds")
        return 1
    finally:
        camera.close(2)


if __name__ == "__main__":
    raise SystemExit(main())
