"""Bounded public CFD continuation; private result IDs never exposed."""
from collections import OrderedDict
from datetime import datetime,timezone
import hashlib
import json
import time
from typing import Literal
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import Field
from . import cfd
from .cfd_report import render_pdf

router=APIRouter(prefix='/api/public/cfd',tags=['Public reference CFD'])
TIME_LIMIT_SECONDS=18.
CHECKPOINT_TTL_SECONDS=600.
MAX_CHECKPOINTS=2  # <2.3 MiB populations + previous velocity, not full JSON fields
_CHECKPOINTS=OrderedDict()


class PublicCFDInput(cfd.CFDInput):
    resolution:Literal[12]=12
    max_steps:int=Field(default=24000,ge=1000,le=24000,strict=True)


def checkpoint_key(data):
    body=json.dumps(data.model_dump(mode='json'),sort_keys=True,separators=(',',':'))
    return hashlib.sha256((cfd.VERSION+'\n'+body).encode()).hexdigest()


def compute(data:PublicCFDInput,*,report_only=False):
    if not cfd.SLOT.acquire(blocking=False):raise HTTPException(429,'유동 계산 진행 중 · 완료 후 재요청',headers={'Retry-After':'15'})
    try:
        now=time.monotonic()
        for key in list(_CHECKPOINTS):
            if now-_CHECKPOINTS[key]['updated']>CHECKPOINT_TTL_SECONDS:del _CHECKPOINTS[key]
        key=checkpoint_key(data);entry=_CHECKPOINTS.get(key)
        if report_only and (not entry or entry['state'].get('reason') not in ('converged','iteration_limit')):
            raise HTTPException(409,'완료된 계산 상태 없음 · 동일 조건으로 해석 완료 후 검토서 저장')
        if entry is None:
            while len(_CHECKPOINTS)>=MAX_CHECKPOINTS:_CHECKPOINTS.popitem(last=False)
            entry={'state':{},'updated':now,'slices':0};_CHECKPOINTS[key]=entry
        _CHECKPOINTS.move_to_end(key)
        before=entry['state'].get('step',0)
        try:result=cfd.solve(data,time_limit=TIME_LIMIT_SECONDS,checkpoint=entry['state'])
        except Exception:
            _CHECKPOINTS.pop(key,None)
            raise
        entry['updated']=time.monotonic()
        if result['diagnostics']['steps']>before:entry['slices']+=1
        result.update(id=None,storage='bounded-continuation',artifacts={},created_at=datetime.now(timezone.utc).isoformat(),external_api_calls=0,
                      continuation={'can_continue':result['status']=='time_limit','previous_steps':before,'slices':entry['slices'],
                                    'expires_after_seconds':CHECKPOINT_TTL_SECONDS,'checkpoint_key':key},
                      public_limits={'resolution':12,'max_steps':24000,'time_limit_seconds':TIME_LIMIT_SECONDS,
                                     'max_checkpoints':MAX_CHECKPOINTS,'checkpoint_ttl_seconds':CHECKPOINT_TTL_SECONDS})
        return result
    finally:cfd.SLOT.release()


@router.post('/analyse')
def analyse(data:PublicCFDInput,response:Response):
    response.headers['Cache-Control']='no-store'
    return compute(data)


@router.post('/report')
def report(data:PublicCFDInput):
    result=compute(data,report_only=True)
    return Response(render_pdf(result),media_type='application/pdf',headers={
        'Content-Disposition':'attachment; filename="gcl-cfd-report.pdf"','Cache-Control':'no-store',
        'X-CFD-Status':result['status'],'X-Analysis-Fingerprint':result['input_fingerprint'],'X-External-API-Calls':'0'})
