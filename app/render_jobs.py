"""Bounded Cycles render jobs for immutable, user-selected model revisions."""
import hashlib,json,os,threading,time,traceback,uuid,subprocess,contextlib
from pathlib import Path
from typing import Literal,Annotated
from pydantic import Field,model_validator
from fastapi import APIRouter,HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from .schemas import StrictModel
from .design_ai import DesignInput,ROOT
from .mesh_solar import digest,worker_binary,atomic_json
from blender.job_security import exclusive_lock
from .render_camera import camera_frame

router=APIRouter(prefix='/api/render',tags=['revision-render'])
JOBS=ROOT/'data/render_jobs';REVISIONS=ROOT/'data/revisions';METHOD='revision-cycles-render-v1';TIMEOUT_SECONDS=600
FINISH_CONTRACT=ROOT/'web/assets/materials/finish-contract.json'
_owned_jobs={}
_owned_lock=threading.RLock()


class RenderCancelled(Exception):pass


def owned_job(ident):
    with _owned_lock:return _owned_jobs.get(str(ident))


def register_job(ident):
    entry={'cancel':threading.Event(),'process':None}
    with _owned_lock:_owned_jobs[str(ident)]=entry
    return entry


def stop_owned(process):
    # Called only with the Popen object created in run_job. Never reconstruct a
    # process from a stored PID: user Blender and orphan processes are excluded.
    if process.poll() is not None:return
    process.terminate()
    try:process.wait(timeout=10)
    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)


def release_active(ident):
    try:
        with exclusive_lock(JOBS/'.admission.lock',timeout=2):
            active=JOBS/'active.json'
            if active.exists() and json.loads(active.read_text())['id']==ident:active.unlink()
    except (OSError,ValueError,TimeoutError):pass


class CameraView(StrictModel):
    position:list[Annotated[float,Field(strict=True,ge=-500,le=500)]]=Field(min_length=3,max_length=3)
    target:list[Annotated[float,Field(strict=True,ge=-500,le=500)]]=Field(min_length=3,max_length=3)
    up:list[Annotated[float,Field(strict=True,ge=-2,le=2)]]=Field(min_length=3,max_length=3)
    fov_deg:float=Field(strict=True,ge=10,le=100)
    aspect:float=Field(strict=True,ge=.5,le=3)

    @model_validator(mode='after')
    def valid_basis(self):camera_frame(self.model_dump());return self


class RenderInput(StrictModel):
    revision_id:uuid.UUID
    parameters:DesignInput
    camera:Literal['hero','facade','roof','current']='hero'
    lighting:Literal['day','studio','warm']='day'
    skin_finish:Literal['original','ivory','silver','graphite']='original'
    resolution:Literal[1280,1920]=1280
    view:CameraView|None=None

    @model_validator(mode='after')
    def match_current_camera(self):
        if self.camera=='current':
            if self.view is None:raise ValueError('Current camera requires a captured view')
            camera_frame(self.view.model_dump(),self.resolution)
        elif self.view is not None:raise ValueError('Captured view is only supported for current camera')
        return self


def snapshot(req):
    folder=REVISIONS/str(req.revision_id);paths={key:folder/key for key in ('result.json','design.blend','model.glb')}
    if folder.is_symlink() or not folder.is_dir():raise HTTPException(404,'생성 모델 리비전 없음')
    if any(p.is_symlink() or not p.is_file() for p in paths.values()):raise HTTPException(409,'렌더에 필요한 리비전 파일 미완성')
    limits={'result.json':2_000_000,'design.blend':512_000_000,'model.glb':256_000_000}
    if any(p.stat().st_size>limits[key] for key,p in paths.items()):raise HTTPException(409,'모델 파일 크기 한도 초과')
    try:
        result=json.loads(paths['result.json'].read_text(encoding='utf8'));parameters=DesignInput.model_validate(result['parameters'])
    except (ValueError,KeyError,TypeError):raise HTTPException(409,'생성 모델 조건 확인 불가')
    if result.get('status')!='succeeded' or result.get('id')!=str(req.revision_id):raise HTTPException(409,'완료된 생성 모델 필요')
    if parameters!=req.parameters:raise HTTPException(409,'현재 설계와 모델 조건 불일치. 모델 재생성 필요')
    return paths,{key:digest(path) for key,path in paths.items()}


def make_request(req,ident,hashes):
    engine=digest(ROOT/'blender/render_job_worker.py');data=req.model_dump(mode='json')
    camera_engine=digest(ROOT/'app/render_camera.py')
    finish_contract=digest(FINISH_CONTRACT)
    fingerprint=hashlib.sha256(json.dumps({'input':data,'source_hashes':hashes,'engine_sha256':engine,'camera_engine_sha256':camera_engine,'finish_contract_sha256':finish_contract,'method':METHOD},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {**data,'id':ident,'method':METHOD,'source_hashes':hashes,'engine_sha256':engine,'camera_engine_sha256':camera_engine,'finish_contract_sha256':finish_contract,'input_fingerprint':fingerprint,'output_dir':str(JOBS/ident)}


def verified_output(folder):
    result_path=folder/'result.json';request_path=folder/'request.json';image_path=folder/'render.png'
    if not result_path.is_file() or result_path.stat().st_size>2_000_000 or not request_path.is_file():return None
    request=json.loads(request_path.read_text(encoding='utf8'));result=json.loads(result_path.read_text(encoding='utf8'))
    if result.get('status')!='succeeded':return None
    req=RenderInput(**{key:request[key] for key in RenderInput.model_fields if key in request});_,hashes=snapshot(req)
    if hashes!=request['source_hashes'] or result.get('source_hashes')!=hashes:raise HTTPException(409,'원본 모델 변경. 렌더 재실행 필요')
    if any(result.get(key)!=request[key] for key in ('id','revision_id','parameters','input_fingerprint','engine_sha256')):raise HTTPException(409,'렌더 결과 조건 불일치')
    expected={key:request[key] for key in ('camera','lighting','skin_finish','resolution')}
    if result.get('options')!=expected:raise HTTPException(409,'렌더 설정 불일치')
    if request.get('view')!=result.get('view'):raise HTTPException(409,'캡처한 카메라 시점 불일치')
    if req.camera=='current' and (not request.get('camera_engine_sha256') or result.get('camera_engine_sha256')!=request['camera_engine_sha256']):raise HTTPException(409,'현재 시점 변환 기록 불일치')
    if request.get('finish_contract_sha256') and result.get('finish_contract_sha256')!=request['finish_contract_sha256']:raise HTTPException(409,'외피 마감 기준 기록 불일치')
    if not image_path.is_file() or image_path.is_symlink() or image_path.stat().st_size>30_000_000:raise HTTPException(409,'렌더 이미지 미완성')
    if digest(image_path)!=result.get('image_sha256'):raise HTTPException(409,'렌더 이미지 변경 감지')
    try:
        with Image.open(image_path) as image:
            size=tuple(camera_frame(req.view.model_dump(),req.resolution)['resolution']) if req.camera=='current' else (req.resolution,round(req.resolution*2/3))
            if image.format!='PNG' or image.size!=size:raise ValueError('Dimensions mismatch')
            image.verify()
    except (ValueError,OSError):raise HTTPException(409,'렌더 이미지 형식 확인 불가')
    return {**result,'image_url':f'/api/render/jobs/{folder.name}/image.png'}


def recover(folder):
    try:result=verified_output(folder)
    except (HTTPException,ValueError,TypeError,KeyError):
        (folder/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        row={'id':folder.name,'status':'failed','error_code':'render_validation_failed','error':'기존 렌더 결과와 원본 조건 불일치. 재실행 필요'}
        atomic_json(folder/'status.json',row);return row
    if result:
        row={'id':folder.name,'status':'succeeded','recovered_from_atomic_result':True};atomic_json(folder/'status.json',row);return row
    output=folder/'result.json'
    if output.is_file() and output.stat().st_size<2_000_000 and json.loads(output.read_text(encoding='utf8')).get('status')=='failed':
        row={'id':folder.name,'status':'failed','error_code':'render_failed','error':'고화질 렌더 완료 불가. 모델 확인 후 재실행 필요'}
        atomic_json(folder/'status.json',row);return row
    status=folder/'status.json'
    if status.is_file():
        row=json.loads(status.read_text(encoding='utf8'))
        if row.get('status') in ('failed','cancelled'):return row
    return None


def run_job(ident,req,binary,paths,hashes):
    folder=JOBS/ident;process=None;entry=owned_job(ident) or register_job(ident)
    resource=contextlib.ExitStack()
    try:
        if entry['cancel'].is_set():raise RenderCancelled()
        from .blender_resource import blender_slot,process_flags
        resource.enter_context(blender_slot(ROOT,cancel=entry['cancel']))
        atomic_json(folder/'status.json',{'id':ident,'status':'running','started_at':time.time()})
        with (folder/'worker.log').open('wb') as log:
            if entry['cancel'].is_set():raise RenderCancelled()
            process=subprocess.Popen([str(binary),'--background','--disable-autoexec',*process_flags(),str(paths['design.blend']),'--python',str(ROOT/'blender/render_job_worker.py'),'--',str(folder/'request.json')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            with _owned_lock:entry['process']=process
            atomic_json(folder/'status.json',{'id':ident,'status':'running','started_at':time.time(),'worker_pid':getattr(process,'pid',None),'owner_server_pid':os.getpid()})
            deadline=time.monotonic()+TIMEOUT_SECONDS
            while True:
                code=process.poll()
                if code is not None:break
                if entry['cancel'].is_set():stop_owned(process);raise RenderCancelled()
                remaining=deadline-time.monotonic()
                if remaining<=0:process.kill();process.wait(timeout=10);raise TimeoutError('Render exceeded time limit')
                try:code=process.wait(timeout=min(.5,remaining));break
                except subprocess.TimeoutExpired:continue
        if code or verified_output(folder) is None:raise RuntimeError('Render failed')
        atomic_json(folder/'status.json',{'id':ident,'status':'succeeded'})
    except (RenderCancelled,InterruptedError):
        # Completion wins a simultaneous cancel: keep a fully verified image.
        try:completed=verified_output(folder)
        except (HTTPException,ValueError,TypeError,KeyError,OSError):completed=None
        if completed:atomic_json(folder/'status.json',{'id':ident,'status':'succeeded','completed_before_cancel':True})
        else:
            (folder/'result.json').unlink(missing_ok=True)
            atomic_json(folder/'status.json',{'id':ident,'status':'cancelled','finished_at':time.time(),'error_code':'user_cancelled','error':'사용자 요청으로 렌더 중단 · 현재 조건으로 재실행 가능'})
    except Exception as exc:
        if process and process.poll() is None:process.kill();process.wait(timeout=10)
        (folder/'result.json').unlink(missing_ok=True);(folder/'error.log').write_text(traceback.format_exc(),encoding='utf8')
        atomic_json(folder/'status.json',{'id':ident,'status':'failed','error_code':'render_timeout' if isinstance(exc,TimeoutError) else 'render_failed','error':'고화질 렌더 완료 불가. 모델 조건 확인 후 재실행 필요'})
    finally:
        resource.close()
        with _owned_lock:
            if _owned_jobs.get(ident) is entry:_owned_jobs.pop(ident,None)
        release_active(ident)


@router.post('/jobs',status_code=202)
def submit(req:RenderInput):
    paths,hashes=snapshot(req);binary=worker_binary();JOBS.mkdir(parents=True,exist_ok=True)
    try:
        with exclusive_lock(JOBS/'.admission.lock',timeout=2):
            active=JOBS/'active.json'
            if active.exists():
                record=json.loads(active.read_text());recovered=recover(JOBS/record['id'])
                if not recovered and time.time()-record['at']<TIMEOUT_SECONDS+60:raise HTTPException(409,'고화질 렌더 진행 중. 완료 후 재요청 필요')
                active.unlink()
            ident=str(uuid.uuid4());request=make_request(req,ident,hashes)
            for prior in sorted(JOBS.glob('*/result.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:100]:
                if prior.stat().st_size>2_000_000:continue
                result=json.loads(prior.read_text(encoding='utf8'))
                if result.get('status')=='succeeded' and result.get('input_fingerprint')==request['input_fingerprint'] and verified_output(prior.parent):
                    return {'id':prior.parent.name,'status':'succeeded','cached':True,'result_url':f'/api/render/jobs/{prior.parent.name}'}
            folder=JOBS/ident;folder.mkdir();atomic_json(folder/'request.json',request);atomic_json(folder/'status.json',{'id':ident,'status':'queued','created_at':time.time()});atomic_json(active,{'id':ident,'at':time.time()})
            register_job(ident)
            try:threading.Thread(target=run_job,args=(ident,req,binary,paths,hashes),name='render-'+ident[:8],daemon=True).start()
            except Exception:
                with _owned_lock:_owned_jobs.pop(ident,None)
                active.unlink(missing_ok=True)
                atomic_json(folder/'status.json',{'id':ident,'status':'failed','error':'렌더 실행 시작 실패 · 재시도 필요'})
                raise
            return {'id':ident,'status':'queued','cached':False,'result_url':f'/api/render/jobs/{ident}'}
    except TimeoutError:raise HTTPException(409,'렌더 작업 접수 중')


@router.get('/jobs/{ident}')
def poll(ident:uuid.UUID):
    folder=JOBS/str(ident);status=folder/'status.json'
    if not status.is_file():raise HTTPException(404,'렌더 작업 없음')
    row=json.loads(status.read_text(encoding='utf8'))
    if row['status'] in ('queued','running') and (folder/'result.json').is_file():row=recover(folder) or row
    if row['status'] in ('queued','running') and time.time()-row.get('started_at',row.get('created_at',status.stat().st_mtime))>TIMEOUT_SECONDS+60:
        row={'id':str(ident),'status':'failed','error_code':'worker_interrupted','error':'작업 중단 또는 제한시간 초과. 재실행 필요'};atomic_json(status,row)
    if row['status']=='succeeded':
        row['result']=verified_output(folder)
        if row['result'] is None:raise HTTPException(409,'완료 렌더 이미지 확인 불가')
    elif row['status']=='running' and (folder/'progress.json').is_file():row['progress']=json.loads((folder/'progress.json').read_text(encoding='utf8'))
    entry=owned_job(str(ident))
    row['can_cancel']=row['status'] in ('queued','running') and entry is not None
    if row['status'] in ('queued','running') and entry and entry['cancel'].is_set():row.update(status='cancelling',can_cancel=False)
    request=folder/'request.json'
    if request.is_file() and not request.is_symlink() and request.stat().st_size<=2_000_000:
        try:
            data=json.loads(request.read_text(encoding='utf8'));row['request']={k:data[k] for k in RenderInput.model_fields if k in data}
        except (ValueError,OSError):pass
    return row


@router.post('/jobs/{ident}/cancel')
def cancel(ident:uuid.UUID):
    row=poll(ident)
    if row['status'] in ('succeeded','failed','cancelled'):return row
    with _owned_lock:
        entry=_owned_jobs.get(str(ident))
        if entry is None:raise HTTPException(409,'현재 서버가 소유한 렌더 작업 아님 · 프로세스 종료 없이 상태 조회만 가능')
        entry['cancel'].set()
    # Endpoint never writes status.json or kills by PID, avoiding terminal-state
    # overwrite when the worker completes while cancellation is being requested.
    return poll(ident)


@router.get('/jobs/{ident}/image.png')
def image(ident:uuid.UUID):
    folder=JOBS/str(ident)
    if not (folder/'status.json').is_file():raise HTTPException(404,'렌더 작업 없음')
    if verified_output(folder) is None:raise HTTPException(409,'완료 렌더 이미지 필요')
    return FileResponse(folder/'render.png',media_type='image/png',headers={'Cache-Control':'no-store','Content-Disposition':f'inline; filename="render-{ident}.png"'})
