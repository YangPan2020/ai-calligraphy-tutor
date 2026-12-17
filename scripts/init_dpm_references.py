"""Build a local DPM reference library from public-source pages and checked coordinates."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import cv2
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor.engine import read_image, save_image
from calligraphy_tutor.library import Library
from scripts.import_reviewed_dpm_pages import EDITION, normalize_crop

PREFIX = 'source-yan-qinli-dpm'
PUBLIC_SOURCE = 'https://www.dpm.org.cn/collection/impres/234175.html'


def load_manifest(name):
    return json.loads((ROOT / 'references' / name).read_text('utf-8'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def get_page(page, destination, local_pages):
    name = '00-cover.jpg' if not page['page'] else f"{page['page']:02d}.jpg"
    path = destination / name
    if local_pages:
        shutil.copyfile(local_pages / name, path)
    else:
        url = urlsplit(page['url'])
        if url.scheme != 'https' or url.netloc != 'img.dpm.org.cn':
            raise ValueError('馆藏图片地址无效')
        with requests.get(page['url'], timeout=(8, 30), allow_redirects=False,
                          headers={'Referer': PUBLIC_SOURCE}) as response:
            if response.status_code != 200:
                raise ValueError(f'册页 {name} 下载失败，HTTP {response.status_code}')
            path.write_bytes(response.content)
    if digest(path) != page['sha256']:
        raise ValueError(f'册页 {name} 与校对时的原图哈希不一致')
    return path


def prepare(destination, local_pages=None):
    destination = Path(destination)
    if destination.exists():
        raise ValueError('参考库目录已存在。请保留现有库，或使用 --output 指定新目录。')
    destination.parent.mkdir(parents=True, exist_ok=True)
    pages = load_manifest('yan-qinli-pages.json')
    glyphs = load_manifest('yan-qinli-glyphs.json')
    by_page = defaultdict(list)
    for entry in glyphs:
        by_page[entry['page']].append(entry)
    with TemporaryDirectory(prefix='dpm-import-', dir=destination.parent) as temporary:
        stage = Path(temporary) / 'references'
        source = stage / PREFIX
        candidates = source / 'candidate-glyphs'
        candidates.mkdir(parents=True)
        (stage / 'preferred-editions.json').write_text(
            json.dumps({'yan_qinli': EDITION}, ensure_ascii=False), 'utf-8')
        library = Library(stage)
        for page in pages:
            original = get_page(page, source, local_pages)
            image = read_image(original)
            height, width = image.shape[:2]
            for entry in by_page[page['page']]:
                x, y, right, bottom = entry['bbox_xyxy']
                if not (0 <= x < right <= width and 0 <= y < bottom <= height):
                    raise ValueError(f"字位 {entry['number']} 的坐标超出册页范围")
                crop = image[y:bottom, x:right]
                preview = candidates / f"{entry['number']:04d}.png"
                save_image(preview, crop)
                entry.update(preview=preview.relative_to(stage).as_posix(),
                             page_sha256=page['sha256'], ref_id=None)
                if not entry.pop('selectable'):
                    continue
                caption = f"{EDITION} · 册页{entry['page']} · {entry['position']}"
                bbox = (x, y, right - x, bottom - y)
                rid = library.add(entry['work'], entry['character'], caption, normalize_crop(crop),
                                  edition=EDITION, page_label=str(entry['page']), bbox=bbox,
                                  original_sha256=page['sha256'], license_status='馆藏原图，本机参考',
                                  polarity='white-on-black')
                raw = stage / (rid + '-original.png')
                save_image(raw, crop)
                entry.update(ref_id=rid, bbox_xywh=list(bbox), crop_sha256=digest(raw))
        (stage / 'numbered-glyphs.json').write_text(
            json.dumps(glyphs, ensure_ascii=False, indent=2) + '\n', 'utf-8')
        stage.rename(destination)
    return sum(bool(entry['ref_id']) for entry in glyphs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'data' / 'references')
    parser.add_argument('--local-pages', type=Path, help='Folder with matching locally saved DPM pages')
    args = parser.parse_args()
    cv2.setNumThreads(1)
    try:
        count = prepare(args.output, args.local_pages)
    except (ValueError, OSError, requests.RequestException) as error:
        parser.exit(1, f'{error}\n')
    print(f'{count} 可用字位 · {args.output}')


if __name__ == '__main__':
    main()

