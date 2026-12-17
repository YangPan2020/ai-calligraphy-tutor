"""Download a pinned official Windows release with resumable verified ranges."""
import argparse
import concurrent.futures
import hashlib
from pathlib import Path
import shutil
import subprocess
import time

import requests

VERSION = "v0.40.21"
NAME = "ollama-windows-amd64.zip"
ROOT = Path(__file__).resolve().parents[1] / "data" / "runtime" / f"ollama-{VERSION}"
CHUNK = 8 * 1024 * 1024


def download_part(url, part, start, end, total):
    if part.exists() and part.stat().st_size == end - start + 1:
        return
    for attempt in range(4):
        try:
            with requests.get(url, headers={
                "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity", "Cache-Control": "no-cache",
            }, stream=True, timeout=(12, 20)) as response:
                expected = f"bytes {start}-{end}/{total}"
                if response.status_code != 206 or response.headers.get("Content-Range") != expected:
                    raise ValueError(f"Unexpected range response {response.status_code} for {expected}")
                temp = part.with_suffix(".tmp")
                with temp.open("wb") as output:
                    for block in response.iter_content(1024 * 1024):
                        output.write(block)
                if temp.stat().st_size != end - start + 1:
                    raise ValueError(f"Incomplete part {part.name}")
                temp.replace(part)
            return
        except (requests.RequestException, OSError, ValueError):
            if attempt == 3:
                raise
            time.sleep(attempt + 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true")
    args = parser.parse_args()
    filename = "OllamaSetup.exe" if args.setup else NAME
    release = requests.get(f"https://api.github.com/repos/ollama/ollama/releases/tags/{VERSION}",
                           timeout=15)
    release.raise_for_status()
    asset = next(asset for asset in release.json()["assets"] if asset["name"] == filename)
    expected_hash = asset["digest"].removeprefix("sha256:")
    if len(expected_hash) != 64:
        raise ValueError("Invalid upstream release digest")
    size = asset["size"]
    ROOT.mkdir(parents=True, exist_ok=True)
    archive = ROOT / filename
    if not archive.exists() or archive.stat().st_size != size:
        with requests.get(asset["url"], headers={"Accept": "application/octet-stream"},
                          allow_redirects=False, stream=True, timeout=15) as redirect:
            if not redirect.is_redirect:
                raise ValueError(f"Official release asset redirect returned HTTP {redirect.status_code}")
            url = redirect.headers["Location"]
        cache = ROOT / ("setup-parts" if args.setup else "parts")
        cache.mkdir(exist_ok=True)
        parts = [cache / f"{start:012d}.part" for start in range(0, size, CHUNK)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
            jobs = [executor.submit(download_part, url, part, start, min(start + CHUNK, size) - 1, size)
                    for start, part in zip(range(0, size, CHUNK), parts)]
            for count, done in enumerate(concurrent.futures.as_completed(jobs), 1):
                done.result()
                if count % 16 == 0 or count == len(jobs):
                    print(f"{count}/{len(jobs)} verified ranges received", flush=True)
        combined = archive.with_suffix(".assembly")
        with combined.open("wb") as out:
            for part in parts:
                with part.open("rb") as source:
                    shutil.copyfileobj(source, out)
        combined.replace(archive)
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected_hash:
        raise ValueError("Ollama archive failed official SHA-256 verification")
    print(f"SHA-256 verified: {actual}", flush=True)
    if args.setup:
        return
    subprocess.run(["tar", "-xf", str(archive), "-C", str(ROOT)], check=True)
    subprocess.run([str(ROOT / "ollama.exe"), "--version"], check=True)


if __name__ == "__main__":
    main()
