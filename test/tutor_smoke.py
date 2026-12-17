"""Run the ordinary evaluation entry point with generated, non-user images."""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor.engine import evaluate
from calligraphy_tutor.profiles import WORKS


def glyph(vertical_x):
    image = np.full((360, 360, 3), 250, np.uint8)
    cv2.line(image, (52, 148), (305, 148), (24, 24, 24), 14, cv2.LINE_AA)
    cv2.line(image, (vertical_x, 43), (vertical_x, 307), (24, 24, 24), 25, cv2.LINE_AA)
    return image


def main():
    os.environ["CALLIGRAPHY_ENGINE"] = "ollama"
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3-vl:4b-instruct")
    parser.add_argument("--repeat", type=int, choices=range(1, 11), default=1)
    args = parser.parse_args()
    observations = []
    for _ in range(args.repeat):
        folder = ROOT / "data" / "smoke" / uuid4().hex
        started = time.monotonic()
        report = evaluate(glyph(196), glyph(174), [], WORKS[0], "十",
                          "测试用合成图，非帖本图像", folder, args.model)
        observations.append({"status": report["status"],
                             "report": str(folder / "report.json"),
                             "seconds": round(time.monotonic() - started, 3),
                             "error": report.get("error") or report.get("validation_error")})
    elapsed = sorted(row["seconds"] for row in observations)
    summary = {"fixture": "synthetic", "model": args.model, "count": len(elapsed), "observations": observations,
               "p50": elapsed[math.ceil(len(elapsed) * .50) - 1],
               "p95": elapsed[math.ceil(len(elapsed) * .95) - 1]}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if all(row["status"] == "MODEL_REPORT_VALIDATED" for row in observations) else 1


if __name__ == "__main__":
    raise SystemExit(main())
