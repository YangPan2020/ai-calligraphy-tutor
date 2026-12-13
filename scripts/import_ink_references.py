"""Install a numbered ink-manuscript edition from column crops and source pages."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

import cv2
import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import geometry, read_image
from library import Library
from numbered_reference import numbered_index
from profiles import get_profile


def ink_crop(image):
    # The red channel suppresses most red seal impressions on warm paper.
    red = image[:, :, 2]
    _, mask = cv2.threshold(red, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    clean = np.zeros_like(mask)
    for i, (x, y, w, h, area) in enumerate(stats[1:], 1):
        if area >= max(5,mask.size*.002):
            clean[labels == i] = 255
    result = cv2.copyMakeBorder(255-clean, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(result, cv2.COLOR_GRAY2BGR)


def collect(manifest, source_dir, local_images):
    for display_page, (page, columns) in enumerate(manifest['pages'],1):
        name = f'{page}.jpg' if manifest.get('image_url_template') else f'{page}.png'
        path = source_dir/name
        if not path.exists():
            if local_images:
                shutil.copyfile(local_images[page], path)
            elif manifest.get('image_url_template'):
                url = manifest['image_url_template'].format(page=page)
                response = requests.get(url, timeout=(8,30), headers={'Referer': manifest['source']})
                response.raise_for_status()
                path.write_bytes(response.content)
            else:
                raise ValueError('请提供三个《自书告身帖》截图的路径。')
        image = read_image(path)
        height, width = image.shape[:2]
        grid_width = manifest.get('grid_width',width)
        grid_height = manifest.get('grid_height',height)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        for col, (left,right,chars,bounds) in enumerate(columns,1):
            spans = bounds if isinstance(bounds[0],list) else list(zip(bounds,bounds[1:]))
            if len(spans) != len(chars):
                raise ValueError(f'第 {page} 页第 {col} 列的字数与坐标数不一致')
            x0,x1 = round(left*width/grid_width),round(right*width/grid_width)
            for row, char in enumerate(chars,1):
                y0,y1 = (round(y*height/grid_height) for y in spans[row-1])
                if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
                    raise ValueError(f'第 {page} 页第 {col} 列第 {row} 字越界')
                crop = image[y0:y1,x0:x1]
                normalized = ink_crop(crop)
                try:
                    usable = char != '?' and not geometry(normalized)['警告']
                except ValueError:
                    usable = False
                yield display_page,col,row,char,(x0,y0,x1-x0,y1-y0),digest,crop,normalized,usable


def install(manifest, root, local_images=None):
    work = manifest['work']
    profile = get_profile(work)['id']
    source_dir = root/('source-'+profile.replace('_','-'))
    source_dir.mkdir(parents=True, exist_ok=True)
    library = Library(root)
    index = numbered_index(root,work)
    index.parent.mkdir(parents=True,exist_ok=True)
    previous = {e['number']:e for e in json.loads(index.read_text('utf-8'))} if index.exists() else {}
    entries = []
    glyphs = list(collect(manifest,source_dir,local_images))
    for number, (page,col,row,char,bbox,digest,crop,clean,usable) in enumerate(glyphs,1):
        position = f'第{col}列第{row}字'
        source = f"{manifest['edition']} · 图{page} · {position}"
        old = previous.get(number,{})
        rid = None
        preview = source_dir/f'glyph-{number:04}.png'
        if usable:
            if (old.get('character') == char and old.get('bbox_xywh') == list(bbox)
                    and old.get('page_sha256') == digest and old.get('ref_id')):
                rid = old['ref_id']
                library.load(rid)
            else:
                rid = library.add(work,char,source,clean,edition=manifest['edition'],
                                  page_label=str(page),bbox=bbox,original_sha256=digest,
                                  license_status='本地参考',polarity='black-on-white')
            preview = root/(rid+'-original.png')
        ok, encoded = cv2.imencode('.png',crop)
        if not ok:
            raise ValueError(f'无法编码字位 {number}')
        encoded.tofile(str(preview))
        entries.append(dict(work=work,number=number,page=page,position=position,
                            character=char if char != '?' else None,edition=manifest['edition'],
                            source_url=manifest['source'],bbox_xywh=list(bbox),page_sha256=digest,
                            preview=preview.relative_to(root).as_posix(),ref_id=rid,
                            review='image_checked' if usable else ('unconfirmed_reading' if char == '?' else 'text_checked_crop_unusable')))
    temp = index.with_suffix('.tmp')
    temp.write_text(json.dumps(entries,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    temp.replace(index)
    library.confirm_edition_entries(work,manifest['edition'],[e['ref_id'] for e in entries if e['ref_id']])
    return len(entries),sum(bool(e['ref_id']) for e in entries)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--images',nargs=3,type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'data'/'references')
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text('utf-8-sig'))
    if manifest['schema_version'] != 1:
        parser.error('不支持的列坐标清单版本')
    print(install(manifest,args.output,dict(enumerate(args.images,1)) if args.images else None))
