"""Align Shuge's inscription with numbered DPM crops. Suggestions are not approvals."""
from pathlib import Path
from html.parser import HTMLParser
import csv
import ctypes
import hashlib
import json
import re
import sys

import cv2
import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor.engine import read_image

URL = 'https://old.shuge.org/ebook/yan-qinli-bei/'
HAN = re.compile(r'[\u3400-\u9fff\U00020000-\U000323af]')
ROOT_DATA = ROOT / 'data' / 'references'
DPM = ROOT_DATA / 'source-yan-qinli-dpm'
TRANSCRIPTION = DPM / 'shuge-inscription.txt'
EDITION = '故宫博物院 新00045406'


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, text):
        self.parts.append(text)


def fetch_inscription():
    if TRANSCRIPTION.exists():
        return TRANSCRIPTION.read_text('utf-8').strip()
    response = requests.get(URL, timeout=(8, 20))
    response.raise_for_status()
    text = response.content.decode('utf-8')
    _, start, tail = text.partition('碑文全文</span>')
    body, end, _ = tail.partition('铭曰（铭阙）')
    if not start or not end or len(body) > 20000:
        raise ValueError('书格的碑文边界有变，须重新核对网页')
    parser = PlainText()
    parser.feed(body)
    text = ''.join(parser.parts).strip() + '\n铭曰'
    if not text.startswith('唐故秘书省') or len(HAN.findall(text)) < 1450:
        raise ValueError('未取得完整释文')
    TRANSCRIPTION.write_text(text + '\n', 'utf-8')
    return text


def simplified(text):
    convert = ctypes.windll.kernel32.LCMapStringEx
    target = ctypes.create_unicode_buffer(len(text)*2+1)
    if not convert('zh-CN',0x02000000,text,-1,target,len(target),None,None,0):
        raise ctypes.WinError()
    return target.value.translate(str.maketrans('叅朙秊竝臮祕顔遊', '参明年并暨秘颜游'))


def signature(image, reference=False):
    gray = cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    if reference:
        ink = (gray < 140).astype('uint8')
    else:
        ink = (gray >= 175).astype('uint8')
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    possible = np.flatnonzero(stats[:,cv2.CC_STAT_AREA]>=12)
    possible = possible[possible != 0]
    clean = np.zeros_like(ink)
    for idx in possible:
        x,y,w,h,area = stats[idx]
        if (x==0 or y==0 or x+w==gray.shape[1] or y+h==gray.shape[0]) and area < gray.size*.04:
            continue
        clean[labels==idx] = 1
    points = cv2.findNonZero(clean)
    if points is None or clean.mean() > .50:
        return np.zeros(24*24,np.float32)
    x,y,w,h = cv2.boundingRect(points)
    if min(w,h) < 18:
        return np.zeros(24*24,np.float32)
    scale = 22/max(w,h)
    cols,rows = max(1,round(w*scale)),max(1,round(h*scale))
    resized = cv2.resize(clean[y:y+h,x:x+w].astype('float32'),(cols,rows),interpolation=cv2.INTER_AREA)
    canvas = np.zeros((24,24),np.float32)
    offset_x,offset_y = (24-cols)//2,(24-rows)//2
    canvas[offset_y:offset_y+rows,offset_x:offset_x+cols] = resized
    canvas = cv2.GaussianBlur(canvas,(3,3),0)
    return canvas.ravel() / max(1.0,np.linalg.norm(canvas))


def align(entries, transcript):
    canonical = list(simplified(transcript))
    if len(canonical) != len(transcript):
        raise ValueError('释文规范化改变了字数')
    symbols = sorted(set(canonical))
    symbol_id = {char:i for i,char in enumerate(symbols)}
    text_columns = [symbol_id[char] for char in canonical]
    visual = np.stack([signature(read_image(ROOT_DATA/e['preview'])) for e in entries])
    samples, sample_chars = [], []
    for entry in entries:
        if entry['ref_id']:
            samples.append(signature(read_image(ROOT_DATA/(entry['ref_id']+'.jpg')),reference=True))
            sample_chars.append(simplified(entry['character']))
    similarities = cv2.gemm(visual,np.stack(samples).T,1,None,0)
    scores = np.zeros((len(entries),len(symbols)),np.float32)
    scores.fill(.49)
    for col,char in enumerate(symbols):
        template_indices = [i for i,value in enumerate(sample_chars) if value==char]
        if template_indices:
            scores[:,col] = similarities[:,template_indices].max(axis=1)
    n,m=len(entries),len(transcript)
    moves=np.zeros((n+1,m+1),np.uint8)
    previous=-1.35*np.arange(m+1,dtype=np.float32)
    for i,entry in enumerate(entries,1):
        current=np.empty(m+1,np.float32)
        blank=entry.get('review')=='damaged_or_blank'
        skip_image=.23 if blank else .95
        current[0]=previous[0]-skip_image
        known=simplified(entry['character']) if entry['character'] else None
        observed = scores[i-1]
        for j,col in enumerate(text_columns,1):
            visual_score=(float(observed[col])-.48)*3
            match = (4.4 if known==canonical[j-1] else -2.1) if known else visual_score
            if blank:
                match-=.7
            a=float(previous[j-1])+match
            b=float(previous[j])-skip_image
            c=float(current[j-1])-1.35
            if a>=b and a>=c:
                current[j]=a
                moves[i,j]=1
            elif b>=c:
                current[j]=b
                moves[i,j]=2
            else:
                current[j]=c
                moves[i,j]=3
        previous=current
    assignment={}
    i,j=n,m
    while i and j:
        move=moves[i,j]
        if move==1:
            assignment[i-1]=(j-1,float(scores[i-1,text_columns[j-1]]))
            i-=1
            j-=1
        elif move==2:
            i-=1
        else:
            j-=1
    return assignment


def main():
    cv2.setNumThreads(1)
    transcript=''.join(HAN.findall(fetch_inscription()))
    path=ROOT_DATA/'numbered-glyphs.json'
    entries=json.loads(path.read_text('utf-8'))
    inscription_entries=[entry for entry in entries if entry['page']<=57 and entry['number']<=1654]
    mapping=align(inscription_entries,transcript)
    review=[]
    for i,entry in enumerate(inscription_entries):
        observed=entry.get('character')
        aligned=mapping.get(i)
        position=aligned[0] if aligned else None
        proposed=transcript[position] if position is not None else ''
        if entry['ref_id'] or observed:
            status=('matches' if proposed and simplified(proposed)==simplified(observed)
                    else 'variant_or_alignment_gap')
        else:
            status='candidate' if proposed else 'unmatched'
        review.append({'number':entry['number'],'page':entry['page'],'position':entry['position'],
                       'observed':observed or '', 'shuge':proposed,
                       'shuge_position':position+1 if position is not None else None,
                       'image_hint':round(aligned[1],3) if aligned else None,
                       'status':status,'selectable_before':bool(entry['ref_id'])})
    with (DPM/'shuge-audit.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=tuple(review[0]))
        writer.writeheader()
        writer.writerows(review)
    summary={'source':URL,'transcription_sha256':hashlib.sha256(TRANSCRIPTION.read_bytes()).hexdigest(),
             'source_characters':len(transcript),'image_positions':len(review),
             'counts':{s:sum(r['status']==s for r in review) for s in sorted({r['status'] for r in review})}}
    (DPM/'shuge-audit-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n','utf-8')
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':
    main()
