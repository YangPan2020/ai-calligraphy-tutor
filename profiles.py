"""Versioned teaching profiles; planned profiles cannot be used for evaluation."""
import json
from pathlib import Path

def load_profiles(path=None):
    data=json.loads(Path(path or Path(__file__).with_name('profiles.json')).read_text(encoding='utf-8'))
    if data['schema_version'] != 1: raise ValueError('不支持的评价配置版本')
    result={}; ids=set()
    for p in data['profiles']:
        for key in ('id','work','author','script','medium','status','focus'):
            if not isinstance(p[key],str): raise ValueError('评价配置字段必须为字符串')
        if p['id'] in ids or p['work'] in result: raise ValueError('重复评价配置')
        if p['status'] not in ('prototype','planned'): raise ValueError('未知评价配置状态')
        if p['status']=='prototype' and not p['focus'].strip(): raise ValueError('缺少评价规则')
        ids.add(p['id']);result[p['work']]=p
    return result

PROFILES=load_profiles()
WORKS=[name for name,p in PROFILES.items() if p['status']=='prototype']

def get_profile(work):
    p=PROFILES.get(work)
    if not p or p['status']!='prototype': raise ValueError('该帖本尚未开放评价，请先建设并验证评价配置')
    return dict(p)
