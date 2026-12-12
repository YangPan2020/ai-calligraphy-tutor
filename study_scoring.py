"""Deterministic shape score and a study overlay. Neither rates artistic quality."""
import cv2
import numpy as np

from comparison import ink_mask, normalized


def study_overlay(practice, reference):
    a = normalized(ink_mask(practice))
    b = normalized(ink_mask(reference))
    result = np.full((*a.shape, 3), 248, dtype=np.uint8)
    result[b] = (64, 62, 60)
    blue = np.array([224, 119, 37])
    result[a] = np.rint(result[a] * .36 + blue * .64).astype(np.uint8)
    return result


def match_score(metrics, source):
    if any(word in source for word in ('断裂', '缺损', '残损')):
        return {"value": None, "reason": "原拓标有缺损，保留对照，暂不计分"}
    pair = metrics.get('同字对比', {})
    if '归一化轮廓交并比' not in pair:
        return None
    iou = pair['归一化轮廓交并比']
    first, second = (metrics[name]['宽高比'] for name in ('习作', '参考'))
    components = {
        "墨迹重合": 2*iou/(1+iou),
        "宽高比例": min(first,second)/max(first,second),
        "横纵布白": 1-(pair['横向投影总变差']+pair['纵向投影总变差'])/2,
    }
    return {"version": "shape-v1", "value": round(100*sum(
        components[name]*weight for name,weight in zip(components,(.60,.20,.20))
    )), "components": {name: round(value*100) for name,value in components.items()}}
