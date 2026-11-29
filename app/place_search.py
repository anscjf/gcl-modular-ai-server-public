"""Opt-in public place lookup with persistent caching and an app-wide rate gate.

Photon's public demo permits fair project use, without availability guarantees.
The public Nominatim API is deliberately NOT used as a generated default.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time

import httpx
from fastapi import HTTPException

ROOT=Path(__file__).resolve().parents[1]
CACHE_PATH=ROOT/'data'/'gis'/'place-search.sqlite'
POLICY='https://github.com/komoot/photon#demo-server'
ATTRIBUTION='Photon / © OpenStreetMap contributors · ODbL'
DEMO_PLACES=[{
    'id':'way/198561926', 'name':'서울특별시청',
    'label':'서울특별시청 · 서울특별시 중구 세종대로 110',
    'latitude':37.5667893, 'longitude':126.9784204,
    'source_url':'https://www.openstreetmap.org/way/198561926',
    'aliases':['서울','시청','서울시청','서울특별시청','세종대로 110'],
}]


def _normalise_response(data):
    features=data.get('features') if isinstance(data,dict) else None
    if not isinstance(features,list):raise ValueError('Invalid geocoder response')
    places=[]
    for f in features[:20]:
        if not isinstance(f,dict):continue
        g=f.get('geometry') or {};p=f.get('properties') or {}
        if not isinstance(g,dict) or not isinstance(p,dict) or g.get('type')!='Point':continue
        c=g.get('coordinates')
        if not isinstance(c,list) or len(c)!=2:continue
        if any(isinstance(x,bool) or not isinstance(x,(float,int)) or not math.isfinite(x) for x in c):continue
        lon,lat=c
        if not (124<=lon<=132 and 33<=lat<=39):continue
        if str(p.get('countrycode','KR')).upper()!='KR':continue
        name=str(p.get('name') or p.get('street') or '검색 위치')[:200]
        address=' '.join(str(p[k]) for k in ['city','district','street','housenumber'] if p.get(k))
        osmtype={'W':'way','N':'node','R':'relation'}.get(p.get('osm_type'))
        osmid=str(p.get('osm_id',''))
        ident=f'{osmtype}/{osmid}' if osmtype and osmid.isdigit() else ''
        places.append({'id':ident,'name':name,'label':f'{name} · {address}' if address else name,
                       'latitude':lat,'longitude':lon,'source_url':f'https://www.openstreetmap.org/{ident}' if ident else 'https://www.openstreetmap.org/copyright'})
    return places[:5]


def _connection():
    CACHE_PATH.parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(CACHE_PATH,timeout=3)
    conn.execute('CREATE TABLE IF NOT EXISTS search_cache (key TEXT PRIMARY KEY, created REAL NOT NULL, data TEXT NOT NULL)')
    conn.execute('CREATE TABLE IF NOT EXISTS rate_gate (id INTEGER PRIMARY KEY CHECK(id=1), next_at REAL NOT NULL)')
    conn.commit()
    return conn


def search_places(query, source='demo', mode='demo'):
    query=' '.join(query.split())
    if len(query)<2:raise HTTPException(422,'검색어는 2자 이상 입력하세요.')
    if source=='demo':
        token=query.replace(' ','').casefold()
        places=[{k:v for k,v in p.items() if k!='aliases'} for p in DEMO_PLACES if token in p['label'].replace(' ','').casefold() or any(token in a.replace(' ','').casefold() for a in p['aliases'])]
        return {'results':places,'source':'검증된 예시 위치 · 로컬 자료','mode':'demo','cached':True,'external_api_calls':0,'attribution':ATTRIBUTION,'policy_url':POLICY,'message':'' if places else '예시 위치 검색 결과 없음. 서울시청 검색 또는 실제 모드의 공개 장소 검색 사용.'}
    if mode!='live':
        raise HTTPException(409,'데모 모드에서는 외부 장소 검색을 사용하지 않습니다. 실제 모드 전환 후 검색하세요.')
    url=os.getenv('PHOTON_BASE_URL','https://photon.komoot.io').rstrip('/')+'/api/'
    key=hashlib.sha256((url+'\n'+query.casefold()).encode()).hexdigest()
    now=time.time()
    try:
        with _connection() as db:
            row=db.execute('SELECT created,data FROM search_cache WHERE key=?',(key,)).fetchone()
            if row and now-row[0]<30*86400:
                data=json.loads(row[1]);data.update(cached=True,external_api_calls=0);return data
            db.execute('BEGIN IMMEDIATE')
            gate=db.execute('SELECT next_at FROM rate_gate WHERE id=1').fetchone()
            if gate and now<gate[0]:
                raise HTTPException(429,'공개 지도 검색은 초당 1회로 제한됩니다. 잠시 후 다시 검색하세요.',headers={'Retry-After':'2'})
            db.execute('INSERT INTO rate_gate VALUES (1,?) ON CONFLICT(id) DO UPDATE SET next_at=excluded.next_at',(now+1.1,))
            db.commit()
    except sqlite3.Error:
        raise HTTPException(503,'검색 캐시 사용 불가. 외부 호출 없이 중단되었습니다.')
    try:
        response=httpx.get(url,params={'q':query,'limit':5,'bbox':'124,33,132,39'},
                           headers={'User-Agent':'GyeopModularStudio/1.0 (architectural site planning; Photon place search)','Accept-Language':'ko'},timeout=15)
        response.raise_for_status();places=_normalise_response(response.json())
    except (httpx.HTTPError,ValueError,TypeError):
        raise HTTPException(503,'공개 장소 검색 연결 실패. 기존 좌표는 유지됩니다. 좌표 직접 입력 또는 예시 검색 사용 가능.')
    data={'results':places,'source':'Photon · OpenStreetMap','mode':'live','cached':False,'external_api_calls':1,'attribution':ATTRIBUTION,'policy_url':POLICY,'message':'' if places else '지원 범위 내 검색 결과 없음. 학교명에 지역명 추가 또는 좌표 직접 입력 필요.'}
    try:
        with _connection() as db:
            db.execute('INSERT INTO search_cache VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET created=excluded.created,data=excluded.data',(key,now,json.dumps(data,ensure_ascii=False)))
    except sqlite3.Error:
        # Do not retry uncached successful requests. The caller still receives
        # useful results and a clear cache warning for operator attention.
        data['message']='검색 완료 · 로컬 캐시 저장 실패'
    return data
