"""Local page recognition and automatic comparison with indexed reference glyphs."""
import json
import os
from pathlib import Path
import re

import cv2
import numpy as np
import requests

from .passage_match import align_passage, expected_passage_entries, load_passage_entries, nearby_reference_hints
from .comparison import compare, ink_mask, normalized
from .settled_glyph import SettledGlyphDetector
from .capture_lighting import clipped_edges, glare_in_ink, ink_density
from .page_glyphs import expand_glyph_box, glyph_clipped_edges, page_ink_mask
from .vision_adapter import DEFAULT_ENGINE, DEFAULT_MODEL, LocalVisionAdapter
from .engine import evaluate, geometry, image_part, read_image, save_image
from .study_scoring import study_overlay

HAN = re.compile(r"[㐀-䶿一-鿿]")
BOX_LIMIT = 40


class StablePage:
    """Emit a frame after the image settles and omit unchanged pages."""

    def __init__(self):
        self.previous = None
        self.last_saved = None
        self.changed_at = None
        self.reason = '等待摄像头画面'

    @staticmethod
    def prepare(frame):
        gray = cv2.cvtColor(cv2.resize(frame, (128, 96)), cv2.COLOR_BGR2GRAY)
        return cv2.GaussianBlur(gray, (5, 5), 0)

    def remember_capture(self, frame):
        self.last_saved = self.prepare(frame)

    def sample(self, frame, now):
        gray = self.prepare(frame)
        if self.previous is None or (cv2.absdiff(gray, self.previous) > 14).mean() > .035:
            self.changed_at = now
            self.previous = gray
        if now - self.changed_at < 1.5:
            self.reason = '等待纸面稳定。放平写纸并移开手，或点「截取并对照」。'
            return False
        if self.last_saved is not None and self.distance(gray, self.last_saved) < 0.6:
            self.reason = '等待新的习作，或点「截取并对照」重新识别。'
            return False
        if gray.std() < 12 or (gray > 160).mean() < 0.12:
            self.reason = '画面缺少清晰的浅色纸面。可框选书写区，或点「截取并对照」。'
            return False
        self.last_saved = gray.copy()
        return True

    @staticmethod
    def distance(a, b):
        return float(cv2.absdiff(a, b).mean())


def refine_box(page, bounds):
    """Move approximate model boundaries toward nearby whitespace."""
    x0,y0,x1,y1 = bounds
    height,width = page.shape[:2]
    gray = cv2.cvtColor(page,cv2.COLOR_BGR2GRAY)
    ink = gray < 135
    dx,dy = max(4,(x1-x0)//5),max(4,(y1-y0)//5)
    inner = ink[min(y1,y0+dy//2):max(y0+1,y1-dy//2)]
    if inner.size == 0:
        return bounds
    columns = inner.mean(axis=0)

    def boundary(values, center, radius, limit):
        candidates = range(max(1,center-radius),min(limit-1,center+radius)+1)
        return min(candidates,key=lambda at: values[max(0,at-1):at+2].mean()
                   + .02*abs(at-center)/radius, default=center)

    x0 = boundary(columns,x0,dx,width)
    x1 = boundary(columns,x1,dx,width)
    if x1-x0 < 26:
        return bounds
    rows = ink[:,x0:x1].mean(axis=1)
    return x0,boundary(rows,y0,dy,height),x1,boundary(rows,y1,dy,height)


def valid_glyphs(page, items, *, whole_page=False):
    height, width = page.shape[:2]
    detections = []
    for entry in items[:BOX_LIMIT]:
        if not isinstance(entry, dict):
            continue
        char, box = entry.get("char"), entry.get("box")
        if not isinstance(char, str) or not HAN.fullmatch(char):
            continue
        if not isinstance(box, list) or len(box) != 4 or not all(type(v) is int for v in box):
            continue
        left, top, right, bottom = box
        if not (0 <= left < right <= 1000 and 0 <= top < bottom <= 1000):
            continue
        x0, y0 = round(left * width / 1000), round(top * height / 1000)
        x1, y1 = round(right * width / 1000), round(bottom * height / 1000)
        if not whole_page or min(x1-x0, y1-y0) >= 26:
            detections.append((char, (x0,y0,x1,y1)))
    boxes = [box for _,box in detections]
    ink = page_ink_mask(page) if whole_page and detections else None
    used = []
    for char, original in detections:
        if whole_page:
            x0,y0,x1,y1 = expand_glyph_box(ink, original, boxes)
        else:
            x0,y0,x1,y1 = refine_box(page,original)
        if min(x1-x0, y1-y0) < 26:
            continue
        if any(max(0,min(x1,c)-max(x0,a))*max(0,min(y1,d)-max(y0,b)) >
               0.45 * min((x1-x0)*(y1-y0),(c-a)*(d-b)) for a,b,c,d in used):
            continue
        crop = page[y0:y1, x0:x1].copy()
        if not whole_page:
            try:
                if geometry(crop)['警告']:
                    continue
            except ValueError:
                continue
        used.append((x0,y0,x1,y1))
        yield char, (x0,y0,x1,y1), crop


def image_query(image,prompt,model,schema=None,max_tokens=80, *, cancel=None):
    engine = os.getenv("CALLIGRAPHY_ENGINE", DEFAULT_ENGINE)
    with requests.Session() as client:
        client.trust_env = False
        return LocalVisionAdapter(engine).generate(
            client,model,[{"role":"user","content":[{"type":"text","text":prompt},image_part(image)]}],
            schema=schema,max_tokens=max_tokens,temperature=0,cancel=cancel,
            timeout=210 if model == "qwen4:35b-a3b" else 115)


def recognize_page(page, model=DEFAULT_MODEL, *, cancel=None, whole_page=False, split=True):
    prompt = (
        "读这张照片中的手写汉字。只返回完整、可辨认且边界互不重叠的单字，"
        "按竖排从右向左、列内从上到下排列。保留写出的繁体或异体字形，不转成简体。"
        "忽略纸外物品、手、笔、残字和无法确定的字。"
        "给每个字留白后填写坐标 [左,上,右,下]，单位为整图的千分比，左上为原点，范围0至1000。"
        '返回 JSON，如 {"items":[{"char":"十","box":[100,100,320,340]}]}。无可读字时 items 为空。'
    )
    max_items = BOX_LIMIT if whole_page or cancel is None else 12
    prompt += f'本轮最多返回 {max_items} 个字。重复出现的同一个字也要逐个框出。'
    data = json.loads(image_query(page,prompt,model,schema="json",
                                  max_tokens=2400 if whole_page else 1200 if cancel is not None else 2200,
                                  cancel=cancel))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("整张照片识别结果格式不正确")
    items = list(valid_glyphs(page,data['items'],whole_page=whole_page))
    if whole_page and split and len(data['items']) >= BOX_LIMIT and page.shape[1] >= 320:
        seam = page.shape[1]//2
        overlap = round(page.shape[1]*.14)
        sides = ((0,seam+overlap),(seam-overlap,page.shape[1]))
        tiled = []
        for offset,end in sides:
            if cancel is not None and cancel.is_set():
                return []
            side = recognize_page(page[:,offset:end],model,cancel=cancel,whole_page=True,split=False)
            for char,(x0,y0,x1,y1),crop in side:
                center = offset+(x0+x1)/2
                if (center < seam) == (offset == 0):
                    tiled.append((char,(offset+x0,y0,offset+x1,y1),crop))
        if len(tiled) > len(items):
            # A tile edge is not a page edge. Recut on the original photo.
            ink = page_ink_mask(page)
            boxes = [box for _,box,_ in tiled]
            items = []
            for char,box,_ in tiled:
                x0,y0,x1,y1 = expand_glyph_box(ink, box, boxes)
                items.append((char, (x0,y0,x1,y1), page[y0:y1,x0:x1].copy()))
    if not whole_page or not items:
        return items
    columns = []
    width = float(np.median([box[2]-box[0] for _,box,_ in items]))
    for item in sorted(items,key=lambda item: -(item[1][0]+item[1][2])/2):
        center = (item[1][0]+item[1][2])/2
        if not columns or columns[-1][0]-center > .53*width:
            columns.append((center,[]))
        columns[-1][1].append(item)
    return [item for _,column in columns for item in sorted(column,key=lambda item: item[1][1])]


def recognize_target(page, target, model, *, cancel=None):
    if not HAN.fullmatch(target):
        raise ValueError('请选择一个汉字作为目标')
    enlarged = cv2.resize(page, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC) if max(page.shape[:2]) < 450 else page
    prompt = (
        f'找到纸上手写的「{target}」，忽略键盘和印刷拓本，找到则返回一个完整字框。'
        '坐标是整图归一化0-1000的[左,上,右,下]。'
        '只输出JSON {"box":[100,200,300,400]}。没有则 {"box":null}。'
    )
    data = json.loads(image_query(enlarged, prompt, model, schema='json', max_tokens=100, cancel=cancel))
    if not isinstance(data, dict):
        raise ValueError('目标定位响应格式错误')
    box = data.get('box')
    if not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box):
        return []
    left, top, right, bottom = box
    if not (0 <= left < right <= 1000 and 0 <= top < bottom <= 1000):
        return []
    h, w = page.shape[:2]
    x0,y0,x1,y1 = (round(left*w/1000), round(top*h/1000), round(right*w/1000), round(bottom*h/1000))
    if min(x1-x0,y1-y0) < 24 or min(x0,y0,w-x1,h-y1) < 2:
        return []
    crop = prepare_target_crop(page[y0:y1,x0:x1])
    return [(target,(x0,y0,x1,y1),crop)] if crop is not None else []


def prepare_target_crop(image):
    crop = image.copy()
    gray = cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
    _, ink = cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV|cv2.THRESH_OTSU)
    if max(np.mean(edge > 0) for edge in (ink[0],ink[-1],ink[:,0],ink[:,-1])) > .25:
        return None
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    for i,(x,y,cw,ch,area) in enumerate(stats[1:],1):
        if area <= max(3,ink.size*.015) and (x==0 or y==0 or x+cw==ink.shape[1] or y+ch==ink.shape[0]):
            crop[labels==i] = (255,255,255)
    crop = cv2.copyMakeBorder(crop,4,4,4,4,cv2.BORDER_CONSTANT,value=(255,255,255))
    try:
        if geometry(crop)['警告']:
            return None
    except ValueError:
        return None
    return crop


def live_ocr_crop(crop):
    """Keep the original ink edges and add symmetric page margin for single-glyph OCR."""
    h,w = crop.shape[:2]
    side = max(h,w)
    margin = max(8,side//8)
    top = margin+(side-h)//2
    left = margin+(side-w)//2
    return cv2.copyMakeBorder(crop,top,side+2*margin-h-top,left,side+2*margin-w-left,
                              cv2.BORDER_CONSTANT,value=(255,255,255))


def verify_character(crop, model=DEFAULT_MODEL, *, cancel=None):
    if max(crop.shape[:2]) < 128:
        crop = cv2.resize(crop,None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC)
    char = image_query(crop,"图中单字是什么？只输出一个汉字。保留图中的繁体或异体字形，不转成简体；看不清只输出问号。",model,cancel=cancel).strip()
    return char if HAN.fullmatch(char) else None


def same_character(target, reading):
    # Preserve the observed spelling for display; compare the actual shapes separately.
    return target == reading or {target, reading} in ({'温', '溫'}, {'絕', '絶'})


def read_live_character(frame, original, tracking, selection, model, cancel):
    # Never include the selected character or an earlier reading in the prompt.
    manual = tracking.get('finish_event') == 'manual_glyph'
    use_camera = tracking.get('finish_event') in ('settled_glyph', 'manual_glyph') and original is not None
    isolated_first = bool(tracking.get('shadow_compensated'))
    source = original if use_camera and not isolated_first else frame
    first = verify_character(live_ocr_crop(source), model, cancel=cancel)
    if (cancel.is_set() or not use_camera or (not selection and (first or not manual))
            or (selection and same_character(selection['character'], first))):
        return first
    target = selection['character'] if selection else None
    tracking['isolated_reading' if isolated_first else 'camera_reading'] = first
    second = None
    if manual:
        # A generous manual box can make the glyph tiny after model resizing.
        # Reframe only the OCR input; the saved camera crop is unchanged.
        try:
            _, (x,y,w,h) = ink_mask(frame, include_bbox=True, character=target)
        except ValueError as error:
            tracking['manual_crop_retry_warning'] = str(error)
        else:
            frame = frame[y:y+h,x:x+w]
    try:
        if not np.array_equal(source, frame):
            second = verify_character(live_ocr_crop(frame), model, cancel=cancel)
            tracking['isolated_reading'] = second
            if second and (target is None or same_character(target, second)):
                return second
        if selection and selection.get('ref_id') and not cancel.is_set():
            # The same isolated strokes can read differently at the model's
            # input resolution. Pad before scaling, never stretch the glyph.
            square = cv2.resize(live_ocr_crop(frame), (384,384), interpolation=cv2.INTER_CUBIC)
            prompt = '辨认这一个毛笔字，注意碑帖的写法，按汉语正体字转录。只答一个汉字，看不清就答问号。'
            text = image_query(square, prompt, model, max_tokens=10, cancel=cancel).strip()
            retry = text if HAN.fullmatch(text) else None
            tracking['transcription_reading'] = retry
            if same_character(target, retry):
                return retry
            # A timer can advance mid-word. If all three readings disagree
            # with each other and the target, corroborate the transcription
            # on the original camera image before changing the displayed
            # reading. This cannot turn a mismatch into a target match.
            if (first and second and retry and len({first,second,retry}) == 3
                    and not cancel.is_set()):
                raw = cv2.resize(live_ocr_crop(source), (384,384), interpolation=cv2.INTER_CUBIC)
                prompt = '识别图中的中国书法单字，按现代中文的常用字形，只返回一个汉字。笔画残缺或无法识别只返回问号。'
                text = image_query(raw,prompt,model,max_tokens=10,cancel=cancel).strip()
                tracking['camera_check'] = text if HAN.fullmatch(text) else None
                if tracking['camera_check'] == retry:
                    return retry
    except (OSError, ValueError, cv2.error, requests.RequestException):
        pass
    return first or second


def capture_gap(crop, reference, character):
    """Flag possible lost ink, not stylistic differences or stroke quality."""
    try:
        original = ink_mask(reference, character=character, reference=True)
        written = ink_mask(crop, character=character)
    except ValueError:
        # Leave unusable images to the existing quality checks.
        return None
    h,w = original.shape
    rows,cols = written.shape
    if w/h >= .78 and SettledGlyphDetector.has_separate_sides(original):
        if SettledGlyphDetector.possible_half(written,w/h):
            return "左右部件"
    _,_,parts,centers = cv2.connectedComponentsWithStats(original)
    total = np.count_nonzero(original)
    for _,top,width,_,area in parts[1:]:
        # Look for a dominant detached lower stroke. A mere pair of
        # upper marks can have nearly the aspect ratio of the whole glyph.
        if (top >= .33*h and width >= .85*w and area >= .45*total
                and SettledGlyphDetector.base_span(original) >= .78
                and cv2.boundingRect(written[int(.65*rows):])[2] < .85*cols
                and written[int(.65*rows):].sum() < .42*written.sum()):
            return '下方长笔画'
    for (_,_,width,height,area),(cx,cy) in zip(parts[1:],centers[1:]):
        # Ignore rubbing speckles and connected radicals. Allow the writer
        # to shift a detached mark by scanning a broad neighbourhood.
        if not (.05*total <= area <= .20*total and .08*w <= width <= .32*w
                and .08*h <= height <= .32*h):
            continue
        x,y = cx/w,cy/h
        nearby = written[max(0,round((y-.15)*rows)):round((y+.15)*rows),
                         max(0,round((x-.15)*cols)):round((x+.15)*cols)]
        if not nearby.any():
            side = '左' if x < .35 else '右' if x > .65 else ''
            level = '上' if y < .35 else '下' if y > .65 else ''
            return (side+level or '中')+'部独立点画'
    return None


def recognition_model(selected):
    if os.getenv('CALLIGRAPHY_ENGINE', DEFAULT_ENGINE) == 'ollama':
        return DEFAULT_MODEL
    return selected


def close_ink_shapes(crop, reference, character):
    # At this scale the longest dimension spans 104 pixels. Allow small
    # registration differences but require coverage in both directions.
    practice = normalized(ink_mask(crop, character=character),size=128)
    sample = normalized(ink_mask(reference, character=character, reference=True),size=128)
    for source,other in ((practice,sample),(sample,practice)):
        distances = cv2.distanceTransform((~other).astype(np.uint8),cv2.DIST_L2,5)[source]
        if distances.mean() > 1.8 or np.mean(distances <= 5) < .90:
            return False
    return True


def verify_against_reference(crop, reference, model, *, cancel, character=None, min_overlap=.38,
                             check_proximity=False):
    # Similar geometry alone is insufficient. A low overlap also makes a
    # positive model answer unreliable, especially for partial or mixed crops.
    try:
        metrics, _ = compare(crop,reference,character=character)
        overlap = metrics['归一化轮廓交并比']
        if overlap < min_overlap:
            if not check_proximity or overlap < .33 or not close_ink_shapes(crop,reference,character):
                return False
    except ValueError:
        return False
    practice, sample = [cv2.resize(live_ocr_crop(image),(224,224))
                        for image in (crop,reference)]
    divider = np.full((224,16,3),255,np.uint8)
    pair = np.hstack([practice,divider,sample])
    prompt = ('左边为习作，右边为原帖候选。只据看得见的部件和点画判断两个字是否相同。'
              '左边部件不全或字形不同就只回答否，看不清只回答不确定，相同只回答是。')
    return image_query(pair,prompt,model,max_tokens=12,cancel=cancel).strip() == '是'


def assess_page(frame, work, folder, library, model, cancel, *, recognize=None, verify=None, advance=None, update=None, selection=None, tracking=None, whole_page=False, capture_source=None, review_progress=None):
    if cancel.is_set():
        return
    detector = recognition_model(model)
    if recognize is not None:
        items = recognize(frame)
    elif selection is not None:
        items = recognize_target(frame,selection['character'],detector,cancel=cancel)
    else:
        items = recognize_page(frame,detector,cancel=cancel,whole_page=whole_page)
    if recognize is None and not whole_page:
        items = items[:12]
    if not items or cancel.is_set():
        return
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=tracking is not None)
    save_image(folder/"page.jpg",frame)
    if capture_source is not None:
        save_image(folder/'capture-original.jpg',capture_source)
    if tracking is not None:
        (folder/'tracking.json').write_text(json.dumps(tracking,ensure_ascii=False,indent=2),'utf-8')
    def read_character(crop):
        return verify(crop) if verify else verify_character(crop,detector,cancel=cancel)

    passage_entries = []
    matched = {}
    nearby = {}
    confirmed_readings = []
    context_reviews = {}
    clipped = {}
    detection_count = len(items)
    if whole_page:
        ink = page_ink_mask(frame)
        confirmed_chars = set()
        skipped_positions = set()
        for position, (candidate, (x,y,right,bottom), crop) in enumerate(items, 1):
            if cancel.is_set():
                return
            region = ink[y:bottom,x:right]
            edges = glyph_clipped_edges(ink,(x,y,right,bottom)) if region.size and region.shape == crop.shape[:2] else []
            if edges:
                clipped[position-1] = edges
                confirmed_readings.append(None)
                continue
            if candidate in confirmed_chars:
                skipped_positions.add(position - 1)
                confirmed_readings.append(None)
                continue
            if review_progress is not None:
                review_progress(position, detection_count)
            reading = read_character(live_ocr_crop(crop))
            confirmed_readings.append(reading)
            if same_character(candidate, reading):
                confirmed_chars.add(candidate)
        if cancel.is_set():
            return

        # Keep the order of first sightings. A later confirmed copy can replace
        # the first crop when its reading disagrees, without moving that character.
        first_positions = {}
        readable_positions = {}
        selected_positions = {}
        for position, ((char, _, _), reading) in enumerate(zip(items, confirmed_readings)):
            first_positions.setdefault(char, position)
            if position not in clipped:
                readable_positions.setdefault(char, position)
            if same_character(char, reading):
                selected_positions.setdefault(char, position)
        selected = [selected_positions.get(char, readable_positions.get(char, first))
                    for char, first in first_positions.items()]
        observations = [
            {"candidate": char, "reading": reading, "box": list(box),
             "skipped_duplicate": position in skipped_positions, "clipped_edges": clipped.get(position, [])}
            for position, ((char, box, _), reading) in enumerate(zip(items, confirmed_readings))
        ]
        items = [items[position] for position in selected]
        confirmed_readings = [confirmed_readings[position] for position in selected]
        clipped = {i:clipped[position] for i,position in enumerate(selected) if position in clipped}

        if selection is None:
            passage_entries = load_passage_entries(library.root, work)
        passage_status = "no_index"
        if passage_entries:
            passage_status, matched = align_passage(
                [char if same_character(char, reading) else None
                 for (char, _, _), reading in zip(items, confirmed_readings)],
                passage_entries,
            )
        if passage_status == 'matched':
            for i, entry in expected_passage_entries(confirmed_readings,passage_entries,matched).items():
                if cancel.is_set():
                    return
                candidate,box,crop = items[i]
                if i in clipped or same_character(candidate, confirmed_readings[i]):
                    continue
                try:
                    reference,_ = library.load(entry['ref_id'])
                    verified = verify_against_reference(crop, reference, detector, cancel=cancel,
                                                        character=entry['character'])
                except (OSError, ValueError, cv2.error, requests.RequestException):
                    continue
                if verified:
                    accepted = entry['character']
                    context_reviews[i] = {'candidate': candidate,
                                          'reading': confirmed_readings[i],
                                          'reference_number': entry['number']}
                    items[i] = (accepted,box,crop)
                    confirmed_readings[i] = accepted
                    matched[i] = entry
        nearby = {i: [{"number": e['number'], "page": e['page'], "character": e['character'],
                       "ref_id": e.get('ref_id'), "preview": e.get('preview')}
                      for e in hints]
                  for i, hints in nearby_reference_hints(
                      [(char, reading) for (char, _, _), reading in zip(items, confirmed_readings)],
                      passage_entries, matched).items()}
        passage = {"status": passage_status, "observations": observations, "glyphs": [
            {"candidate": char, "reading": reading, "capture_index": selected[position] + 1,
             "context_review": context_reviews.get(position),
             "number": matched.get(position, {}).get("number"),
             "ref_id": matched.get(position, {}).get("ref_id"),
             "nearby_candidates": nearby.get(position, [])}
            for position, ((char, _, _), reading) in enumerate(zip(items, confirmed_readings))
        ]}
        (folder/"passage.json").write_text(json.dumps(passage, ensure_ascii=False, indent=2), "utf-8")

    for index,(char,box,crop) in enumerate(items,1):
        if cancel.is_set():
            break
        if index-1 in clipped:
            edges = clipped[index-1]
            attempt = folder/'attempts'/f'{index:02d}'
            attempt.mkdir(parents=True, exist_ok=True)
            save_image(attempt/'final.jpg',crop)
            report = {'status':'PAGE_GLYPH_CLIPPED','work':work,'character':char,
                      'clipped_edges':edges,
                      'error':f'习作的{"、".join(edges)}侧笔迹触边，暂不识字评分。请让整张纸和边缘笔画完整入镜后重拍。'}
            (attempt/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
            yield {'char':char,'box':box,'folder':attempt,'confirmed':False,'detected':None,
                   'has_reference':False,'pinned':False,'index':index,'total':len(items),
                   'detection_count':detection_count,'report':report}
            continue
        if whole_page:
            # Padding is safe only after checking the unpadded crop on the page.
            crop = cv2.copyMakeBorder(crop,4,4,4,4,cv2.BORDER_CONSTANT,value=(255,255,255))
        live_cut = ()
        if tracking and tracking.get('finish_event') == 'settled_glyph':
            live_cut = tracking.get('clipped_sides')
            if live_cut is None and capture_source is not None and not tracking.get('shadow_compensated'):
                live_cut = clipped_edges(ink_density(capture_source) > .29)
        confirmed = None
        if whole_page:
            confirmed = confirmed_readings[index - 1]
        elif not live_cut:
            confirmed = read_character(crop)
        if cancel.is_set():
            break
        gap = '、'.join(live_cut)+'侧笔画' if live_cut else None
        selected_reference = None
        if (tracking and tracking.get('finish_event') in ('settled_glyph', 'manual_glyph')
                and not gap and selection and selection.get('ref_id')):
            try:
                selected_reference = library.load(selection['ref_id'])
                candidate, _ = selected_reference
                if tracking['finish_event'] == 'settled_glyph':
                    gap = capture_gap(crop, candidate, char)
                verified = (not gap and not same_character(char, confirmed)
                            and verify_against_reference(crop, candidate, detector, cancel=cancel,
                                                         character=char, min_overlap=.45, check_proximity=True))
            except (OSError, ValueError, cv2.error, requests.RequestException):
                verified = False
            if cancel.is_set():
                break
            if verified:
                context_reviews[index-1] = {'candidate':char, 'reading':confirmed,
                                            'reference_number':selection['number']}
                tracking['reference_review'] = context_reviews[index-1]
                (folder/'tracking.json').write_text(json.dumps(tracking,ensure_ascii=False,indent=2),'utf-8')
                confirmed = char
        rid = None
        reference, source = None, ''
        entry = matched.get(index - 1)
        resolution = None
        confirmed_glyph = not gap and same_character(char, confirmed)
        if confirmed_glyph:
            if selection is not None:
                rid = selection['ref_id']
                reference, source = selected_reference or library.load(rid)
                source = f"#{selection['number']:04d} · {source}"
            elif passage_entries:
                if entry is not None:
                    rid = entry.get('ref_id')
                    resolution = 'passage' if rid else 'passage_missing'
                    if rid:
                        try:
                            reference, source = library.load(rid)
                        except (OSError, ValueError):
                            rid = None
                            resolution = 'passage_missing'
                        else:
                            source = f"#{entry['number']:04d} · {source}"
                else:
                    resolution = 'passage_unresolved'
            else:
                candidates = library.find(work,char)
                if candidates and (not whole_page or len(candidates) == 1):
                    rid = candidates[0][0]
                    reference, source = library.load(rid)
                elif candidates:
                    resolution = 'passage_unresolved'
        attempt = folder/"attempts"/f"{index:02d}"
        item = {"char":char,"box":box,"has_reference":reference is not None,
                "folder":attempt,"confirmed":confirmed_glyph,"detected":confirmed,
                "index":index,"total":len(items),"pinned":selection is not None,
                "reference_resolution":resolution, "detection_count":detection_count,
                "context_review":context_reviews.get(index - 1),
                "nearby_candidates": nearby.get(index - 1, []),
                "reference_number":entry["number"] if entry is not None else None}
        # Save a unique hint separately; it must never become scoring evidence.
        if len(item['nearby_candidates']) == 1:
            hint = item['nearby_candidates'][0]
            preview = None
            try:
                if hint['preview']:
                    root = library.root.resolve()
                    preview_path = (root / hint['preview']).resolve()
                    if not preview_path.is_relative_to(root):
                        raise ValueError('候选拓片路径不在字库内')
                    preview = read_image(preview_path)
                elif hint['ref_id']:
                    preview, _ = library.load(hint['ref_id'])
                else:
                    preview = None
                if preview is not None:
                    attempt.mkdir(parents=True, exist_ok=True)
                    save_image(attempt/'nearby-reference.jpg', preview)
            except (OSError, ValueError, cv2.error):
                pass
            if hint['ref_id']:
                try:
                    clean_reference, _ = library.load(hint['ref_id'])
                    overlay = study_overlay(crop, clean_reference, original_reference=preview,
                                            character=hint.get('character'))
                    attempt.mkdir(parents=True, exist_ok=True)
                    save_image(attempt/'nearby-overlay.jpg', overlay)
                except (OSError, ValueError, cv2.error):
                    pass
        if tracking is not None and (selection is not None or live_cut) and not confirmed_glyph:
            attempt.mkdir(parents=True,exist_ok=True)
            save_image(attempt/'final.jpg',crop)
            report = {'status':'LIVE_GLYPH_UNCONFIRMED','work':work,'character':char,
                      'detected':confirmed,'reference_source':'',
                      'reference_number':(selection or {}).get('number'), 'reference_id':(selection or {}).get('ref_id'),
                      'error':'没有从当前笔迹确认目标字。保留习作，继续跟踪新笔迹。'}
            if tracking.get('finish_event') == 'manual_glyph':
                report['error'] = '已保留手动框取的习作，但复核仍未确认目标字。请核对原帖字位和习作，不计同字分。'
            if live_cut:
                report['capture_gap'] = gap
                report['error'] = (f'原始习作的{gap}被截断，暂不评分。'
                                   '移开手和笔后可点「框取本字」，保留完整笔画及四周留白。')
            elif gap:
                report['capture_gap'] = gap
                report['error'] = (f'截取的字与原帖在{gap}处不符，暂不评分。请先核对当前字位。'
                                   '若纸上已写完整，可移开手和笔，点「框取本字」重新取图。')
            if not live_cut and glare_in_ink(capture_source, cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) < 205):
                report['possible_glare'] = True
                report['error'] += ' 笔画中有亮斑，可能是飞白或反光。若有反光，请改用侧面柔光，待墨面反光减弱后点「框取本字」。'
            (attempt/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
            yield {**item,'report':report}
            continue
        original_reference = None
        if rid is not None:
            original_file = library.root / (rid + "-original.png")
            if original_file.is_file():
                attempt.mkdir(parents=True, exist_ok=True)
                original_reference = read_image(original_file)
                save_image(attempt/"reference-original.jpg",original_reference)
        def publish_evidence(report):
            if update is not None and not cancel.is_set():
                update({**item, "report":report})
        report = evaluate(crop,reference,[],work,char,source,attempt,model,cancel=cancel,
                          original_practice=capture_source if tracking is not None else None,
                          original_reference=original_reference, practice_root=folder.parent,
                          live_review=tracking is not None and confirmed_glyph,
                          evidence_ready=publish_evidence if update is not None else None)
        yield {**item, "report":report}

        if advance is not None and index < len(items):
            while not cancel.is_set() and not advance.wait(.2):
                pass
            advance.clear()
