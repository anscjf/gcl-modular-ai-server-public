import json,time,uuid,logging,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter,HTTPException,Header
from fastapi.responses import FileResponse
from .design_ai import DesignInput,search,hourly,vector,ART,ROOT,surrogate
from .engine import assess_telemetry
from .schemas import StrictModel
from pydantic import Field,field_validator,model_validator
from .site_report import report as site_report
from .costing import CostInput,UnitRates,estimate
from .report_pdf import ManualTelemetry
from .fem import FEMInput
from .climate_scenarios import ClimateConditions,conditions_for_design
from .site_evidence import SiteEvidenceRef, checked_site_report, load_context
from fastapi.responses import Response
import io,zipfile

router=APIRouter(prefix='/api/studio',tags=['Design studio'])
QUEUE=ROOT/'data'/'bridge';QUEUE.mkdir(parents=True,exist_ok=True)
JOBS=ROOT/'data'/'studies';JOBS.mkdir(parents=True,exist_ok=True)
pool=ThreadPoolExecutor(max_workers=1)
DESIGNS=ROOT/'data'/'designs';DESIGNS.mkdir(exist_ok=True)

class SavedParcel(StrictModel):
    boundary:dict|None=None
    source_label:str=Field(default='',max_length=120)
    east_m:float=Field(default=0,ge=-500,le=500)
    north_m:float=Field(default=0,ge=-500,le=500)
    @field_validator('boundary')
    @classmethod
    def valid_boundary(cls,value):
        if value is not None:
            from .gis_workspace import polygon_from_geojson
            polygon_from_geojson(value)
        return value

class SavedDesign(StrictModel):
    title:str=Field(min_length=1,max_length=100)
    parameters:DesignInput
    rates:UnitRates=Field(default_factory=UnitRates)
    study_id:str|None=None
    revision_id:str|None=None
    site_report_id:str|None=None
    site_report_sha256:str|None=Field(default=None,pattern=r'^[0-9a-f]{64}$')
    site_evidence:SiteEvidenceRef|None=None
    project_id:str|None=None
    research_id:str|None=None
    copilot_id:str|None=None
    gis_state:SavedParcel|None=None
    telemetry:ManualTelemetry|None=None
    environment_conditions:ClimateConditions|None=None
    fem_input:FEMInput|None=None
    cfd_result_id:uuid.UUID|None=None
    mesh_solar_result_id:uuid.UUID|None=None
    render_job_id:uuid.UUID|None=None

    @model_validator(mode='after')
    def align_environment_geometry(self):
        if self.environment_conditions is not None:
            self.environment_conditions=conditions_for_design(self.parameters,self.environment_conditions)
        from .environment_loads import verify_integrated_environment
        verify_integrated_environment(self.parameters,self.environment_conditions,self.fem_input)
        return self

@router.post('/site-report')
def geography(p:DesignInput,x_gyeop_mode:str=Header(default='live')):
    result=site_report(p,allow_network=x_gyeop_mode!='demo');ident=str(uuid.uuid4());result['id']=ident
    folder=ROOT/'data'/'site-reports';folder.mkdir(exist_ok=True);save(folder/(ident+'.json'),result);return checked_site_report(ident,p,ROOT)

@router.get('/site-reports/{ident}')
def get_site_report(ident:str):
    path=ROOT/'data'/'site-reports'/(valid_id(ident)+'.json')
    if not path.exists():raise HTTPException(404)
    try:
        result=json.loads(path.read_text(encoding='utf8'))
        parameters=DesignInput.model_validate(result['parameters'])
    except (OSError,ValueError,KeyError,TypeError):raise HTTPException(409,'부지 보고서 원본 형식 손상 · 재조회 필요')
    return checked_site_report(ident,parameters,ROOT)

@router.post('/cost')
def cost(p:CostInput):
    if p.revision_id:
        revision=ROOT/'data'/'revisions'/valid_id(p.revision_id)/'result.json'
        if not revision.exists():raise HTTPException(404,'설계 파일이 없습니다.')
        d=json.loads(revision.read_text(encoding='utf8'))
        if DesignInput(**d['parameters']).model_dump()!=p.parameters.model_dump():raise HTTPException(409,'수정한 조건으로 Blender 파일을 다시 생성하세요.')
    return estimate(p,artifact_root=ROOT)

@router.post('/designs',status_code=201)
def save_design(p:SavedDesign):
    site=checked_site_report(p.site_report_id,p.parameters,ROOT,p.site_report_sha256)
    if site:p.site_report_sha256=site['evidence_sha256']
    if p.site_evidence:load_context(p.site_evidence,p.parameters,ROOT)
    if p.copilot_id:
        from .design_copilot import read as read_copilot, ParcelContext, parcel_fingerprint
        proposal=read_copilot(p.copilot_id)
        if proposal['status']!='applied':raise HTTPException(409,'반영 완료된 수정안만 저장 가능')
        if DesignInput(**proposal['proposed']['parameters']).model_dump()!=p.parameters.model_dump():
            raise HTTPException(409,'수정 제안과 현재 설계 조건 불일치')
        original_context=proposal.get('parcel_context')
        expected_parcel=proposal.get('parcel_fingerprint') or parcel_fingerprint(ParcelContext.model_validate(original_context) if original_context is not None else None)
        current_context=ParcelContext.model_validate(p.gis_state.model_dump()) if p.gis_state is not None else None
        if parcel_fingerprint(current_context)!=expected_parcel:
            raise HTTPException(409,'필지 경계 또는 배치 위치 변경 감지. 수정 제안 재생성 후 저장 필요')
    if p.research_id:
        from .knowledge import read
        if read('research',p.research_id)['status']!='succeeded':raise HTTPException(409,'완료된 조사만 저장할 수 있습니다.')
    for value,folder,name in [(p.study_id,JOBS,None),(p.revision_id,ROOT/'data'/'revisions','result.json'),(p.site_report_id,ROOT/'data'/'site-reports',None)]:
        if value:
            ident=valid_id(value);path=folder/ident/name if name else folder/(ident+'.json')
            if not path.exists():raise HTTPException(404,'연결한 기록을 찾을 수 없습니다.')
            if name=='result.json':
                try:linked=json.loads(path.read_text(encoding='utf8'))
                except (OSError,ValueError) as exc:raise HTTPException(409,'모델 결과 기록 손상 · 재생성 필요') from exc
                if linked.get('status')!='succeeded':
                    raise HTTPException(409,'완료된 Blender 모델만 저장 가능')
                try:linked_parameters=DesignInput.model_validate(linked['parameters'])
                except (KeyError,ValueError,TypeError):
                    raise HTTPException(409,'모델 조건 기록 불완전 · 재생성 필요')
                if linked_parameters.model_dump()!=p.parameters.model_dump():
                    raise HTTPException(409,'저장 조건과 Blender 모델 불일치 · 현재 조건으로 재생성 필요')
    from .saved_verification import validate_links
    verification_links,_=validate_links(p)
    ident=str(uuid.uuid4());d={'id':ident,'created_at':time.time(),**p.model_dump(mode='json')}
    if verification_links:d['verification_links']=verification_links
    if p.gis_state is not None:
        from .gis_workspace import ParcelInput,analyse_parcel
        keys=('latitude','longitude','site_width_m','site_depth_m','setback_m','layout','azimuth_deg','projection_m')
        values={k:getattr(p.parameters,k) for k in keys}
        try:d['gis_report']=analyse_parcel(ParcelInput(**values,**p.gis_state.model_dump()))
        except ValueError as exc:raise HTTPException(422,str(exc))
    save(DESIGNS/(ident+'.json'),d);return d

@router.get('/designs')
def designs():return [json.loads(p.read_text(encoding='utf8')) for p in sorted(DESIGNS.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:100]]

@router.get('/designs/{ident}')
def design(ident:str):
    path=DESIGNS/(valid_id(ident)+'.json')
    if not path.exists():raise HTTPException(404)
    return json.loads(path.read_text(encoding='utf8'))

@router.get('/designs/{ident}/package')
def design_package(ident:str):
    d=design(ident);buffer=io.BytesIO()
    from .delivery_report import render
    from .saved_verification import validate_links
    # Stored metadata is server-owned. Legacy saves without linked fields remain valid.
    try:saved=SavedDesign.model_validate({key:value for key,value in d.items() if key in SavedDesign.model_fields})
    except ValueError as exc:raise HTTPException(409,'저장 설계 입력 기록 손상 · 다시 저장 필요') from exc
    verified_links,linked_artifacts=validate_links(saved,expected=d.get('verification_links'))
    site=checked_site_report(saved.site_report_id,saved.parameters,ROOT,saved.site_report_sha256)
    revision_path=ROOT/'data/revisions'/valid_id(d['revision_id'])/'result.json' if d.get('revision_id') else None
    if revision_path is not None and not revision_path.is_file():raise HTTPException(409,'저장 모델 산출물 누락 · 재생성 필요')
    try:revision=json.loads(revision_path.read_text(encoding='utf8')) if revision_path else None
    except (OSError,ValueError) as exc:raise HTTPException(409,'저장 모델 결과 기록 손상 · 재생성 필요') from exc
    from .knowledge import read
    research=read('research',d['research_id']) if d.get('research_id') else None
    from .report_pdf import PDFInput,compute_report,render_pdf
    pdf_data=compute_report(PDFInput(kind='combined',project_name=d['title'],parameters=d['parameters'],rates=d.get('rates',{}),revision_id=d.get('revision_id'),parcel_context=d.get('gis_state'),telemetry=d.get('telemetry'),environment_conditions=d.get('environment_conditions'),fem_input=saved.fem_input,cfd_result_id=saved.cfd_result_id,mesh_solar_result_id=saved.mesh_solar_result_id,render_job_id=saved.render_job_id,site_report_id=saved.site_report_id,site_report_sha256=saved.site_report_sha256,site_evidence=saved.site_evidence),artifact_root=ROOT)
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('analysis-verification.pdf',render_pdf(pdf_data))
        for name,raw in linked_artifacts.items():z.writestr('verification/'+name,raw)
        if saved.fem_input is not None:
            z.writestr('verification/fem-input.json',saved.fem_input.model_dump_json(indent=2))
            z.writestr('verification/fem-result.json',json.dumps(pdf_data['fem'],ensure_ascii=False,indent=2))
        if pdf_data.get('environmental_screening'):
            z.writestr('environmental-screening.json',json.dumps(pdf_data['environmental_screening'],ensure_ascii=False,indent=2))
        if pdf_data.get('site_context'):
            z.writestr('site-context.json',json.dumps(pdf_data['site_context'],ensure_ascii=False,indent=2))
        # All delivery formats share the validated parcel/revision snapshot.
        z.writestr('report.html',render(d,pdf_data['cost'],site,revision,research))
        z.writestr('design.json',json.dumps(d,ensure_ascii=False,indent=2));z.writestr('cost.json',json.dumps(pdf_data['cost'],ensure_ascii=False,indent=2));z.writestr('evaluation.json',json.dumps(pdf_data['metrics'],ensure_ascii=False,indent=2))
        if site:z.writestr('site-report.json',json.dumps(site,ensure_ascii=False,indent=2))
        if d.get('research_id'):
            z.writestr('research.json',json.dumps(research,ensure_ascii=False,indent=2))
        if d.get('copilot_id'):
            from .design_copilot import read as read_copilot
            z.writestr('ai-design-change.json',json.dumps(read_copilot(d['copilot_id']),ensure_ascii=False,indent=2))
        if d.get('gis_report'):
            z.writestr('gis-analysis.json',json.dumps(d['gis_report'],ensure_ascii=False,indent=2))
            z.writestr('site-boundary.geojson',json.dumps({'type':'Feature','properties':{'source':d['gis_report']['source']},'geometry':d['gis_report']['boundary_geojson']},ensure_ascii=False,indent=2))
        if d.get('revision_id'):
            folder=ROOT/'data/revisions'/d['revision_id'];rev=json.loads((folder/'result.json').read_text(encoding='utf8'))
            if DesignInput(**rev['parameters']).model_dump()!=DesignInput(**d['parameters']).model_dump():raise HTTPException(409,'저장 조건과 Blender 파일이 다릅니다.')
            for name in ['model.glb', 'design.blend', 'result.json', 'model-quality.json', 'components.csv', 'quantities.csv', 'plan.svg', 'elevation.svg', 'plan.dxf', 'elevation.dxf']:
                if (folder/name).exists():z.write(folder/name,name)
        z.write(ROOT/'blender/design_editor.py','design_editor.py')
        z.writestr('README.txt','GCL modular AI design package\nOpen design.blend in Blender. Run design_editor.py in the Text Editor. Select the GCL tab in the 3D View sidebar, load scene parameters, then adjust and apply.\nImport design.json in the web studio to continue editing.\nEvaluation is simplified physics screening; costs are editable assumed budget rates. Structural engineering and detailed moisture assessment remain necessary.\n')
    # Report generation can take time: do not deliver a result replaced during that interval.
    validate_links(saved,expected=verified_links)
    return Response(buffer.getvalue(),media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="gyeop-{ident[:8]}.zip"'})
def save(path,data):
    from blender.job_security import atomic_json
    deadline=time.monotonic()+2.;delay=.01
    while True:
        try:return atomic_json(path,data)
        except PermissionError:
            remaining=deadline-time.monotonic()
            if remaining<=0:raise
            time.sleep(min(delay,remaining));delay=min(delay*2,.1)

def search_log(ident,stage,exc):
    # Never log exception messages, parameters, paths, or provider credentials.
    logging.getLogger(__name__).warning('search_job id=%s stage=%s exception_type=%s',ident,stage,type(exc).__name__)

def interrupted_search(row,stage):
    return {**row,'status':'interrupted','stage':stage,'finished_at':time.time(),
            'error':'탐색 실행 또는 결과 저장 중단 · 기록 확인 후 새 요청 필요','automatic_retry':False}
def valid_id(value):
    try:return str(uuid.UUID(value))
    except ValueError:raise HTTPException(422,'잘못된 작업 ID')
def bridge_status():
    try:
        d=json.loads((QUEUE/'heartbeat.json').read_text(encoding='utf8'));return {**d,'connected':time.time()-d['at']<15}
    except (OSError,ValueError):return {'connected':False}
@router.get('/status')
def status():
    card=json.loads((ART/'model-card.json').read_text(encoding='utf8')) if (ART/'model-card.json').exists() else None
    from .knowledge import status as knowledge_status
    low_memory=os.getenv('MODULAR_LOW_MEMORY','').strip()=='1'
    return {'blender':bridge_status(),'model':card,'llm':knowledge_status(),'weather':{'name':'대전 TMYx 2009–2023','hours':8760,'live':False},'capabilities':{'render':'browser-webgl' if low_memory else 'blender-cycles','remote_cycles':not low_memory,'browser_render':True,'public_demo':os.getenv('MODULAR_PUBLIC_DEMO','')=='1'}}
@router.post('/evaluate')
def evaluate(p:DesignInput):return {'parameters':p.model_dump(),'metrics':hourly(vector(p),True)}
@router.post('/search',status_code=202)
def search_job(p:DesignInput):
    from blender.job_security import exclusive_lock
    ident=str(uuid.uuid4());path=JOBS/(ident+'.json')
    row={'id':ident,'status':'queued','parameters':p.model_dump(),'created_at':time.time(),'managed_search':True}
    worker_lock=exclusive_lock(JOBS/(ident+'.worker.lock'));worker_lock.__enter__()
    try:save(path,row)
    except (OSError,ValueError) as exc:
        worker_lock.__exit__(None,None,None);search_log(ident,'queued_state',exc)
        raise HTTPException(503,'탐색 접수 기록 저장 실패 · 작업 미실행') from None
    def work():
        stage='running_state'
        try:
            save(path,{**row,'status':'running','stage':'surrogate_search'})
            stage='surrogate_search';result=search(p)
            stage='result_state';save(path,{**row,'status':'succeeded','stage':'complete','result':result,'finished_at':time.time()})
        except Exception as exc:
            search_log(ident,stage,exc)
            failure=interrupted_search(row,stage) if stage!='surrogate_search' else {
                **row,'status':'failed','stage':stage,'finished_at':time.time(),'error':'대안 탐색 실패 · 입력 조건 및 실행 기록 확인 필요'}
            try:save(path,failure)
            except (OSError,ValueError) as write_exc:search_log(ident,'terminal_state',write_exc)
        finally:worker_lock.__exit__(None,None,None)
    try:pool.submit(work)
    except Exception as exc:
        search_log(ident,'dispatch',exc)
        try:save(path,interrupted_search(row,'dispatch'))
        except (OSError,ValueError) as write_exc:search_log(ident,'terminal_state',write_exc)
        finally:worker_lock.__exit__(None,None,None)
        raise HTTPException(503,{'message':'탐색 실행 접수 실패 · 자동 재실행 없음','job_id':ident}) from None
    return {'id':ident,'status':'queued'}
@router.get('/search/{ident}')
def search_result(ident:str):
    path=JOBS/(valid_id(ident)+'.json')
    if not path.exists():raise HTTPException(404,'탐색 작업 없음')
    try:row=json.loads(path.read_text(encoding='utf8'))
    except (OSError,ValueError):raise HTTPException(409,'탐색 기록 손상 또는 읽기 실패 · 실행 기록 확인 필요') from None
    if not isinstance(row,dict):raise HTTPException(409,'탐색 기록 형식 오류')
    if row.get('managed_search') and row.get('status') in {'queued','running'}:
        from blender.job_security import exclusive_lock
        try:
            with exclusive_lock(JOBS/(valid_id(ident)+'.worker.lock')):
                # Re-read after acquiring the worker's lock: completion may have
                # raced the first read. Never resubmit computation during recovery.
                current=json.loads(path.read_text(encoding='utf8'))
                if not isinstance(current,dict):raise ValueError('Invalid search state')
                if current.get('status') not in {'queued','running'}:return current
                row=interrupted_search(current,'worker_stopped')
                try:save(path,row)
                except OSError as exc:search_log(ident,'recovery_state',exc);row['state_persisted']=False
        except TimeoutError:pass
        except (OSError,ValueError):raise HTTPException(409,'탐색 상태 확인 실패 · 자동 재실행 없음') from None
    return row
@router.get('/history')
def history():
    items=[]
    for path in sorted(JOBS.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:30]:
        try:d=search_result(path.stem)
        except HTTPException:continue
        items.append({'id':d['id'],'status':d['status'],'parameters':d.get('parameters'),'created_at':d.get('created_at'),'evaluations':d.get('result',{}).get('evaluations')})
    return items
@router.post('/blender',status_code=202)
def send_blender(p:DesignInput):
    from .blender_worker import ensure_worker
    from .model_jobs import submit
    return submit(p.model_dump(),QUEUE,ensure_worker)

class ParcelModelInput(StrictModel):
    parameters:DesignInput
    parcel_context:SavedParcel=Field(default_factory=SavedParcel)

@router.post('/blender-with-parcel',status_code=202)
def send_parcel_model(req:ParcelModelInput):
    from .gis_workspace import ParcelInput,analyse_parcel
    keys=('latitude','longitude','site_width_m','site_depth_m','setback_m','layout','azimuth_deg','projection_m')
    try:result=analyse_parcel(ParcelInput(**{k:getattr(req.parameters,k) for k in keys},**req.parcel_context.model_dump()))
    except ValueError as exc:raise HTTPException(422,str(exc))
    if not result['fits']:raise HTTPException(422,'경계·돌출부·이격거리 충돌. 배치 수정 후 모델 생성 필요')
    return {**send_blender(req.parameters),'parcel_check':{'fits':True,'source':result['source'],'conflict_area_m2':result['conflict_area_m2']}}
@router.get('/blender/{ident}')
def blender_result(ident:str):
    from blender.job_security import exclusive_lock,recover_orphans
    try:
        with exclusive_lock(QUEUE/'.enqueue.lock',timeout=.05):recover_orphans(QUEUE)
    except TimeoutError:pass
    ident=valid_id(ident);result=QUEUE/(ident+'.result.json')
    if result.exists():return json.loads(result.read_text(encoding='utf8'))
    pending=QUEUE/(ident+'.request.json');running=QUEUE/(ident+'.request.running')
    if running.exists() or pending.exists():return {'id':ident,'status':'running' if running.exists() else 'queued'}
    raise HTTPException(404,'Blender 작업 없음')
@router.get('/revisions/{ident}/{name}')
def artifact(ident:str,name:str):
    if name not in ('model.glb','design.blend','result.json','model-quality.json','components.csv','quantities.csv','plan.svg','elevation.svg','plan.dxf','elevation.dxf'):raise HTTPException(404)
    base=(ROOT/'data'/'revisions').resolve();folder=base/valid_id(ident);path=folder/name
    if folder.resolve().parent!=base or path.resolve().parent!=folder.resolve() or not path.is_file():raise HTTPException(404)
    manifest=folder/'result.json'
    if not manifest.is_file():raise HTTPException(409,'완료되지 않은 모델 산출물')
    if json.loads(manifest.read_text(encoding='utf8')).get('status')!='succeeded':raise HTTPException(409,'완료되지 않은 모델 산출물')
    return FileResponse(path,filename=name)
