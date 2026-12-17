"""Send two generated pictures to the configured loopback Ollama service."""
import argparse
import json
import time

import cv2
import numpy as np
import requests

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calligraphy_tutor.engine import image_part


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3-vl:4b-instruct")
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    results = []
    with requests.Session() as client:
        client.trust_env = False
        version = client.get("http://127.0.0.1:11434/api/version", timeout=5, allow_redirects=False)
        version.raise_for_status()
        for label, color, shape in [
            ("红色三角形", (0, 0, 230), "triangle"),
            ("蓝色圆形", (220, 0, 0), "circle"),
        ]:
            image = np.full((320, 320, 3), 255, dtype=np.uint8)
            if shape == "triangle":
                cv2.fillConvexPoly(image, np.array([[160, 38], [45, 265], [275, 265]]), color)
            else:
                cv2.circle(image, (160, 160), 110, color, -1)
            start = time.monotonic()
            prompt = "请给出图里图形的颜色和形状，只写一个短语。"
            image_part_data = image_part(image)
            if args.native:
                url = "http://127.0.0.1:11434/api/chat"
                payload = {"model": args.model, "stream": False, "think": False,
                           "options": {"num_ctx": 4096, "num_predict": 24, "temperature": 0},
                           "messages": [{"role": "user", "content": prompt,
                                         "images": [image_part_data["image_url"]["url"].split(",", 1)[1]]}]}
                if args.model == 'qwen4:35b-a3b':
                    payload['options'].update(draft_num_predict=0, use_mmap=True)
            else:
                url = "http://127.0.0.1:11434/v1/chat/completions"
                payload = {"model": args.model, "stream": False, "temperature": 0, "max_tokens": 100,
                           "messages": [{"role": "user", "content": [
                               {"type": "text", "text": prompt}, image_part_data]}]}
            response = client.post(url, json=payload, timeout=(5, 210 if args.native else 115),
                                   allow_redirects=False)
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code}: {response.text[:500]}")
            data = response.json()
            output = data["message"]["content"] if args.native else data["choices"][0]["message"]["content"]
            fragments = ("红", "三角") if shape == "triangle" else ("蓝", "圆")
            correct = isinstance(output, str) and all(fragment in output for fragment in fragments)
            observation = {"expected": label, "response": output, "correct": correct,
                           "seconds": round(time.monotonic() - start, 3)}
            results.append(observation)
            if args.native:
                print(json.dumps(observation, ensure_ascii=False), file=sys.stderr, flush=True)
        ps = client.get("http://127.0.0.1:11434/api/ps", timeout=5, allow_redirects=False)
        ps.raise_for_status()
    print(json.dumps({"model": args.model, "runtime": version.json(), "test": "synthetic image",
                      "observations": results, "ollama_ps": ps.json()}, ensure_ascii=False, indent=2))
    return 0 if all(result["correct"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
