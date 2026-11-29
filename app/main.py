import asyncio, os, secrets
from . import settings
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .schemas import ProjectInput,AnalysisInput,TelemetryInput,SelectionInput
from .store import Store,ROOT
from .engine import assess_telemetry,VERSION
from .reports import Artifacts
from .tasks import run_analysis,analyze_task

def create_app(store=None):
    db=store or Store();artifacts=Artifacts();mode=os.getenv('QUEUE_MODE','local');pool=ThreadPoolExecutor(max_workers=2)
    def dispatch(ident):
        if mode=='celery':analyze_task.apply_async(args=[ident],retry=False)
        else:pool.submit(run_analysis,ident,db,artifacts)
    @asynccontextmanager
    async def lifespan(app):
        if os.getenv('MODULAR_SEED_PUBLIC_MODELS') == '1':
            from .public_models import seed_public_models
            seed_public_models()
        if mode=='local':
            for ident in db.recover_local():dispatch(ident)
        yield
        pool.shutdown(wait=True)
    app=FastAPI(title='GCL modular AI API',version='1.0.0',lifespan=lifespan)
    from .request_boundary import RequestBoundary
    from .public_access import PublicAccessPolicy
    public_policy=PublicAccessPolicy()
    origins=[x.strip().rstrip('/') for x in os.getenv('MODULAR_ALLOWED_ORIGINS','').split(',') if x.strip()]
    if origins:
        if any(not x.startswith('https://') or '*' in x for x in origins):
            raise ValueError('Remote frontend origins must be explicit HTTPS origins')
    app.state.store=db
    from .studio_api import router as studio_router
    app.include_router(studio_router)
    from .knowledge import router as knowledge_router
    app.include_router(knowledge_router)
    from .design_copilot import router as copilot_router
    app.include_router(copilot_router)
    from .gis_workspace import router as gis_router
    app.include_router(gis_router)
    from .spatial_design import router as spatial_design_router
    app.include_router(spatial_design_router)
    from .spatial_gis import router as spatial_gis_router
    app.include_router(spatial_gis_router)
    from .spatial_documents import router as spatial_documents_router
    app.include_router(spatial_documents_router)
    from .report_pdf import router as report_pdf_router
    app.include_router(report_pdf_router)
    from .climate_scenarios import router as environment_router
    app.include_router(environment_router)
    from .environment_loads import router as environment_loads_router
    app.include_router(environment_loads_router)
    from .site_context import router as site_context_router
    app.include_router(site_context_router)
    from .public_site_context import router as public_site_context_router
    app.include_router(public_site_context_router)
    from .public_designs import router as public_designs_router
    app.include_router(public_designs_router)
    from .public_cfd import router as public_cfd_router
    app.include_router(public_cfd_router)
    from .public_operations import router as public_operations_router
    app.include_router(public_operations_router)
    from .public_copilot import router as public_copilot_router
    app.include_router(public_copilot_router)
    from .public_solar import router as public_solar_router
    app.include_router(public_solar_router)
    from .fem import router as fem_router
    app.include_router(fem_router)
    from .spatial_fem import router as spatial_fem_router
    app.include_router(spatial_fem_router)
    from .spatial_fem_report import router as spatial_fem_report_router
    app.include_router(spatial_fem_report_router)
    from .cfd import router as cfd_router
    app.include_router(cfd_router)
    from .mesh_solar import router as mesh_solar_router
    app.include_router(mesh_solar_router)
    from .render_jobs import router as render_router
    app.include_router(render_router)
    from .solar_comparison import router as solar_comparison_router
    app.include_router(solar_comparison_router)
    from .model_studies import router as model_studies_router
    app.include_router(model_studies_router)
    @app.middleware('http')
    async def access(request:Request,call_next):
        response=None
        if request.url.path.startswith('/api/') and request.method!='OPTIONS':
            token=os.getenv('API_TOKEN','')
            if token and not secrets.compare_digest(request.headers.get('X-API-Key',''),token):
                response=await public_policy.dispatch(request,call_next)
                if response is None:
                    response=JSONResponse({'detail':'서버 저장 자료와 유료 AI는 이용 권한이 필요합니다.'},status_code=401)
            length=request.headers.get('content-length')
            if length and (not length.isdigit() or int(length)>1_000_000):return JSONResponse({'detail':'요청 크기는 1 MB 이하로 제한됩니다.'},status_code=413)
        if response is None:response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        return response
    # Host/origin and byte limits also cover policy-generated public status.
    app.add_middleware(RequestBoundary)
    # CORS must wrap authentication as well: the frontend needs to read a 401
    # to show the access-key form, rather than receiving an opaque network error.
    if origins:
        from starlette.middleware.cors import CORSMiddleware
        app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST'],
                           allow_headers=['Content-Type','X-API-Key','X-Gyeop-Mode'],
                           expose_headers=['Content-Disposition','X-Report-Calculations','X-External-API-Calls'],max_age=600)
    def project(ident):
        data=db.get_project(ident)
        if not data:raise HTTPException(404,'사업을 찾을 수 없습니다.')
        return data
    def job(ident):
        data=db.get_job(ident)
        if not data:raise HTTPException(404,'분석 작업을 찾을 수 없습니다.')
        return data

    @app.get('/health')
    def health():return {'status':'ok','engine_version':VERSION}
    @app.get('/api/system')
    def system():
        return {'queue':mode,'database':db.engine.dialect.name,'telemetry_database':db.sensor_engine.dialect.name,'artifacts':artifacts.mode,'engine_version':VERSION,
            'connectors':[{'name':'기상청','status':'not_connected','detail':'관측자료 수집 미연결. 분석에는 입력한 설계 기온을 사용합니다.'},{'name':'V-World / DEM / 침수지도','status':'not_connected','detail':'GeoJSON 경계와 경사·침수 여부를 직접 입력할 수 있습니다.'},{'name':'MQTT','status':'configured' if os.getenv('MQTT_HOST') else 'not_connected','detail':'수집 프로세스 실행 여부는 최근 센서 수신 시각으로 확인하세요.'}],
            'search':'3개 고정 후보 탐색','llm':'not_used','control':'read_only_recommendations'}
    @app.get('/api/projects')
    def projects():return db.list_projects()
    @app.post('/api/projects',status_code=201)
    def add_project(payload:ProjectInput):return db.create_project(payload.model_dump(mode='json'))
    @app.get('/api/projects/{project_id}')
    def get_project(project_id:str):return project(project_id)
    @app.post('/api/projects/{project_id}/analyses',status_code=202)
    def submit(project_id:str,payload:AnalysisInput):
        project(project_id);ident=db.create_job(project_id,payload.priority)
        try:dispatch(ident)
        except Exception:
            db.fail(ident,'작업 큐에 연결하지 못했습니다. 큐 연결을 확인한 뒤 다시 접수하세요.')
            raise HTTPException(503,{'message':'작업 큐 연결 실패','job_id':ident})
        return {'job_id':ident,'status':'queued','status_url':f'/api/jobs/{ident}'}
    @app.get('/api/jobs/{job_id}')
    def get_job(job_id:str):return job(job_id)
    @app.post('/api/projects/{project_id}/selection')
    def selection(project_id:str,payload:SelectionInput):
        project(project_id);j=job(payload.job_id)
        if j['project_id']!=project_id:raise HTTPException(404,'해당 사업의 작업이 아닙니다.')
        if j['status']!='succeeded':raise HTTPException(409,'완료된 분석에서 선택하세요.')
        c=next((c for c in j['result']['candidates'] if c['id']==payload.candidate_id),None)
        if not c or not c['eligible']:raise HTTPException(422,'선택할 수 없는 대안입니다.')
        db.select(project_id,payload.job_id,payload.candidate_id);return project(project_id)
    @app.get('/api/projects/{project_id}/report')
    def report(project_id:str,job_id:str|None=None,format:str='html'):
        pr=project(project_id);ident=job_id or (pr['selected'] or {}).get('job_id') or pr['latest_job_id']
        if not ident:raise HTTPException(404,'완료된 분석이 없습니다.')
        j=job(ident)
        if j['project_id']!=project_id:raise HTTPException(404,'해당 사업의 보고서가 아닙니다.')
        if j['status']!='succeeded':raise HTTPException(409,'분석이 완료되지 않았습니다.')
        if format=='json':return JSONResponse(j['result'],headers={'Content-Disposition':f'attachment; filename="report-{ident}.json"'})
        if format!='html':raise HTTPException(422,'html 또는 json 형식을 사용하세요.')
        try:return HTMLResponse(artifacts.get(j['artifact']))
        except Exception:raise HTTPException(503,'결과서 저장소에 접근할 수 없습니다.')
    @app.post('/api/projects/{project_id}/telemetry',status_code=201)
    def telemetry(project_id:str,payload:TelemetryInput):
        project(project_id);r=db.add_reading(project_id,payload)
        if not r:raise HTTPException(409,'동일 센서·측정 시각의 자료가 이미 있습니다.')
        return {'reading':r,'assessment':assess_telemetry(r)}
    @app.get('/api/projects/{project_id}/telemetry')
    def readings(project_id:str):
        project(project_id);items=db.readings(project_id)
        actual=[r for r in items if r['source']!='example']
        latest=actual[0] if actual else None
        return {'readings':items,'latest':latest,'assessment':assess_telemetry(latest) if latest else None,'example_count':sum(r['source']=='example' for r in items)}
    app.mount('/static',StaticFiles(directory=ROOT/'web'),name='static')
    @app.get('/',include_in_schema=False)
    def index():return FileResponse(ROOT/'web'/'studio.html')
    @app.get('/classic',include_in_schema=False)
    def classic():return FileResponse(ROOT/'web'/'index.html')
    return app

app=create_app()
