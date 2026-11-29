"""Explicit anonymous capabilities and bounded, process-local admission control.

Integration: after validating a supplied API key, otherwise call
``response = await public_policy.dispatch(request, call_next)``. A non-None
response is complete; None means the existing authenticated path must handle it.
Do not treat None as authorization. Keep RequestBoundary host/origin enforcement.

This limiter is for one API process (the free deployment uses one worker). It
does not claim distributed quotas, memory isolation, or solver cancellation.
Client identity uses the ASGI peer only, never user-supplied forwarding headers.
Only an explicitly trusted proxy may normalize scope.client before this layer.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import math
import os
import re
import secrets
import threading
import time

from starlette.datastructures import Headers
from starlette.responses import JSONResponse,FileResponse
from starlette.concurrency import run_in_threadpool
from .public_models import PublicModelFiles,PublicModelError,FILES as PUBLIC_MODEL_FILES


@dataclass(frozen=True)
class Route:
    cost: int = 1
    compute: bool = False
    network: bool = False
    allow_live: bool = True
    response: str | None = None
    # Some calculation schemas use `mode` for a physical model rather than an
    # execution/LLM mode. Only explicitly enumerated route-local values qualify.
    body_modes: tuple[str, ...] | None = None


# No persistence APIs, uploaded documents or archived reports. A separate exact
# curated artifact resolver handles catalog UUIDs without opening data/revisions.
# Free live geocoding/statistics are not paid AI generation.
PUBLIC_ROUTES = {
    ('GET','/api/studio/status'): Route(response='studio-status'),
    ('GET','/api/knowledge/status'): Route(response='knowledge-status'),
    ('GET','/api/knowledge/documents'): Route(response='empty-documents'),
    ('GET','/api/spatial/schema'): Route(),
    ('POST','/api/gis/geocode'): Route(cost=4,network=True),
    ('POST','/api/gis/coordinate'): Route(),
    ('POST','/api/gis/boundary-origin'): Route(compute=True),
    ('POST','/api/gis/parcel'): Route(compute=True),
    ('POST','/api/public/sites/context'): Route(cost=4,network=True),
    ('POST','/api/public/sites/report'): Route(cost=4,compute=True,network=True),
    ('POST','/api/public/designs/search'): Route(cost=6,compute=True),
    ('POST','/api/public/designs/proposal'): Route(cost=4,compute=True,allow_live=False),
    ('POST','/api/public/solar/weather'): Route(cost=2,compute=True),
    ('POST','/api/public/solar/report'): Route(cost=4,compute=True),
    ('POST','/api/public/cfd/analyse'): Route(cost=8,compute=True,body_modes=('reference_2d','physical_air')),
    ('POST','/api/public/cfd/report'): Route(cost=8,compute=True,body_modes=('reference_2d','physical_air')),
    ('POST','/api/public/operations/analyse'): Route(cost=2,compute=True),
    ('POST','/api/public/operations/report'): Route(cost=4,compute=True),
    ('POST','/api/spatial/parameters'): Route(),
    ('POST','/api/spatial/proposals'): Route(cost=3,compute=True,allow_live=False),
    ('POST','/api/spatial/validate'): Route(compute=True),
    ('POST','/api/spatial/parcel'): Route(compute=True),
    ('POST','/api/spatial/report'): Route(cost=4,compute=True),
    ('POST','/api/spatial/fem'): Route(cost=8,compute=True),
    ('POST','/api/spatial/fem/report'): Route(cost=8,compute=True),
    ('POST','/api/environment/analyse'): Route(cost=2,compute=True),
    ('POST','/api/environment/loadcase-preview'): Route(compute=True),
    ('POST','/api/simulation/fem'): Route(cost=8,compute=True),
    ('POST','/api/studio/evaluate'): Route(cost=3,compute=True),
    # PRIVATE_REFERENCES must remain absent/null: these handlers otherwise read
    # saved revisions/results. Their strict endpoint schemas validate the rest.
    ('POST','/api/studio/cost'): Route(cost=2,compute=True),
    ('POST','/api/reports/pdf'): Route(cost=4,compute=True),
}

PRIVATE_REFERENCES = frozenset({
    'revision_id','source_revision_id','render_job_id','research_id','project_id',
    'document_ids','site_evidence','site_report_id','site_report_sha256',
    'mesh_solar_result_id','cfd_result_id','fem_result_id','model_id',
    'saved_design_id','attachment_ids','proposal_id','parent_proposal_id','job_id','storage_path','file_path',
})


@dataclass(frozen=True)
class Limits:
    body_bytes: int = 256_000
    body_seconds: float = 12.
    per_ip_capacity: float = 40.
    per_ip_refill: float = .5
    global_capacity: float = 160.
    global_refill: float = 2.
    max_requests: int = 6
    max_compute: int = 1
    max_network: int = 1
    max_peers: int = 4096
    peer_ttl: float = 600.

    def __post_init__(self):
        values=vars(self)
        if any(type(value) not in (int,float) or not math.isfinite(value) or value<=0 for value in values.values()):
            raise ValueError('Positive finite public access limits required')
        if any(type(getattr(self,key)) is not int for key in ('body_bytes','max_requests','max_compute','max_network','max_peers')):
            raise ValueError('Integer public access count limits required')


class InvalidInput(Exception):
    def __init__(self,status,message):self.status=status;self.message=message


PUBLIC_MODEL_PATH=re.compile(r'^/api/studio/revisions/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/([^/]+)$')
PUBLIC_MODEL_MEDIA={'model.glb':'model/gltf-binary','design.blend':'application/octet-stream',
                    'result.json':'application/json','model-quality.json':'application/json',
                    'components.csv':'text/csv','quantities.csv':'text/csv',
                    'plan.svg':'image/svg+xml','elevation.svg':'image/svg+xml',
                    'plan.dxf':'application/dxf','elevation.dxf':'application/dxf'}


class PublicFileResponse(FileResponse):
    """Keep the shared request slot until the stream ends or disconnects."""
    def __init__(self,*args,release,**kwargs):
        super().__init__(*args,**kwargs);self._release=release

    async def __call__(self,scope,receive,send):
        try:return await super().__call__(scope,receive,send)
        finally:self._release()


def _json_object(raw):
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise ValueError('duplicate')
            result[key]=value
        return result
    def constant(_):raise ValueError('nonfinite')
    try:
        value=json.loads(raw,object_pairs_hook=pairs,parse_constant=constant)
        if not isinstance(value,dict):raise ValueError('object')
        pending=[(value,0)];visited=0
        while pending:
            item,depth=pending.pop();visited+=1
            if depth>24 or visited>30000:raise ValueError('complexity')
            if isinstance(item,dict):
                if any(key in PRIVATE_REFERENCES and child is not None for key,child in item.items()):
                    raise InvalidInput(401,'저장된 서버 자료는 인증 후 이용 가능')
                pending.extend((child,depth+1) for child in item.values())
            elif isinstance(item,list):pending.extend((child,depth+1) for child in item)
            elif isinstance(item,float) and not math.isfinite(item):raise ValueError('nonfinite')
        return value
    except InvalidInput:raise
    except (ValueError,UnicodeDecodeError,RecursionError):raise InvalidInput(422,'입력 JSON 형식·깊이 확인 필요') from None


def _mode(request):
    modes=[value.decode('latin1').strip().lower() for key,value in request.scope.get('headers',[]) if key.lower()==b'x-gyeop-mode']
    if len(modes)>1 or (modes and modes[0] not in ('demo','live')):
        raise InvalidInput(422,'실행 모드는 demo 또는 live 필요')
    return modes[0] if modes else 'demo'


def _set_mode(request,mode):
    headers=[(key,value) for key,value in request.scope.get('headers',[]) if key.lower()!=b'x-gyeop-mode']
    headers.append((b'x-gyeop-mode',mode.encode('ascii')))
    request.scope['headers']=headers
    request._headers=Headers(raw=headers)


def public_knowledge_status():
    return {'provider':'로컬 데모','model':'데모 · 샘플 자료','mode':'demo','status_label':'데모',
            'configured':True,'verified_at':None,'web_search':False,
            'document_types':['txt','md','docx','pdf'],'max_file_bytes':600000,
            'public_demo':True,'demo':{'network_calls':0,'documents_analyzed':False,'real_world_evidence':False}}


def public_studio_status():
    # No bridge_status(), key presence, connection timestamps or private files.
    return {'blender':{'connected':False},'model':None,'llm':public_knowledge_status(),
            'weather':{'name':'대전 TMYx 2009–2023','hours':8760,'live':False},
            'capabilities':{'render':'browser-webgl','remote_cycles':False,'browser_render':True,'public_demo':True}}


class PublicAccessPolicy:
    def __init__(self,*,enabled=None,limits=None,clock=time.monotonic,model_root=None):
        self.enabled=os.getenv('MODULAR_PUBLIC_DEMO','')=='1' if enabled is None else enabled is True
        self.limits=limits or Limits();self.clock=clock;self._lock=threading.Lock()
        self._salt=secrets.token_bytes(16);self._peers={}
        self._global=[self.limits.global_capacity,self.clock()]
        self._active=0;self._compute=0;self._network=0
        self._models=PublicModelFiles() if model_root is None else PublicModelFiles(model_root)

    def _identity(self,request):
        raw=request.client.host if request.client else ''
        try:
            address=ipaddress.ip_address(raw)
            # One IPv6 /64 shares a bucket, limiting trivial address rotation.
            raw=str(ipaddress.ip_network(str(address)+'/64',strict=False)) if address.version==6 else str(address)
        except ValueError:raw='unknown-peer'
        return hashlib.sha256(self._salt+raw.encode()).digest()

    def _admit(self,identity,route):
        now=self.clock();p=self.limits
        with self._lock:
            if identity not in self._peers:
                if len(self._peers)>=p.max_peers:
                    self._peers={key:bucket for key,bucket in self._peers.items() if now-bucket[1]<=p.peer_ttl}
                if len(self._peers)>=p.max_peers:return 429,60
                self._peers[identity]=[p.per_ip_capacity,now]
            peer=self._peers[identity]
            waits=[]
            for bucket,capacity,refill in [(peer,p.per_ip_capacity,p.per_ip_refill),(self._global,p.global_capacity,p.global_refill)]:
                bucket[0]=min(capacity,bucket[0]+max(0,now-bucket[1])*refill);bucket[1]=now
                if bucket[0]<route.cost:waits.append(math.ceil((route.cost-bucket[0])/refill))
            if waits:return 429,max(1,*waits)
            # Rate charging includes requests rejected for current capacity;
            # callers cannot hammer a busy slot without consuming their quota.
            peer[0]-=route.cost;self._global[0]-=route.cost
            if self._active>=p.max_requests or (route.compute and self._compute>=p.max_compute) or (route.network and self._network>=p.max_network):
                return 503,3
            self._active+=1;self._compute+=int(route.compute);self._network+=int(route.network)
            return None

    def _release(self,route):
        with self._lock:
            self._active-=1;self._compute-=int(route.compute);self._network-=int(route.network)

    @staticmethod
    def _response(value,status=200,headers=None):
        return JSONResponse(value,status_code=status,headers={'Cache-Control':'no-store','Vary':'Origin, X-Gyeop-Mode',**(headers or {})})

    async def _body(self,request):
        raw_headers=request.scope.get('headers',[])
        for name in (b'content-type',b'content-length',b'content-encoding'):
            if sum(key.lower()==name for key,_ in raw_headers)>1:
                raise InvalidInput(400,'중복 본문 헤더 불가')
        content_type=request.headers.get('content-type','').split(';',1)[0].strip().lower()
        if content_type!='application/json':raise InvalidInput(415,'application/json 입력 필요')
        if request.headers.get('content-encoding','identity').lower() not in ('identity',''):
            raise InvalidInput(415,'압축 요청 본문은 지원하지 않음')
        length=request.headers.get('content-length')
        if length is not None and (len(length)>12 or not length.isdecimal() or int(length)>self.limits.body_bytes):
            raise InvalidInput(413,'공개 요청 본문 크기 초과')
        async def collect():
            parts=[];size=0
            async for chunk in request.stream():
                size+=len(chunk)
                if size>self.limits.body_bytes:raise InvalidInput(413,'공개 요청 본문 크기 초과')
                parts.append(chunk)
            if length is not None and size!=int(length):raise InvalidInput(400,'요청 본문 길이 불일치')
            return b''.join(parts)
        try:raw=await asyncio.wait_for(collect(),timeout=self.limits.body_seconds)
        except asyncio.TimeoutError:raise InvalidInput(408,'요청 전송 시간 초과') from None
        request._body=raw  # Replay through Starlette's cached request middleware.
        return _json_object(raw)

    async def dispatch(self,request,call_next):
        """Return response for a public route; None always means auth required."""
        if not self.enabled:return None
        route=PUBLIC_ROUTES.get((request.method,request.url.path))
        model_match=PUBLIC_MODEL_PATH.fullmatch(request.url.path) if request.method=='GET' else None
        if model_match and model_match[2] in PUBLIC_MODEL_FILES:
            route=Route(cost=2,response='curated-model')
        if route is None:return None
        # A supplied incorrect credential is not silently treated as anonymous.
        if request.headers.get('x-api-key'):return None
        try:
            mode=_mode(request)
            if mode=='live' and not route.allow_live:return None
            if request.scope.get('query_string'):raise InvalidInput(422,'공개 기능의 쿼리 매개변수 미지원')
        except InvalidInput as exc:return self._response({'detail':exc.message},exc.status)
        rejected=self._admit(self._identity(request),route)
        if rejected:
            status,retry=rejected
            message='요청량 초과 · 잠시 후 재시도' if status==429 else '다른 계산 진행 중 · 완료 후 재시도'
            return self._response({'detail':message},status,{'Retry-After':str(retry)})
        deferred_release=False
        try:
            if route.response=='curated-model':
                try:artifact=await run_in_threadpool(self._models.resolve,*model_match.groups())
                except (PublicModelError,OSError,ValueError,KeyError,TypeError):
                    return self._response({'detail':'공개 모델 파일 검증 실패'},503)
                if artifact is None:return None
                response=PublicFileResponse(artifact['path'],filename=artifact['name'],media_type=PUBLIC_MODEL_MEDIA[artifact['name']],
                    headers={'Cache-Control':'public, max-age=3600','ETag':'"'+artifact['sha256']+'"',
                             'X-Content-SHA256':artifact['sha256'],'X-Content-Type-Options':'nosniff'},
                    release=lambda:self._release(route))
                deferred_release=True
                return response
            if request.method=='POST':
                data=await self._body(request)
                if 'mode' in data:
                    if route.body_modes is not None:
                        if not isinstance(data['mode'],str) or data['mode'] not in route.body_modes:
                            raise InvalidInput(422,'계산 방식 확인 필요')
                    else:
                        if not isinstance(data['mode'],str) or data['mode'].strip().lower() not in ('demo','live'):
                            raise InvalidInput(422,'본문 실행 모드는 demo 또는 live 필요')
                        body_mode=data['mode'].strip().lower()
                        if body_mode!=mode:
                            # Never select a paid mode from body/header disagreement.
                            raise InvalidInput(422,'요청 헤더와 본문 실행 모드 불일치')
                        if body_mode=='live' and not route.allow_live:return None
                if request.url.path=='/api/gis/geocode' and data.get('source','demo')=='live' and mode!='live':
                    raise InvalidInput(422,'실제 주소 검색은 live 모드 필요')
            _set_mode(request,mode)
            if route.response=='studio-status':return self._response(public_studio_status())
            if route.response=='knowledge-status':return self._response(public_knowledge_status())
            if route.response=='empty-documents':return self._response([])
            response=await call_next(request)
            response.headers['Cache-Control']='no-store'
            return response
        except InvalidInput as exc:return self._response({'detail':exc.message},exc.status)
        finally:
            if not deferred_release:self._release(route)
