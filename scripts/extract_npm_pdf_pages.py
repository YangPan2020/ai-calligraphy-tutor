"""Restore the pinned museum JPEG streams without rasterizing the PDF."""

import argparse
import hashlib
import json
from pathlib import Path
import re


def extract(manifest_path, pdf_path, output):
    manifest = json.loads(manifest_path.read_text('utf-8'))
    pdf = pdf_path.read_bytes()
    if hashlib.sha256(pdf).hexdigest() != manifest['pdf_sha256']:
        raise ValueError('PDF 校验失败，请使用清单所列的馆藏影像版本')

    images = []
    for row in manifest['pages']:
        object_number = int(row['pdf_object'])
        object_start = rb'^%d 0 obj\r?\n' % object_number
        stream_header = re.search(object_start + rb'([^<>]*<<[^<>]+>>)[ \t]*\r?\nstream\r?\n',
                                  pdf, re.MULTILINE)
        if stream_header is None or b'/DCTDecode' not in stream_header[1]:
            raise ValueError(f"图版 {row['page']} 缺少清单指定的 JPEG 数据")
        offset = stream_header.end()
        jpeg = pdf[offset:offset + row['bytes']]
        if hashlib.sha256(jpeg).hexdigest() != row['sha256']:
            raise ValueError(f"图版 {row['page']} 的 JPEG 校验失败")
        name = row['file']
        if not name or Path(name).name != name or Path(name).suffix.lower() != '.jpg':
            raise ValueError(f"图版 {row['page']} 的 JPEG 文件名无效")
        path = output / name
        if path.exists() and path.read_bytes() != jpeg:
            raise ValueError(f'已有其他版本的图档 {path.name}')
        images.append((path, jpeg))

    output.mkdir(parents=True, exist_ok=True)
    for path, jpeg in images:
        if not path.exists():
            pending = path.with_suffix('.tmp')
            pending.write_bytes(jpeg)
            pending.replace(path)
    return len(images)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(f'校验并提取 {extract(args.manifest, args.pdf, args.output)} 张 JPEG 图版')
