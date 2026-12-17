"""Apply the reviewed Palace Museum Yan Qinli crop coordinates to a local library."""

import argparse
from contextlib import closing
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor.engine import geometry, read_image
from calligraphy_tutor.library import Library
from calligraphy_tutor.qinli_crop import QINLI_CROP_METHOD, isolate_rubbing
from scripts.import_reviewed_dpm_pages import EDITION, normalize_crop

MANIFEST = ROOT / 'references' / 'yan-qinli-recrop.json'


def recrop(root, report=None, *, check_only=False):
    root = Path(root)
    manifest = json.loads(MANIFEST.read_text('utf-8'))
    path = root / 'numbered-glyphs.json'
    entries = json.loads(path.read_text('utf-8'))
    if manifest['schema_version'] != 1:
        raise ValueError('不支持的重裁清单版本')
    by_number = {e['number']:e for e in entries}
    pages = {}
    ready = []
    report_rows = []
    for number, patch in {**manifest['crops'], **manifest.get('isolated_crops', {})}.items():
        entry = by_number[int(number)]
        page = patch['page']
        if (entry['work'],entry['page'],entry['character']) != (
                manifest['work'],page,patch['character']):
            raise ValueError(f'第 {number} 号原帖编号或释字不一致')
        if page not in pages:
            original = root / 'source-yan-qinli-dpm' / f'{page:02}.jpg'
            digest = hashlib.sha256(original.read_bytes()).hexdigest()
            if digest != manifest['page_sha256'][str(page)]:
                raise ValueError(f'册页 {page} 与核对时的原图不一致')
            pages[page] = (read_image(original),digest)
        image,digest = pages[page]
        x,y,right,bottom = patch['bbox_xyxy']
        if not (0 <= x < right <= image.shape[1] and 0 <= y < bottom <= image.shape[0]):
            raise ValueError(f'第 {number} 号的新裁框越界')
        bounds = [x,y,right-x,bottom-y]
        original_crop = image[y:bottom,x:right]
        isolated = 'seeds' in patch
        revision = 2 if isolated else 1
        try:
            if isolated:
                seeds = [(sx-x, sy-y) for sx, sy in patch['seeds']]
                original_crop, clean = isolate_rubbing(original_crop, seeds, patch['cutoff'])
            else:
                clean = normalize_crop(original_crop)
            warnings = geometry(clean, character=entry['character'])['警告']
        except ValueError as error:
            warnings = [str(error)]
        if warnings:
            if isolated:
                raise ValueError(f'第 {number} 号重裁未通过检查：{"、".join(warnings)}')
            report_rows.append([number,entry['character'],page,'保留旧裁图', '、'.join(warnings)])
            continue
        patch_hash = hashlib.sha256(json.dumps(patch,sort_keys=True).encode()).hexdigest()
        current = (entry.get('ref_id') and entry.get('crop_revision') == revision
                   and entry.get('bbox_xywh') == bounds
                   and (not isolated or entry.get('crop_patch_sha256') == patch_hash))
        if not current:
            ready.append((entry,patch,bounds,digest,original_crop,clean,revision,patch_hash))
        result = ('原页逐字检查' if patch['review']=='visual' else '墨迹边界筛查后重裁')
        report_rows.append([number,entry['character'],entry['page'],result,''])

    # Validate the entire source and position mapping before changing the index.
    if ready and not check_only:
        library = Library(root)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        shutil.copy2(path, root / f'numbered-glyphs.pre-qinli-{stamp}.json.bak')
        with closing(sqlite3.connect(library.db)) as source, closing(
                sqlite3.connect(root / f'references.pre-qinli-{stamp}.sqlite.bak')) as backup:
            source.backup(backup)
        for entry,patch,bounds,digest,original_crop,clean,revision,patch_hash in ready:
            caption = f"{EDITION} · 册页{entry['page']} · {entry['position']}"
            rid = library.add(entry['work'],entry['character'],caption,clean,edition=EDITION,
                              page_label=str(entry['page']),bbox=bounds,original_sha256=digest,
                              license_status='馆藏原图，本机参考',polarity='white-on-black',
                              user_confirmed=False)
            original = root / f'{rid}-original.png'
            ok, data = cv2.imencode('.png',original_crop)
            if not ok:
                raise ValueError(f"不能保存第 {entry['number']} 号原拓")
            data.tofile(str(original))
            entry.update(ref_id=rid, bbox_xywh=bounds, bbox_xyxy=patch['bbox_xyxy'],
                         page_sha256=digest, crop_sha256=hashlib.sha256(original.read_bytes()).hexdigest(),
                         preview=original.relative_to(root).as_posix(), crop_revision=revision)
            if revision == 2:
                entry.update(crop_method=QINLI_CROP_METHOD,crop_patch_sha256=patch_hash)
                if entry.get('review') == 'text_checked_crop_unusable':
                    entry['review'] = 'text_checked'
        replacement = path.with_suffix('.tmp')
        replacement.write_text(json.dumps(entries,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        library.confirm_edition_entries(manifest['work'],EDITION,
                                        [e['ref_id'] for e in entries if e.get('ref_id')])
        replacement.replace(path)
    if report is not None:
        audited = {int(row[0]) for row in report_rows}
        report_rows.extend([e['number'],e.get('character'),e['page'],
                            '保留已有裁图，留待对照原页' if e.get('ref_id') else '仅供预览',
                            e.get('review','')] for e in entries if e['number'] not in audited)
        with Path(report).open('w',encoding='utf-8-sig',newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['编号','字','册页','处理结果','备注'])
            writer.writerows(sorted(report_rows,key=lambda row:int(row[0])))
    return len(ready),sum(bool(e.get('ref_id')) for e in entries)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'data'/'references')
    parser.add_argument('--report',type=Path)
    parser.add_argument('--check-only',action='store_true')
    args = parser.parse_args()
    print(recrop(args.root,args.report,check_only=args.check_only))
