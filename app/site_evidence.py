"""Server-owned immutable site evidence; no provider or model calls."""
import hashlib
import json
import time
import math
from pathlib import Path
from uuid import UUID, uuid5, NAMESPACE_URL

from fastapi import HTTPException
from pydantic import Field
from pyproj import Geod
from .schemas import StrictModel
from .design_ai import ROOT
from blender.job_security import atomic_json, exclusive_lock

MAX_BYTES = 2_000_000


class SiteEvidenceRef(StrictModel):
    id: UUID
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf8')


def read(path):
    try:
        if path.stat().st_size > MAX_BYTES: raise ValueError('size')
        value=json.loads(path.read_text(encoding='utf8'))
        if not isinstance(value,dict): raise ValueError('object')
        return value
    except (OSError,ValueError,TypeError):
        raise HTTPException(409,'부지 근거 기록 확인 불가 · 원본 조회 후 다시 연결 필요')


def same_location(parameters, query):
    try:
        lat,lon=float(query['latitude']),float(query['longitude'])
        if not (33<=lat<=39 and 124<=lon<=132): raise ValueError('coordinates')
        distance=Geod(ellps='WGS84').inv(parameters.longitude,parameters.latitude,lon,lat)[2]
        if distance>1: raise ValueError('location')
    except (KeyError,TypeError,ValueError):
        raise HTTPException(409,'현재 대상지와 부지 근거 좌표 불일치 · 해당 위치 자료 재조회 필요')


def store_context(payload, root=None):
    if payload.get('pending'): return payload
    content={k:v for k,v in payload.items() if k not in ('mode','cached','external_api_calls','evidence','cache_available')}
    raw=canonical(content)
    if len(raw)>MAX_BYTES-1000:raise HTTPException(422,'부지 근거 기록 크기 초과')
    digest=hashlib.sha256(raw).hexdigest()
    identity=str(uuid5(NAMESPACE_URL,'modular-site-context:'+digest))
    folder=Path(root or ROOT)/'data/site-evidence';folder.mkdir(parents=True,exist_ok=True)
    path=folder/(identity+'.json')
    record={'version':1,'id':identity,'sha256':digest,'recorded_at':time.time(),'payload':content}
    with exclusive_lock(folder/'.write.lock',timeout=3):
        if not path.exists(): atomic_json(path,record)
        else:
            load_context(SiteEvidenceRef(id=identity,sha256=digest),root=root)
    return {**payload,'evidence':{'id':identity,'sha256':digest}}


def load_context(reference, parameters=None, root=None):
    reference=SiteEvidenceRef.model_validate(reference)
    record=read(Path(root or ROOT)/'data/site-evidence'/(str(reference.id)+'.json'))
    try:
        payload=record['payload'];recorded=record['recorded_at']
        if record.get('version')!=1:raise ValueError('version')
        from .site_context import ContextInput
        ContextInput.model_validate(payload['input'])
        if not isinstance(payload,dict) or any(not isinstance(payload.get(k),dict) for k in ('climate','surroundings','elevation')):raise ValueError('payload')
        if isinstance(recorded,bool) or not isinstance(recorded,(float,int)) or not math.isfinite(recorded) or not 0<recorded<=time.time()+60:raise ValueError('time')
        digest=hashlib.sha256(canonical(payload)).hexdigest()
    except (KeyError,TypeError,ValueError,OverflowError):
        raise HTTPException(409,'부지 근거 원본 형식 손상 · 재조회 필요')
    if record.get('id')!=str(reference.id) or record.get('sha256')!=reference.sha256 or digest!=reference.sha256:
        raise HTTPException(409,'부지 근거 원본 무결성 확인 실패')
    if parameters is not None:same_location(parameters,payload.get('input',{}))
    return {**payload,'evidence':reference.model_dump(mode='json'),'recorded_at':record['recorded_at'],
            'mode':'saved_evidence','cache_available':True,'cached':True,'external_api_calls':0,
            'evidence_scope':'저장 시점 자료 보존 · 최신 현황과 다를 수 있음 · 설계 기상/법정 하중으로 자동 변환하지 않음'}


def checked_site_report(identity, parameters, root=None, expected_sha256=None):
    if identity is None:return None
    try:identity=str(UUID(str(identity)))
    except ValueError:raise HTTPException(422,'부지 보고서 식별자 확인 필요')
    report=read(Path(root or ROOT)/'data/site-reports'/(identity+'.json'))
    try:
        if report['id']!=identity or not isinstance(report['dem'],dict):raise ValueError('report')
        for key in ('created_at','summer_noon_altitude','winter_noon_altitude'):
            if isinstance(report[key],bool) or not isinstance(report[key],(int,float)) or not math.isfinite(report[key]):raise ValueError('numeric')
        if report['dem'].get('status')=='available':
            for key in ('elevation_m','regional_slope_deg'):
                if not math.isfinite(float(report['dem'][key])):raise ValueError('dem')
        digest=hashlib.sha256(canonical(report)).hexdigest()
    except (ValueError,TypeError,KeyError,OverflowError):raise HTTPException(409,'부지 보고서 원본 형식 손상 · 재조회 필요')
    same_location(parameters,report.get('parameters',{}))
    same_location(parameters,report)
    if expected_sha256 and digest!=expected_sha256:raise HTTPException(409,'부지 보고서 원본 변경 · 재조회 필요')
    return {**report,'evidence_sha256':digest}
