"""Bounded, local-only immutable-revision annual direct-solar jobs."""
import hashlib,json,math,os,subprocess,threading,time,uuid,traceback,contextlib
from pathlib import Path
from typing import Literal
import numpy as np
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import Field
from pyproj import Geod
from .schemas import StrictModel
from .design_ai import DesignInput,ROOT,weather
from blender.job_security import atomic_json as _atomic_json,exclusive_lock

router=APIRouter(prefix='/api/simulation/mesh-solar',tags=['revision-mesh-solar'])
METHOD='revision-opaque-mesh-direct-solar-v1'
JOBS=ROOT/'data/mesh_solar';REVISIONS=ROOT/'data/revisions'
TIMEOUT_SECONDS=900


def atomic_json(path,value):
    # Windows may briefly deny replace while a polling reader / indexer holds it.
    for attempt in range(20):
        try:return _atomic_json(path,value)
        except PermissionError:
            if attempt==19:raise
            time.sleep(.05)


class MeshSolarInput(StrictModel):
    revision_id:uuid.UUID
    parameters:DesignInput
    grid_n:Literal[4,6,12]=6


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def revision_snapshot(req):
    folder=REVISIONS/str(req.revision_id)
    if folder.is_symlink() or not folder.is_dir():raise HTTPException(404,'생성 리비전 없음')
    paths={name:folder/name for name in ('result.json','design.blend','model.glb')}
    if any(p.is_symlink() or not p.is_file() for p in paths.values()):raise HTTPException(409,'리비전 파일 미완성')
    if paths['design.blend'].stat().st_size>512_000_000 or paths['model.glb'].stat().st_size>256_000_000:raise HTTPException(409,'리비전 메시 크기 한도 초과')
    if paths['result.json'].stat().st_size>2_000_000:raise HTTPException(409,'리비전 메타데이터 크기 초과')
    try:
        result=json.loads(paths['result.json'].read_text(encoding='utf8'))
        actual=DesignInput.model_validate(result['parameters'])
    except (ValueError,KeyError,TypeError):raise HTTPException(409,'리비전 조건 확인 불가')
    if result.get('status')!='succeeded' or result.get('id')!=str(req.revision_id):raise HTTPException(409,'완료된 모델 리비전 필요')
    if actual!=req.parameters:raise HTTPException(409,'현재 설계와 모델 리비전 조건 불일치. 모델 재생성 필요')
    return paths,{name:digest(path) for name,path in paths.items()}


def worker_binary():
    config=ROOT/'resources/blender/runtime.json'
    try:settings=json.loads(config.read_text(encoding='utf8'))
    except (OSError,ValueError):settings={}
    binary=Path(os.getenv('BLENDER_EXECUTABLE',settings.get('executable','')))
    if not binary.is_file():raise HTTPException(503,'Blender 실행 환경 미설정')
    return binary.resolve()


def verified_output(folder):
    """Recover only an atomic complete result tied to its immutable request/files."""
    output=folder/'result.json';request_path=folder/'request.json'
    if not output.is_file() or output.stat().st_size>8_000_000 or not request_path.is_file():return None
    request=json.loads(request_path.read_text(encoding='utf8'));result=json.loads(output.read_text(encoding='utf8'))
    if result.get('status') not in ('succeeded','verification_failed'):return None
    required=('method','grid_n','weather','engine_hashes')
    if any(key not in request or key not in result for key in required):
        raise HTTPException(409,'기존 일사 결과의 엔진·기상 검증 기록 누락. 재계산 필요')
    if any(request[key]!=result[key] for key in required):
        raise HTTPException(409,'일사 결과의 계산 방식·표본·기상·엔진 기록 불일치. 재계산 필요')
    engines=request['engine_hashes'];climate=request['weather']
    def sha256_value(value):return isinstance(value,str) and len(value)==64 and all(c in '0123456789abcdef' for c in value)
    if not isinstance(engines,dict) or set(engines)!=set(('blender/mesh_solar_worker.py','app/solar_geometry.py')) or not all(sha256_value(value) for value in engines.values()):
        raise HTTPException(409,'일사 계산 엔진 해시 기록 확인 불가. 재계산 필요')
    if not isinstance(climate,dict) or not sha256_value(climate.get('sha256')) or climate.get('hours')!=8760 or not isinstance(request['method'],str) or not request['method']:
        raise HTTPException(409,'일사 계산 방식·기상 기록 확인 불가. 재계산 필요')
    req=MeshSolarInput(revision_id=request['revision_id'],parameters=request['parameters'],grid_n=request['grid_n'])
    _,hashes=revision_snapshot(req)
    if hashes!=request['hashes']:raise HTTPException(409,'모델 파일 변경. 창면 일사 재계산 필요')
    if result.get('input_fingerprint')!=request['input_fingerprint'] or result.get('hashes')!=hashes or result.get('parameters')!=request['parameters']:
        raise HTTPException(409,'창면 일사 결과와 고정 조건 불일치')
    if result.get('revision_id')!=request['revision_id'] or result.get('hours')!=8760:raise HTTPException(409,'창면 일사 결과 범위 불일치')
    summary=result.get('summary',{});values=[summary.get(k) for k in ('incident_direct_kwh','blocked_direct_kwh','arriving_direct_kwh')]
    if any(not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in values) or abs(values[0]-values[1]-values[2])>max(.0001,values[0]*1e-8):raise HTTPException(409,'창면 일사 결과 보존식 불일치')
    return result


def recover_completed(folder):
    try:result=verified_output(folder)
    except (HTTPException,ValueError,KeyError,TypeError):
        (folder/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        row={'id':folder.name,'status':'failed','error_code':'result_validation_failed','error':'중단된 작업 결과와 모델 조건 불일치. 재계산 필요'}
        atomic_json(folder/'status.json',row);return row
    if result is None:
        output=folder/'result.json'
        if not output.is_file() or output.stat().st_size>8_000_000:return None
        failed=json.loads(output.read_text(encoding='utf8'))
        if failed.get('status')!='failed':return None
        row={'id':folder.name,'status':'failed','error_code':'mesh_solar_failed','error':'창면 일사 계산 완료 불가. 모델 조건 확인 후 재요청 필요.'}
        atomic_json(folder/'status.json',row);return row
    row={'id':folder.name,'status':result['status'],'elapsed_seconds':result.get('elapsed_seconds'),'recovered_from_atomic_result':True}
    atomic_json(folder/'status.json',row)
    return row


def build_request(req,ident,hashes):
    w=weather();meta=w['meta'];az=w['az'];alt=w['alt'];folder=JOBS/ident
    sun=np.column_stack((np.sin(az)*np.cos(alt),np.cos(az)*np.cos(alt),np.sin(alt)))
    _,_,distance=Geod(ellps='WGS84').inv(req.parameters.longitude,req.parameters.latitude,meta['longitude'],meta['latitude'])
    engine_hashes={name:digest(ROOT/name) for name in ('blender/mesh_solar_worker.py','app/solar_geometry.py')}
    fingerprint=hashlib.sha256(json.dumps({'input':req.model_dump(mode='json'),'hashes':hashes,'engine_hashes':engine_hashes,'weather':w['hash'],'method':METHOD},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {'id':ident,'revision_id':str(req.revision_id),'parameters':req.parameters.model_dump(),'grid_n':req.grid_n,'method':METHOD,'hashes':hashes,'engine_hashes':engine_hashes,'input_fingerprint':fingerprint,'sun_vectors':sun.tolist(),'dni':w['df'].dni.to_numpy().tolist(),'months':w['months'].tolist(),'weather':{'name':'대전 TMYx 2009–2023','sha256':w['hash'],'latitude':meta['latitude'],'longitude':meta['longitude'],'site_distance_km':round(distance/1000,2),'solar_position':'pvlib EPW station coordinates, hourly midpoint, apparent elevation','hours':8760,'timezone':str(w['df'].index.tz),'site_weather':False},'output_path':str(folder/'result.json'),'progress_path':str(folder/'progress.json')}


def run_job(ident,req,binary,paths,hashes):
    folder=JOBS/ident;process=None;started=time.monotonic()
    resource=contextlib.ExitStack()
    try:
        from .blender_resource import blender_slot,process_flags
        resource.enter_context(blender_slot(ROOT))
        atomic_json(folder/'status.json',{'id':ident,'status':'running','started_at':time.time()})
        with (folder/'worker.log').open('wb') as log:
            process=subprocess.Popen([str(binary),'--background','--disable-autoexec',*process_flags(),str(paths['design.blend']),'--python',str(ROOT/'blender/mesh_solar_worker.py'),'--',str(folder/'request.json')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            atomic_json(folder/'status.json',{'id':ident,'status':'running','started_at':time.time(),'worker_pid':getattr(process,'pid',None),'owner_server_pid':os.getpid()})
            try:code=process.wait(timeout=TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill();process.wait(timeout=10);raise TimeoutError('창면 일사 계산 제한시간 초과')
        output=folder/'result.json'
        if not output.is_file() or output.stat().st_size>8_000_000:raise RuntimeError('창면 일사 결과 미생성 또는 크기 초과')
        result=json.loads(output.read_text(encoding='utf8'))
        if code or result.get('status')=='failed':raise RuntimeError(result.get('error','Blender 계산 실패'))
        _,after=revision_snapshot(req)
        if hashes!=after:raise RuntimeError('계산 중 모델 파일 변경 감지. 결과 폐기')
        if result.get('input_fingerprint')!=json.loads((folder/'request.json').read_text(encoding='utf8'))['input_fingerprint']:raise RuntimeError('결과 조건 지문 불일치')
        if verified_output(folder) is None:raise RuntimeError('완료 결과 검증 실패')
        atomic_json(folder/'status.json',{'id':ident,'status':result['status'],'elapsed_seconds':round(time.monotonic()-started,2)})
    except Exception as exc:
        if process and process.poll() is None:process.kill();process.wait(timeout=10)
        (folder/'result.json').unlink(missing_ok=True)
        (folder/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        atomic_json(folder/'status.json',{'id':ident,'status':'failed','error_code':'mesh_solar_timeout' if isinstance(exc,TimeoutError) else 'mesh_solar_failed','error':exc.detail if isinstance(exc,HTTPException) else '창면 일사 계산 완료 불가. 모델 조건 확인 후 재요청 필요.'})
    finally:
        resource.close()
        try:
            with exclusive_lock(JOBS/'.admission.lock',timeout=2):
                active=JOBS/'active.json'
                if active.exists() and json.loads(active.read_text())['id']==ident:active.unlink()
        except (OSError,ValueError,TimeoutError):pass


@router.post('/jobs',status_code=202)
def submit(req:MeshSolarInput):
    paths,hashes=revision_snapshot(req);binary=worker_binary();JOBS.mkdir(parents=True,exist_ok=True)
    try:
        with exclusive_lock(JOBS/'.admission.lock',timeout=2):
            active=JOBS/'active.json'
            if active.exists():
                record=json.loads(active.read_text())
                recovered=recover_completed(JOBS/record['id'])
                if not recovered and time.time()-record['at']<TIMEOUT_SECONDS+60:raise HTTPException(409,'창면 일사 계산 진행 중. 완료 후 재요청 필요')
                active.unlink()
            ident=str(uuid.uuid4());request=build_request(req,ident,hashes)
            # Only immutable, previously completed outputs can be reused.
            for prior in sorted(JOBS.glob('*/result.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:100]:
                if prior.stat().st_size>8_000_000:continue
                result=json.loads(prior.read_text(encoding='utf8'))
                if result.get('status')=='succeeded' and result.get('input_fingerprint')==request['input_fingerprint']:
                    try:valid=verified_output(prior.parent)
                    except (HTTPException,ValueError,KeyError,TypeError):continue
                    if valid is None:continue
                    return {'id':prior.parent.name,'status':'succeeded','cached':True,'result_url':f'/api/simulation/mesh-solar/jobs/{prior.parent.name}'}
            folder=JOBS/ident;folder.mkdir();atomic_json(folder/'request.json',request);atomic_json(folder/'status.json',{'id':ident,'status':'queued','created_at':time.time()})
            atomic_json(active,{'id':ident,'at':time.time()})
            threading.Thread(target=run_job,args=(ident,req,binary,paths,hashes),name='mesh-solar-'+ident[:8],daemon=True).start()
            return {'id':ident,'status':'queued','cached':False,'result_url':f'/api/simulation/mesh-solar/jobs/{ident}'}
    except TimeoutError:raise HTTPException(409,'창면 일사 작업 접수 중')


@router.get('/jobs/{ident}')
def poll(ident:uuid.UUID):
    folder=JOBS/str(ident);status=folder/'status.json'
    if not status.is_file():raise HTTPException(404,'창면 일사 작업 없음')
    row=json.loads(status.read_text(encoding='utf8'))
    if row['status'] in ('queued','running') and (folder/'result.json').is_file():
        row=recover_completed(folder) or row
    if row['status'] in ('queued','running') and time.time()-row.get('started_at',row.get('created_at',status.stat().st_mtime))>TIMEOUT_SECONDS+60:
        row={'id':str(ident),'status':'failed','error_code':'worker_interrupted','error':'작업 감시 중단 또는 제한시간 초과. 재요청 필요'}
        atomic_json(status,row)
    if row['status'] in ('succeeded','verification_failed'):
        row['result']=verified_output(folder)
        if row['result'] is None:raise HTTPException(409,'완료된 창면 일사 결과 확인 불가')
    elif row['status']=='running' and (folder/'progress.json').is_file():row['progress']=json.loads((folder/'progress.json').read_text(encoding='utf8'))
    return row


@router.get('/jobs/{ident}/pdf')
def download_pdf(ident:uuid.UUID):
    folder=JOBS/str(ident)
    if not (folder/'status.json').is_file():raise HTTPException(404,'창면 일사 작업 없음')
    result=verified_output(folder)
    if result is None:raise HTTPException(409,'완료된 창면 일사 결과 필요')
    from .mesh_solar_report import render_pdf
    try:content=render_pdf(result)
    except (ValueError,KeyError,TypeError):raise HTTPException(409,'창면 일사 보고서 집계 확인 불가')
    return Response(content,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="mesh-solar-{ident}.pdf"','X-Report-Calculations':'mesh-solar','Cache-Control':'no-store'})
