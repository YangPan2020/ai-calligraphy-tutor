"""Local review of measured practice records and the images behind them."""
from collections import defaultdict
from datetime import datetime
from html import escape
from math import isfinite
from statistics import median
import re
import uuid

from .profiles import PROFILES
from .history import reference_digest

STYLE = {
    '楷书': '先定主笔起止与中轴，再看横竖交接、折肩方圆和点画间的空隙。临一遍，遮帖写一遍，最后与原字逐处对照。',
    '行楷': '先稳住部件位置，再比相邻笔画的出锋方向和下一笔的落点。各写一遍分笔与连贯写法，检查呼应能否保留。',
    '行书': '顺着原帖找主势和转折处，再看断笔之间的顾盼。先分组临写，再连写一行，核对欹侧后的平衡及字间收放。',
    '隶书': '核对横向开张与主横波磔的位置，比较左右伸展和横画间距，逐字区别主次。',
    '篆书': '对照中轴、回转弧度与线间负形，分段练习长弧，检查两侧空间是否协调。',
    '草书': '先据原帖核对字法与省并，再找使转节点和断连关系，连写相邻数字检查行气。',
}


def teaching_focus(profile):
    return STYLE.get(profile.get('script'), '对照本帖主笔的起止位置、疏密与留白。')


def score(report):
    match = report.get('match_score') or {}
    value = match.get('value')
    if (report.get('mode') == 'exact_reference' and match.get('version') == 'shape-v1'
            and report.get('status') not in ('LIVE_GLYPH_UNCONFIRMED','QUALITY_REJECTED','CAPTURED')
            and type(value) in (int,float) and 0 <= value <= 100):
        return value


def timestamp(row):
    created, folder, _ = row
    if re.match(r'^\d{8}-\d{6}',created):
        try:
            return datetime.strptime(created[:15],'%Y%m%d-%H%M%S').isoformat(' ')
        except ValueError:
            return created
    return created


def differences(report):
    metrics = report.get('metrics') or {}
    a,b = (metrics.get(name) or {} for name in ('习作','参考'))
    if a.get('警告') or b.get('警告'):
        return
    def number(x):
        return type(x) in (float,int) and isfinite(x)
    key = '宽高比'
    if number(a.get(key)) and number(b.get(key)) and b[key] > 0:
        yield '宽高比', a[key]/b[key]-1
    key = '外框内墨迹密度'
    if number(a.get(key)) and number(b.get(key)):
        yield '墨迹密度', a[key]-b[key]
    key = '墨迹外框内重心_xy'
    if all(isinstance(m.get(key),list) and len(m[key])==2 for m in (a,b)):
        for name,x,y in zip(('横向重心','纵向重心'),a[key],b[key]):
            if number(x) and number(y):
                yield name,x-y


GUIDES = {
    '宽高比': (.12,'偏宽','偏窄','先看最左、最右的笔端，再对齐顶底。用方格标出四个极点，核对主笔伸展和部件间距，避免把整字机械压扁或拉长。'),
    '墨迹密度': (.065,'偏高','偏低','找出最窄的两处笔间留白，逐一比较横竖粗细与转折处的墨团。先核对纸张洇墨、拓片残损和相机曝光，再决定是否调整铺毫幅度。'),
    '横向重心': (.045,'偏右','偏左','画出字框中线，核对两侧部件占宽和长撇、长捺的收笔位置。先只调整一处伸展，再比较两侧余白。'),
    '纵向重心': (.045,'偏下','偏上','以字框横中线为界，标出主横和上下部件交界，核对上部留白与下部承托。保持字高重写，检查交界是否靠近原帖。'),
}


def summary(work, records):
    profile = PROFILES.get(work,{})
    valid = [(i,r) for i,r in records if score(r) is not None]
    chars = {r['character'] for _,r in records if len(r['character']) == 1}
    out = [f'<section><h2>《{escape(work)}》 · {escape(profile.get("script",""))}</h2>',
           f'{len(records)} 条记录 · {len(chars)} 种单字 · {len(valid)} 次有效形态评分']
    if valid:
        out.append(f' · 匹配中位数 <b>{median(score(r) for _,r in valid):g}</b> / 100')
    out.append(f'<p>{escape(profile.get("focus",""))} {teaching_focus(profile)}</p>')
    # One vote per reference, so a repeatedly drilled glyph cannot dominate.
    groups = defaultdict(list)
    for i,r in valid:
        ident = reference_digest(r) or r.get('reference_id') or r.get('reference_source') or i
        groups[r['character'],ident,r.get('geometry_version')].append((i,r))
    issues = []
    for key,(limit,pos,neg,exercise) in GUIDES.items():
        measured = []
        for attempts in groups.values():
            values = [(dict(differences(r)).get(key),i,r['character']) for i,r in attempts]
            values = [v for v in values if v[0] is not None]
            if values:
                typical = median(v[0] for v in values)
                _,i,c = min(values,key=lambda v:abs(v[0]-typical))
                measured.append((typical,i,c))
        for direction,label in ((1,pos),(-1,neg)):
            affected = sorted((m for m in measured if direction*m[0]>=limit),key=lambda m:-abs(m[0]))
            if not affected:
                continue
            unit = ' 个百分点' if key == '墨迹密度' else '%'
            examples = affected[max(0,len(affected)//2-2):][:4]
            links = '　'.join(f'<a href="#r{i}">{escape(c)} {delta*100:+.0f}{unit}</a>' for delta,i,c in examples)
            title = '反复出现' if len(affected)>=3 and len(affected)>=len(measured)*.25 else '个别字例'
            issues.append((len(affected)/len(measured),f'<p><b>{title} · {key}{label}</b>　{len(affected)} / {len(measured)} 组　{links}<br>{exercise}</p>'))
    out.extend(line for _,line in sorted(issues,reverse=True)[:3])
    trends = []
    for attempts in groups.values():
        i,new = attempts[0]
        j,old = attempts[-1]
        if len(attempts)>=2 and reference_digest(new) and new.get('geometry_version'):
            trends.append(f'<a href="#r{j}">{escape(new["character"])} {score(old):g}</a> → <a href="#r{i}">{score(new):g}</a>')
    if trends:
        out.append('<p>同一原图、同一测量版本，首次 → 最近一次　'+'　'.join(trends)+'</p>')
    return ''.join(out)+'</section>'


def regional_drill(report):
    pair = (report.get('metrics') or {}).get('同字对比') or {}
    regions = {'上左':'左上','上右':'右上','下左':'左下','下右':'右下'}
    values = [(pair.get(k+'象限墨密度差'),label) for k,label in regions.items()]
    values = [(v,label) for v,label in values if type(v) in (float,int) and isfinite(v)]
    if not values:
        return ''
    delta,label = max(values,key=lambda row:abs(row[0]))
    if abs(delta) < .06:
        return '四区墨量差均小于 6 个百分点。沿叠图检查主笔起止和转折位置。'
    cue = '看蓝色伸出的部位，分辨笔端外伸、线条变宽或部件移位' if delta > 0 else '看黑色露出的部位，先查漏笔和残泐，再核对相应笔端是否内收'
    return (f'{label}区墨量差 {delta*100:+.1f} 个百分点。{cue}。'
            '选一处笔端与相邻空隙作标记，复写后对照两处是否更接近原帖。')


def record_card(i,row,value):
    _,folder,r = row
    work,char = escape(r['work']),escape(r['character'])
    status = r.get('status')
    label = {'LIVE_GLYPH_UNCONFIRMED':'识字待确认','CANCELLED':'点评已取消',
             'CAPTURED':'仅存习作','QUALITY_REJECTED':'需重拍','MODEL_FAILED':'点评未完成',
             'MODEL_OUTPUT_UNREVIEWED':'点评待复核','MODEL_REPORT_VALIDATED':'已有点评'}.get(status,'已归档')
    grade = '未计分' if value is None else f'{value:g} 分'
    html = [f'<article id="r{i}" data-work="{escape(work,quote=True)}" data-char="{char}" data-score="{value}">',
            f'<small>{escape(timestamp(row))} · {work}</small><h3>{char}　{grade} <small>{label}</small></h3>',
            f'<small>{escape(r.get("reference_source") or "")}</small><div class="images">']
    for options in [(('practice.png','习作'),('final.jpg','习作')),(('reference-original.jpg','原帖'),('reference.jpg','原帖')),
                    (('comparison.jpg','同字叠图'),('overlay.jpg','轮廓对比'),('target-preview.jpg','目标预览 · 待核'),('nearby-overlay.jpg','候选预览'))]:
        for filename,caption in options:
            path = folder/filename
            if path.is_file() and not path.is_symlink():
                url = escape(path.absolute().as_uri())
                html.append(f'<a href="{url}" target="_blank"><img loading="lazy" src="{url}">{caption}</a>')
                break
    html.append('</div>')
    if value is not None:
        components = r['match_score'].get('components',{})
        html.append('　'.join(f'{escape(k)} {escape(str(v))}' for k,v in components.items()))
        html.append('<p>'+regional_drill(r)+'</p>')
        html.append('<p>'+'　'.join(f'{k} {v*100:+.1f}%' for k,v in differences(r))+'</p>')
    result = r.get('structured') or {}
    notes = [result.get('target_check'),*(result.get('strengths') or [])]
    for issue in result.get('issues',[]):
        notes.extend(issue.get(k) for k in ('location','observation','comparison','suggestion','uncertainty'))
    ex = result.get('next_exercise') or {}
    notes.extend([ex.get('focus'),*ex.get('steps',[]),ex.get('success_check'),*result.get('limitations',[])])
    if not any(notes):
        notes = [r.get('quick_feedback'),r.get('error') or r.get('comment')]
    if any(notes):
        html.append('<details><summary>查看当次点评与复练记录</summary>' + ''.join(f'<p>{escape(str(n))}</p>' for n in notes if n)+'</details>')
    return ''.join(html)+'</article>'


def write_review(rows, directory):
    ordered = sorted(rows,key=timestamp,reverse=True)
    books = defaultdict(list)
    cards = []
    count = 0
    for i,row in enumerate(ordered):
        r = row[2]
        value = score(r)
        session = row[1].parents[1].name if row[1].parent.name == 'attempts' else row[1].name
        if not re.search(r'-(?:regression|replay|screenshot|verify|test)(?:-|$)',session):
            books[r['work']].append((i,r))
            count += value is not None
        cards.append(record_card(i,row,value))
    options = ''.join(f'<option>{escape(book)}</option>' for book in books)
    html = HEAD + f'''<main><h1>临写复盘</h1><p>{len(rows)} 条归档　{len(books)} 部帖本　{count} 次有效评分</p>
    <p>下方保留全部记录。汇总排除目录标记为测试、截图验证或回放的记录。匹配分衡量等比居中后的字形接近程度。请先排除漏笔、邻字和拓片残损。宽高比取相对变化，密度取百分点差，重心取字框宽高的百分比，正值向右、向下。</p>
    <p>每组原字取历次中位数。筛查线为宽高比 12%、密度 6.5 个百分点、重心 4.5%。这些数值用于挑选复练字例。点击字例查看当次叠图。</p>
    {''.join(summary(w,items) for w,items in books.items())}
    <section><h2>从单字到章法</h2>先选上面一组字，逐字对照极点与字内留白。第二遍按原帖相邻三至五字连写，第三遍写一整行，保持相同比例拍下整页。用直线标出行轴，核对字距的疏密变化、字径大小与上下承接，再退远看行间白道是否通畅。单字裁图只支持判断字内关系，行气和章法请用整页对照。</section>
    <nav><select id="book"><option value="">全部帖本</option>{options}</select>
    <input id="query" placeholder="输入练过的字" size="14"><select id="grade"><option value="">全部记录</option><option value="low">低于 70 分</option><option value="scored">有评分</option><option value="none">未计分</option></select>
    <span id="total"></span>　<a href="#">回到总结</a></nav><div class="cards">{''.join(cards)}</div></main>''' + SCRIPT
    directory.mkdir(parents=True,exist_ok=True)
    path = directory / ('临写复盘-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:5]+'.html')
    path.write_text(html,encoding='utf8')
    return path


HEAD = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>临写复盘</title>
<style>body{background:#f4f0e6;color:#243930;font:16px/1.75 "Microsoft YaHei",sans-serif;margin:0}
main{max-width:1280px;margin:auto;padding:2vw}h1,h2,h3{font-family:SimSun,serif;margin:.3em 0}h1{font-size:40px}
section,article,nav{background:#fffdf8;border:1px solid #dedacc;padding:18px;margin:12px 0}
a,b,summary{color:#91432b}small{color:#50645c}nav{position:sticky;top:0;z-index:1}select,input{padding:7px;font:inherit}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(480px,100%),1fr));gap:14px}
article{margin:0;scroll-margin-top:110px;overflow-wrap:anywhere}article:target{border:3px solid #91432b}
.images{display:flex;text-align:center;gap:4px;margin:12px 0}.images a{flex:1}img{width:100%;height:160px;object-fit:contain;display:block}summary{cursor:pointer}</style>"""
SCRIPT = """<script>
const book=document.querySelector('#book'),query=document.querySelector('#query'),grade=document.querySelector('#grade');
function filter(){
 let n=0;
 for(const card of document.querySelectorAll('article')){
  const d=card.dataset, scored=d.score!=='None';
  const match=(!book.value||d.work===book.value)&&(!query.value||query.value.includes(d.char))&&
   (!grade.value||(grade.value==='none'?!scored:scored&&(grade.value==='scored'||Number(d.score)<70)));
  card.hidden=!match;
  if(match)n++;
 }
 document.querySelector('#total').textContent=n+' 条';
}
document.querySelector('nav').oninput=filter;
for(const link of document.querySelectorAll('section a'))link.onclick=()=>{book.value=query.value=grade.value='';filter()};
filter();
</script></html>"""
