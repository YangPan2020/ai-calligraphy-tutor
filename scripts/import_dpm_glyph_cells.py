"""Install numbered museum reference glyphs from locally checked cell coordinates."""
import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor.comparison import horizontal_stroke
from calligraphy_tutor.engine import geometry, read_image
from calligraphy_tutor.library import Library
from calligraphy_tutor.numbered_reference import numbered_index
from calligraphy_tutor.qinli_crop import TEXTURED_RUBBING_METHOD, frame_rubbing


EDITIONS = {
    'zhao-luoshen': ('赵孟頫行书洛神赋卷', 'dpm', False),
    'zhao-lanting': ('赵孟頫行书临兰亭序卷', 'dpm', False),
    'ouyang-jiucheng': ('九成宫醴泉铭', 'dpm', True),
    'zhiyong-qianziwen': ('智永真书千字文', 'dpm', True),
    'zhiyong-ink': ('智永真书千字文墨迹版', 'yac', False),
    'yan-dongfang': ('东方朔画赞碑', 'local', True),
    'shengjiao': ('集王圣教序', 'jiguzuo', True),
    'zhao-xianju': ('赵孟頫行书闲居赋卷', 'npm', False),
    'zhao-former-red-cliff': ('赵孟頫赤壁赋', 'npm', False),
    'zhao-latter-red-cliff': ('赵孟頫后赤壁赋', 'npm', False),
}
CROP_METHOD = 'dpm-cells-2'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_png(path, image):
    ok, encoded = cv2.imencode('.png', image)
    if not ok:
        raise ValueError(f'无法编码图片 {path.name}')
    temporary = path.with_suffix('.tmp')
    encoded.tofile(str(temporary))
    temporary.replace(path)


def isolate(crop, rubbing, *, character=None, ink_cutoff=None, keep_texture=False):
    """Find ink or light rubbing marks and retain real pixels for the preview."""
    height, width = crop.shape[:2]
    if min(height, width) < 20:
        return None
    if rubbing:
        channel = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        threshold = cv2.THRESH_BINARY
    else:
        channel = crop[:, :, 2]
        threshold = cv2.THRESH_BINARY_INV
    if ink_cutoff is None:
        cutoff, mask = cv2.threshold(channel, 0, 255, threshold | cv2.THRESH_OTSU)
    else:
        cutoff, mask = cv2.threshold(channel, ink_cutoff, 255, threshold)
    if rubbing and not 66 <= cutoff <= 190:
        return None

    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep = np.zeros(len(stats), dtype=bool)
    minimum = max(14, round(mask.size * (.0026 if rubbing else .0014)))
    for component, (x, y, w, h, area) in enumerate(stats[1:], 1):
        if area < minimum:
            continue
        margin = max(3, round(min(height, width) * .023))
        edge = x < margin or y < margin or x + w > width - margin or y + h > height - margin
        if edge:
            if area >= mask.size * (.013 if rubbing else .009):
                return None
            continue
        if rubbing and area > .23 * mask.size and area / (w * h) > .7:
            return None
        keep[component] = True

    ink = keep[labels].astype(np.uint8)
    points = cv2.findNonZero(ink)
    if points is None:
        return None
    x, y, w, h = cv2.boundingRect(points)
    thin_horizontal = character == '一' and horizontal_stroke(ink[y:y+h, x:x+w])
    if ((min(w, h) < min(width, height) * .15 and not thin_horizontal)
            or np.mean(ink) < (.008 if thin_horizontal else .017) or np.mean(ink) > .53):
        return None

    try:
        if keep_texture:
            foreign = (~keep) & (stats[:, cv2.CC_STAT_AREA] >= minimum)
            foreign[0] = False
            red_seal = crop[:, :, 2].astype(np.int16) - crop[:, :, 1] > 65
            sample = frame_rubbing(crop, ink, foreign[labels] | red_seal)
        else:
            sample = frame_glyph(crop, ink, (x, y, w, h))
        return sample if sample is not None and not geometry(sample[1], character=character)['警告'] else None
    except ValueError:
        return None


def frame_glyph(crop, ink, bbox):
    """Center the measured outline in a square while retaining the source stroke pixels."""
    x, y, width, height = bbox
    longest = max(width, height)
    radius = max(2, round(longest * .012))
    border = radius * 3
    pixel_area = np.s_[max(0, y-border):y+height+border,
                       max(0, x-border):x+width+border]
    source = crop[pixel_area]
    mask = ink[pixel_area]
    if min(x, y, crop.shape[1] - x - width, crop.shape[0] - y - height) < 3:
        return None

    background = tuple(float(value) for value in np.median(crop[ink == 0], axis=0))
    support = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                                       (radius * 2 + 1, radius * 2 + 1)))
    alpha = cv2.GaussianBlur(support.astype(np.float32), (0, 0), max(.6, radius / 2))
    original = np.clip(source * alpha[:, :, None] + np.asarray(background)
                       * (1 - alpha[:, :, None]), 0, 255).astype(np.uint8)
    clean = cv2.cvtColor(255 - 255 * mask, cv2.COLOR_GRAY2BGR)

    top = min(border, y)
    left = min(border, x)
    side = longest + 2 * round(longest * .16) + 2 * border
    offset_x = (side - width) // 2 - left
    offset_y = (side - height) // 2 - top
    return tuple(cv2.copyMakeBorder(
        image, offset_y, side - image.shape[0] - offset_y,
        offset_x, side - image.shape[1] - offset_x, cv2.BORDER_CONSTANT, value=background_color
    ) for image, background_color in ((original, background), (clean, (255, 255, 255))))


def install(root, key, *, check_only=False):
    work, institution_key, rubbing = EDITIONS[key]
    keep_texture = key == 'shengjiao'
    crop_method = TEXTURED_RUBBING_METHOD if keep_texture else CROP_METHOD
    source_name = f'source-{key}-{institution_key}'
    source_dir = root / source_name
    manifest_dir = ROOT / 'references' / source_name
    if not (manifest_dir / 'glyph-cells.json').is_file():
        manifest_dir = source_dir
    page_manifest = json.loads((manifest_dir / 'pages.json').read_text('utf8'))
    native_source_preview = page_manifest.get('native_source_preview', key == 'shengjiao')
    image_directory = page_manifest.get('image_directory', source_dir.name)
    if Path(image_directory).name != image_directory or image_directory in ('', '..'):
        raise ValueError('图档目录必须是参考库下的目录名')
    image_dir = root / image_directory
    cells = json.loads((manifest_dir / 'glyph-cells.json').read_text('utf8'))
    if 'transcription' in page_manifest:
        transcript = manifest_dir / page_manifest['transcription']
        reading = ''.join(cell[3] or '' for cell in cells)
        if (digest(transcript) != page_manifest['transcription_sha256']
                or reading != transcript.read_text('utf8').strip()):
            raise ValueError('编号字位与馆藏释文不一致')
    pages = {row['page']: row for row in page_manifest['pages']}
    institution = page_manifest.get('institution', '故宫博物院')
    edition = f"{institution} {page_manifest['accession']}"
    license_status = page_manifest.get('license', '馆藏图版，本地临写参考')
    credit = {key: page_manifest[key] for key in ('attribution', 'license_url')
              if key in page_manifest}
    index = numbered_index(root, work)
    previous = {e['number']: e for e in json.loads(index.read_text('utf8'))} if index.exists() else {}
    if not check_only:
        library = Library(root)
        backup = root / f'references.sqlite.pre-{key}-{datetime.now():%Y%m%d-%H%M%S-%f}.bak'
        with closing(sqlite3.connect(library.db)) as source, closing(sqlite3.connect(backup)) as target:
            source.backup(target)
    seen = set()
    entries = []
    last_page = None
    for number, (page, col, row, char, coords, note, *review) in enumerate(cells, 1):
        # Older manifests omit review metadata or provide a Boolean approval.
        decision = review[0] if review else True
        if len(review) > 1 or not isinstance(decision, (bool, dict)):
            raise ValueError(f'字位审核状态无效 #{number:04d}')
        if isinstance(decision, dict):
            approved = decision.get('approved')
            closed = decision.get('closed_reason')
            transcription_source = decision.get('transcription_source')
            ink_cutoff = decision.get('ink_cutoff')
            if (not isinstance(approved, bool)
                    or closed not in (None, 'source_damaged', 'no_standalone_glyph')
                    or (approved and closed)
                    or (closed and not note)
                    or (ink_cutoff is not None
                        and (type(ink_cutoff) is not int or not 1 <= ink_cutoff <= 254))
                    or (transcription_source is not None
                        and not isinstance(transcription_source, str))):
                raise ValueError(f'字位审核状态无效 #{number:04d}')
        else:
            approved = decision
            closed = transcription_source = ink_cutoff = None
        cell_key = (page, col, row)
        if cell_key in seen or (seen and page < last_page):
            raise ValueError(f'字位重叠或页序错误 {cell_key}')
        seen.add(cell_key)
        info = pages[page]
        if page != last_page:
            image_path = image_dir / info['file']
            if digest(image_path) != info['sha256']:
                raise ValueError(f'原图校验失败 {image_path.name}')
            image = read_image(image_path)
            last_page = page
        x0, y0, x1, y1 = coords
        height, width = image.shape[:2]
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError(f'裁剪坐标越界 {cell_key}')
        crop = image[y0:y1, x0:x1]
        isolated = isolate(crop, rubbing, character=char, ink_cutoff=ink_cutoff,
                           keep_texture=keep_texture) if char and approved else None
        usable = isolated is not None
        rid = None
        preview = source_dir / 'pending' / f'{number:04}.png'
        position = f'第{col}列第{row}字'
        bbox = [x0, y0, x1-x0, y1-y0]
        if usable and not check_only:
            original, clean = isolated
            old = previous.get(number, {})
            if (old.get('character') == char and old.get('bbox_xywh') == bbox
                    and old.get('page_sha256') == info['sha256']
                    and old.get('ink_cutoff') == ink_cutoff
                    and old.get('crop_method') == crop_method and old.get('ref_id')):
                rid = old['ref_id']
                library.load(rid)
            else:
                page_label = info.get("label", f"图版{page}")
                location = f"{edition} · {page_label} · {position}"
                rid = library.add(work, char, location, clean, edition=edition,
                                  page_label=info.get("label", str(page)), bbox=bbox, original_sha256=info['sha256'],
                                  license_status=license_status, polarity='black-on-white',
                                  user_confirmed=False)
            preview = root / (rid + '-original.png')
            write_png(preview, original)
        if native_source_preview:
            # Keep the practice display independent of the scoring mask and crop.
            position_name = '-'.join(map(str, (number, x0, y0, x1, y1)))
            preview = source_dir / 'source-crops' / f'{position_name}.png'
        if (native_source_preview or not usable) and not check_only:
            preview.parent.mkdir(parents=True, exist_ok=True)
            write_png(preview, crop)
        entries.append(dict(work=work, number=number, page=page, position=position,
                            character=char, edition=edition, source_url=page_manifest['source'],
                            bbox_xywh=bbox, page_sha256=info['sha256'], crop_method=crop_method,
                            preview=preview.relative_to(root).as_posix(), ref_id=rid,
                            review=('image_checked' if usable else closed or
                                    ('text_checked_crop_unusable' if char else 'unconfirmed_reading')),
                            review_note=note or ('' if usable else '字形触边、模糊或背景干扰，留作复核'),
                            **credit))
        if 'label' in info:
            entries[-1]['page_label'] = info['label']
        if native_source_preview:
            entries[-1]['native_source_preview'] = True
        if transcription_source:
            entries[-1]['transcription_source'] = transcription_source
        if ink_cutoff is not None:
            entries[-1]['ink_cutoff'] = ink_cutoff
    usable_count = sum(e['review'] == 'image_checked' for e in entries)
    if not check_only:
        if not usable_count:
            raise ValueError('没有通过质量检查的样字')
        index.parent.mkdir(parents=True, exist_ok=True)
        temporary = index.with_suffix('.tmp')
        temporary.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + '\n', 'utf8')
        library.confirm_edition_entries(work, edition, [e['ref_id'] for e in entries if e['ref_id']])
        temporary.replace(index)
    return len(entries), usable_count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('edition', nargs='+', choices=tuple(EDITIONS))
    parser.add_argument('--library', type=Path, default=ROOT / 'data' / 'references')
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    cv2.setNumThreads(2)
    for edition in args.edition:
        total, usable_count = install(args.library, edition, check_only=args.check_only)
        print(f'{edition} {usable_count}/{total}', flush=True)
