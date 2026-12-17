"""Measure the installed Yan reference corpus without changing its records."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calligraphy_tutor.comparison import ink_mask
from calligraphy_tutor.engine import read_image
from calligraphy_tutor.numbered_reference import numbered_index
from calligraphy_tutor.profiles import get_profile


WORKS = ('颜勤礼碑', '自书告身帖', '竹山堂连句')


def quantiles(values):
    return np.quantile(values, (.25, .5, .75)).round(3).tolist() if values else None


def measure(root, filename, digest):
    path = (root / filename).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None, '图像文件缺失'
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        return None, '图像哈希与库中记录不一致'
    try:
        mask = ink_mask(read_image(path))
    except (ValueError, cv2.error) as error:
        return None, str(error)
    height, width = mask.shape
    moments = cv2.moments(mask, binaryImage=True)
    return {
        '宽高比': round(width / height, 4),
        '墨迹密度': round(moments['m00'] / mask.size, 4),
        '重心横坐标': round(moments['m10'] / moments['m00'] / width, 4),
        '重心纵坐标': round(moments['m01'] / moments['m00'] / height, 4),
    }, None


def audit(root):
    with closing(sqlite3.connect((root / 'references.sqlite').as_uri() + '?mode=ro',
                                 uri=True)) as connection:
        references = {row[0]: row[1:] for row in connection.execute(
            'SELECT id,profile,char,file,sha256 FROM refs')}
    summary, numbered, additional = {}, {}, []
    indexed_ids = set()
    measurements = {}
    profile_ids = {get_profile(work)['id'] for work in WORKS}
    for ref_id, (profile, char, filename, digest) in references.items():
        if profile in profile_ids:
            measurements[ref_id] = measure(root, filename, digest)

    for work in WORKS:
        profile = get_profile(work)['id']
        entries = json.loads(numbered_index(root, work).read_text(encoding='utf-8-sig'))
        counters = Counter()
        measured = []
        by_char = defaultdict(list)
        details = []
        for entry in entries:
            number, char, ref_id = (entry.get(key) for key in ('number','character','ref_id'))
            row = {'编号': number, '字': char, '册页': entry['page'], '位置': entry['position']}
            details.append(row)
            if not ref_id:
                row['状态'] = '尚无正式样字'
                continue
            indexed_ids.add(ref_id)
            db_entry = references.get(ref_id)
            if db_entry is None or db_entry[:2] != (profile, char) or entry.get('work') != work:
                row['状态'] = '编号与数据库映射不一致'
                continue
            values, error = measurements[ref_id]
            if error:
                row['状态'] = error
                continue
            row['状态'] = '已测量'
            row.update(values)
            measured.append(values)
            by_char[char].append(values['宽高比'])
        counters.update(row['状态'] for row in details)
        repeated = [max(group) - min(group) for group in by_char.values() if len(group) > 1]
        summary[work] = {
            '编号位置': len(entries),
            '重复编号数': len(entries) - len({row['编号'] for row in details}),
            '编号状态': dict(counters),
            '可测不同字数': len(by_char),
            '测得至少两次的字数': len(repeated),
            '同字宽高比跨度四分位': quantiles(repeated),
            '字形测量四分位': {key: quantiles([item[key] for item in measured])
                            for key in measured[0]} if measured else {},
        }
        numbered[work] = details

    for ref_id, (values, error) in measurements.items():
        if ref_id in indexed_ids:
            continue
        profile, char, _, _ = references[ref_id]
        additional.append({'样字ID': ref_id, '帖本ID': profile, '字': char,
                           '状态': error or '已测量', **(values or {})})
    return {'分帖概览': summary, '编号明细': numbered, '其他入库样字': additional}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path,
                        default=Path(__file__).resolve().parents[1] / 'data' / 'references')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.library.resolve())
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n',
                           encoding='utf-8')
    overview = report['分帖概览']
    print(json.dumps(overview, ensure_ascii=False, indent=2))
    print(f"其他入库样字 {len(report['其他入库样字'])} 张")
    print(f"逐字明细 {args.output}")


if __name__ == '__main__':
    main()

