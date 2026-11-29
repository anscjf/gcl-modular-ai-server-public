"""Downloadable Korean analysis / verification PDF from server-side calculations.

No external API or LLM calls. Parcel boundaries are recalculated in metres;
revision evidence is included only when its parameter snapshot matches the request.
"""
from datetime import date, datetime, timezone, timedelta
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import math
import os
from pathlib import Path
import threading
import sqlite3
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import Field, model_validator
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable, KeepTogether, Image

from .schemas import StrictModel
from .design_ai import DesignInput, ROOT, hourly, vector, weather
from .costing import CostInput, UnitRates, estimate
from .gis_workspace import ParcelInput, analyse_parcel
from .climate_scenarios import ClimateConditions, EnvironmentInput, analyse as analyse_environment, conditions_for_design
from . import site_context as site_statistics
from . import fem as frame_analysis
from .site_evidence import SiteEvidenceRef, checked_site_report, load_context
from .brand import draw_wordmark

router = APIRouter(prefix='/api/reports', tags=['PDF reports'])
FONT_LOCK = threading.Lock()
INK=colors.HexColor('#22282b');MUTED=colors.HexColor('#637078');LINE=colors.HexColor('#dce1e3');ACCENT=colors.HexColor('#315ee8');PALE=colors.HexColor('#f3f5f5')
WIDTH=A4[0]-96


def display_kst(value):
    """Display a source timestamp without changing its original JSON value."""
    try:
        if isinstance(value,bool):raise ValueError('timestamp')
        stamp=datetime.fromtimestamp(value,timezone.utc) if isinstance(value,(int,float)) else datetime.fromisoformat(value.replace('Z','+00:00'))
        if stamp.tzinfo is None:return '시각대 미확인'
        return stamp.astimezone(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST')
    except (ValueError,TypeError,AttributeError,OverflowError,OSError):return '미수신'


def terrain_verification(data):
    site=data.get('site_report') or {};context=data.get('site_context') or {}
    references=[]
    if site.get('dem',{}).get('status')=='available':references.append('지역 DEM·주변 경사 참고')
    if context.get('elevation',{}).get('status')=='available':references.append('기상 보정용 고도 참고')
    if context.get('surroundings',{}).get('status')=='available':references.append('주변 등록 객체 참고')
    return ['지형·침수·주변 차폐','일부 자료' if references else '미수행',
            ' / '.join(references)+' · 부지 내부 측량·침수·지적·주변 높이·차폐 미검증' if references else '외부 지형·지적·음영 데이터 조회 없음']


class ParcelContext(StrictModel):
    boundary: dict | None = None
    source_label: str = Field(default='사용자 경계', max_length=120)
    east_m: float = Field(default=0, ge=-500, le=500)
    north_m: float = Field(default=0, ge=-500, le=500)


class ManualTelemetry(StrictModel):
    indoor_c: float = Field(ge=-20, le=60)
    indoor_rh: float = Field(ge=1, le=100)
    surface_c: float = Field(ge=-40, le=80)
    source: Literal['manual'] = 'manual'


class PDFInput(StrictModel):
    kind: Literal['analysis','design','verification','combined','fem'] = 'combined'
    project_name: str = Field(default='모듈러 교실 계획', min_length=1, max_length=100)
    parameters: DesignInput = Field(default_factory=DesignInput)
    parcel_context: ParcelContext | None = None
    rates: UnitRates = Field(default_factory=UnitRates)
    revision_id: UUID | None = None
    telemetry: ManualTelemetry | None = None
    environment_conditions: ClimateConditions | None = None
    fem_input: frame_analysis.FEMInput | None = None
    cfd_result_id: UUID | None = None
    mesh_solar_result_id: UUID | None = None
    render_job_id: UUID | None = None
    site_report_id: UUID | None = None
    site_report_sha256: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')
    site_evidence: SiteEvidenceRef | None = None

    @model_validator(mode='after')
    def align_environment_geometry(self):
        if self.environment_conditions is not None:
            self.environment_conditions = conditions_for_design(self.parameters, self.environment_conditions)
        if self.fem_input is not None or self.kind=='fem':
            values=self.fem_input.model_dump() if self.fem_input is not None else {}
            self.fem_input=frame_analysis.FEMInput(**{**values,'parameters':self.parameters.model_dump(),'layout':self.parameters.layout})
        from .environment_loads import verify_integrated_environment
        verify_integrated_environment(self.parameters,self.environment_conditions,self.fem_input)
        return self


def register_fonts():
    with FONT_LOCK:
        if 'GyeopKR' in pdfmetrics.getRegisteredFontNames():return
        regular=[os.getenv('GYEOP_PDF_FONT_REGULAR',''),str(ROOT/'resources/fonts/ModularReportKR-Regular.ttf'),str(ROOT/'resources/fonts/NotoSansKR-Regular.ttf'),'C:/Windows/Fonts/malgun.ttf']
        bold=[os.getenv('GYEOP_PDF_FONT_BOLD',''),str(ROOT/'resources/fonts/ModularReportKR-Bold.ttf'),str(ROOT/'resources/fonts/NotoSansKR-Bold.ttf'),'C:/Windows/Fonts/malgunbd.ttf']
        found=[next((Path(p) for p in candidates if p and Path(p).is_file()),None) for candidates in (regular,bold)]
        if not all(found):raise HTTPException(503,'한국어 PDF 글꼴 누락. GYEOP_PDF_FONT_REGULAR/BOLD 설정 필요')
        pdfmetrics.registerFont(TTFont('GyeopKR',str(found[0])))
        pdfmetrics.registerFont(TTFont('GyeopKRBold',str(found[1])))
        pdfmetrics.registerFontFamily('GyeopKR',normal='GyeopKR',bold='GyeopKRBold',italic='GyeopKR',boldItalic='GyeopKRBold')


def cached_site_context(parameters):
    """Exact-coordinate, radius and completed-year cache lookup; never a provider call."""
    query=site_statistics.ContextInput(latitude=parameters.latitude,longitude=parameters.longitude,radius_m=300,year=date.today().year-1)
    empty=site_statistics._empty(query)
    empty.update(mode='cache_only',cache_available=False,message='해당 좌표·연도의 유효한 저장 통계 없음. 대상지 공개 자료 조회 후 재생성 필요')
    path=site_statistics.CACHE_PATH
    if not path.is_file():return empty
    try:
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3) as db:
            row=db.execute('SELECT data FROM context_cache WHERE key=? AND expires>?',(site_statistics._fingerprint(query),time.time())).fetchone()
        if not row:return empty
        cached=json.loads(row[0])
        if cached.get('pending') or cached.get('input')!=query.model_dump() or cached.get('input_fingerprint')!=empty['input_fingerprint']:
            return empty
        cached.update(mode='cache_only',cache_available=True,cached=True,external_api_calls=0)
        return cached
    except (OSError,sqlite3.Error,ValueError,TypeError,AttributeError):
        empty['message']='저장 통계 읽기 실패. 외부 조회 없이 보고서 생성'
        return empty


def compute_fem_for_report(req):
    if req.fem_input is not None and req.kind in ('fem','verification','combined'):
        # Same bounded solver gate as the simulation endpoint, one solve per PDF.
        # No client-computed result or arbitrary mesh is accepted.
        if not frame_analysis.GATE.acquire(blocking=False):
            raise HTTPException(503,'구조 해석 실행 중 · 잠시 후 보고서 재요청',headers={'Retry-After':'3'})
        try:return frame_analysis.solve_frame(req.fem_input)
        finally:frame_analysis.GATE.release()
    return None


def checked_cfd_result(req):
    if req.cfd_result_id is None or req.kind not in ('verification','combined'):
        return None
    from .cfd import result_path, CFDInput
    result=json.loads(result_path(str(req.cfd_result_id)).read_text(encoding='utf8'))
    stored=CFDInput.model_validate(result['input'])
    if stored.parameters.model_dump()!=req.parameters.model_dump():
        raise HTTPException(409,'현재 조건과 유동 해석 조건 불일치. 재해석 필요')
    return result


def checked_mesh_solar_result(req):
    if req.mesh_solar_result_id is None or req.kind not in ('verification','combined'):
        return None
    from .mesh_solar import poll
    row=poll(req.mesh_solar_result_id)
    result=row.get('result')
    if row['status']!='succeeded' or not result:
        raise HTTPException(409,'완료된 창면 일사 결과 필요')
    if DesignInput.model_validate(result['parameters'])!=req.parameters:
        raise HTTPException(409,'현재 조건과 창면 일사 조건 불일치. 재계산 필요')
    if req.revision_id is None or result['revision_id']!=str(req.revision_id):
        raise HTTPException(409,'모델 리비전과 창면 일사 결과 불일치')
    return result


def checked_render_result(req):
    if req.render_job_id is None or req.kind not in ('design','verification','combined'):
        return None
    from . import render_jobs
    row=render_jobs.poll(req.render_job_id)
    result=row.get('result')
    if row['status']!='succeeded' or not result:
        raise HTTPException(409,'완료된 렌더 결과 필요')
    if DesignInput.model_validate(result['parameters'])!=req.parameters or result['revision_id']!=str(req.revision_id):
        raise HTTPException(409,'현재 설계와 렌더 조건 불일치. 재생성 필요')
    return {**result,'image_path':str(render_jobs.JOBS/str(req.render_job_id)/'render.png')}


def compute_report(req,artifact_root=None):
    source=Path(artifact_root) if artifact_root is not None else ROOT
    p=req.parameters
    if req.kind=='fem':
        return {'request':req.model_dump(mode='json'),'parcel':None,'metrics':None,'cost':None,'revision':None,'quality':None,'weather_distance_km':None,'external_api_calls':0,'condensation':None,'environmental_screening':None,'site_context':None,'fem':compute_fem_for_report(req)}
    cfd=checked_cfd_result(req)
    mesh_solar=checked_mesh_solar_result(req)
    rendered=checked_render_result(req)
    if req.kind=='design' and req.revision_id is None:
        raise HTTPException(409,'현재 조건의 모델 생성 후 설계안 PDF 저장 가능')
    context=req.parcel_context or ParcelContext()
    inputs={k:getattr(p,k) for k in ('latitude','longitude','site_width_m','site_depth_m','setback_m','layout','azimuth_deg','projection_m')}
    try:parcel=analyse_parcel(ParcelInput(**inputs,**context.model_dump()))
    except ValueError as exc:raise HTTPException(422,str(exc))
    revision=None;quality=None
    if req.revision_id:
        folder=source/'data/revisions'/str(req.revision_id)
        path=folder/'result.json'
        if not path.is_file():raise HTTPException(404,'검증 리비전 없음')
        revision=json.loads(path.read_text(encoding='utf8'))
        if revision.get('status')!='succeeded':raise HTTPException(409,'완료된 모델 검증 결과 필요')
        if DesignInput.model_validate(revision['parameters']).model_dump()!=p.model_dump():
            raise HTTPException(409,'현재 조건과 모델 검증 조건 불일치. 모델 재생성 필요')
        qpath=folder/'model-quality.json'
        if qpath.is_file():
            quality=json.loads(qpath.read_text(encoding='utf8'))
            if quality.get('parameters') and DesignInput.model_validate(quality['parameters']).model_dump()!=p.model_dump():
                raise HTTPException(409,'모델 품질 기록과 현재 설계 조건 불일치')
    metrics=hourly(vector(p),True)
    cost=estimate(CostInput(parameters=p,rates=req.rates,revision_id=str(req.revision_id) if req.revision_id else None),artifact_root=source)
    cost['evaluation']['site_clearance']='screened' if parcel['fits'] else 'fail'
    cost['evaluation']['site_clearance_basis']='parcel_geometry'
    condensation=None
    if req.telemetry:
        from .engine import assess_telemetry
        reading={**req.telemetry.model_dump(),'measured_at':datetime.now(timezone.utc)}
        condensation={**assess_telemetry(reading),'input':req.telemetry.model_dump(),'source':'manual','time_basis':'보고서 요청 시점의 수동 입력'}
    from pyproj import Geod
    meta=weather()['meta'];_,_,distance=Geod(ellps='WGS84').inv(p.longitude,p.latitude,meta['longitude'],meta['latitude'])
    environmental_screening=analyse_environment(EnvironmentInput(parameters=p,conditions=req.environment_conditions)) if req.environment_conditions is not None else None
    site_context=load_context(req.site_evidence,p,source) if req.site_evidence else cached_site_context(p)
    site_report=checked_site_report(req.site_report_id,p,source,req.site_report_sha256)
    fem=compute_fem_for_report(req)
    return {'request':req.model_dump(mode='json'),'parcel':parcel,'metrics':metrics,'cost':cost,'revision':revision,'quality':quality,'weather_distance_km':round(distance/1000,1),'external_api_calls':0,'condensation':condensation,'environmental_screening':environmental_screening,'site_context':site_context,'site_report':site_report,'fem':fem,'cfd':cfd,'mesh_solar':mesh_solar,'rendered':rendered}


class ParcelDrawing(Flowable):
    def __init__(self,parcel,width=WIDTH,height=252):
        super().__init__();self.width=width;self.height=height;self.parcel=parcel
    def draw(self):
        c=self.canv;c.setFillColor(colors.white);c.setStrokeColor(LINE);c.roundRect(0,0,self.width,self.height,4,fill=1,stroke=1)
        xmin,ymin,xmax,ymax=self.parcel['bounds_m']
        def points(g):
            if g['type']=='Polygon':return [p for ring in g.get('coordinates',[]) for p in ring]
            if g['type']=='MultiPolygon':return [p for poly in g.get('coordinates',[]) for ring in poly for p in ring]
            return []
        coords=[p for g in self.parcel['geometry'].values() for p in points(g)]
        if coords:
            xmin=min(xmin,min(p[0] for p in coords));xmax=max(xmax,max(p[0] for p in coords));ymin=min(ymin,min(p[1] for p in coords));ymax=max(ymax,max(p[1] for p in coords))
        scale=min((self.width-84)/max(xmax-xmin,1),(self.height-65)/max(ymax-ymin,1));cx=self.width/2;cy=self.height/2+9
        def xy(x,y):return cx+(x-(xmin+xmax)/2)*scale,cy+(y-(ymin+ymax)/2)*scale
        def shape(g,fill,stroke,dash=False):
            if g['type']=='GeometryCollection':
                for child in g.get('geometries',[]):shape(child,fill,stroke,dash)
                return
            polygons=[g.get('coordinates',[])] if g['type']=='Polygon' else g.get('coordinates',[]) if g['type']=='MultiPolygon' else []
            c.setLineWidth(.8);c.setStrokeColor(stroke);c.setFillColor(fill or colors.white);c.setDash(3,2) if dash else c.setDash()
            for polygon in polygons:
                path=c.beginPath()
                for ring in polygon:
                    if not ring:continue
                    path.moveTo(*xy(*ring[0]))
                    for p in ring[1:]:path.lineTo(*xy(*p))
                    path.close()
                c.drawPath(path,fill=bool(fill),stroke=1,fillMode=0)
        g=self.parcel['geometry'];shape(g['boundary'],colors.HexColor('#f0f2f3'),INK);shape(g['usable'],colors.HexColor('#e3eae7'),colors.HexColor('#8aa499'),True);shape(g['floor'],colors.HexColor('#6f838c'),INK);shape(g['envelope'],None,ACCENT);shape(g['conflict'],colors.HexColor('#ebc2b5'),ACCENT)
        c.setDash();c.setFont('GyeopKR',8);c.setFillColor(MUTED)
        c.drawString(14,14,'경계 / 가용 영역 / 모듈 / 돌출부 / 충돌 영역');c.drawRightString(self.width-14,14,'건물 원점 기준 · m')
        c.setStrokeColor(INK);c.line(self.width-24,self.height-45,self.width-24,self.height-20);c.line(self.width-24,self.height-20,self.width-28,self.height-28);c.line(self.width-24,self.height-20,self.width-20,self.height-28);c.drawCentredString(self.width-24,self.height-14,'N')
        span=max(xmax-xmin,ymax-ymin);power=10**math.floor(math.log10(max(span/5,.1)));bar=power
        if bar*5<span/3:bar*=5
        elif bar*2<span/3:bar*=2
        xx,yy=14,35;c.line(xx,yy,xx+bar*scale,yy);c.line(xx,yy-3,xx,yy+3);c.line(xx+bar*scale,yy-3,xx+bar*scale,yy+3);c.drawString(xx,yy+5,f'{bar:g} m')


class MonthlyChart(Flowable):
    def __init__(self,values):super().__init__();self.values=values;self.width=WIDTH;self.height=158
    def draw(self):
        c=self.canv;left=38;bottom=25;plot_h=106;plot_w=self.width-left-12;peak=max(max(self.values),1)
        c.setFont('GyeopKR',7.5);c.setLineWidth(.4)
        for j in range(4):
            y=bottom+j*plot_h/3;c.setStrokeColor(LINE);c.line(left,y,self.width-12,y);c.setFillColor(MUTED);c.drawRightString(left-7,y-2,f'{peak*j/3:.0f}')
        for i,value in enumerate(self.values):
            x=left+i*plot_w/12+5;w=plot_w/12-11;c.setFillColor(ACCENT if value==max(self.values) else colors.HexColor('#9aaab0'));c.rect(x,bottom,w,plot_h*value/peak,fill=1,stroke=0);c.setFillColor(MUTED);c.drawCentredString(x+w/2,10,f'{i+1}월')
        c.drawString(0,self.height-6,'kWh')


class FrameDrawing(Flowable):
    """Vector undeformed/deformed centre-lines from the actual FE solution."""
    def __init__(self,result,width=WIDTH,height=252):
        super().__init__();self.result=result;self.width=width;self.height=height
    def draw(self):
        result=self.result;c=self.canv;nodes={n['id']:n for n in result['nodes']}
        max_u=max((math.sqrt(sum(v*v for v in s['displacement_m'])) for m in result['members'] for s in m.get('samples',[])),default=0)
        factor=min(250,max(1,.55/max_u)) if max_u else 1
        def project(p):return (.82*p[0]-.55*p[1],.32*p[0]+.38*p[1]+.94*p[2])
        def warped(s):return [p+factor*u for p,u in zip(s['position_m'],s['displacement_m'])]
        pts=[project(n['position_m']) for n in nodes.values()]
        pts += [project(warped(s)) for m in result['members'] for s in m.get('samples',[])]
        xmin=min(p[0] for p in pts);xmax=max(p[0] for p in pts);ymin=min(p[1] for p in pts);ymax=max(p[1] for p in pts)
        scale=min((self.width-52)/max(xmax-xmin,1),(self.height-70)/max(ymax-ymin,1))
        def xy(p):
            x,y=project(p);return self.width/2+(x-(xmin+xmax)/2)*scale,38+(y-ymin)*scale
        c.setFillColor(colors.white);c.setStrokeColor(LINE);c.roundRect(0,0,self.width,self.height,4,fill=1,stroke=1)
        c.setFillColor(INK);c.setFont('GyeopKRBold',9);c.drawString(12,self.height-19,f'주 골조 변형도 / 변위 확대 {factor:.0f}배' if result.get('summary') else '초기 골조 / 해석 결과 미산정')
        c.setLineWidth(.65);c.setStrokeColor(colors.HexColor('#b9c3c8'));c.setDash(2,2)
        for m in result['members']:
            c.line(*xy(nodes[m['i']]['position_m']),*xy(nodes[m['j']]['position_m']))
        c.setDash();peak=(result.get('summary') or {}).get('max_normal_stress_upper_mpa',0)
        for m in result['members']:
            ratio=min(1,m.get('normal_stress_upper_mpa',0)/max(peak,1e-12));c.setStrokeColor(colors.Color(.22+.48*ratio,.43-.17*ratio,.51-.28*ratio));c.setLineWidth(1.45)
            samples=m.get('samples',[])
            for a,b in zip(samples,samples[1:]):c.line(*xy(warped(a)),*xy(warped(b)))
        c.setFillColor(INK)
        for node in nodes.values():
            if any(node['support_dofs']):
                x,y=xy(node['position_m']);path=c.beginPath();path.moveTo(x,y);path.lineTo(x-2.6,y-4);path.lineTo(x+2.6,y-4);path.close();c.drawPath(path,fill=1,stroke=0)
        c.setFont('GyeopKR',7);c.setFillColor(MUTED);c.drawString(12,14,'점선: 초기 골조 / 실선: 변형 / 색상: 부재 정상응력 상한')
        c.drawRightString(self.width-12,14,f'0 - {peak:.1f} MPa' if result.get('summary') else '결과 미산정')


def render_pdf(data):
    register_fonts();req=data['request'];p=req['parameters'];geo=data['parcel'];m=data['metrics'];cost=data['cost'];quality=data['quality'];revision=data['revision']
    styles={
        'title':ParagraphStyle('title',fontName='GyeopKRBold',fontSize=24,leading=32,textColor=INK,spaceAfter=12,wordWrap='CJK'),
        'section':ParagraphStyle('section',fontName='GyeopKRBold',fontSize=15,leading=21,textColor=INK,spaceAfter=11,wordWrap='CJK',keepWithNext=True),
        'body':ParagraphStyle('body',fontName='GyeopKR',fontSize=9.2,leading=15,textColor=INK,spaceAfter=8,wordWrap='CJK'),
        'small':ParagraphStyle('small',fontName='GyeopKR',fontSize=7.5,leading=12,textColor=MUTED,spaceAfter=5,wordWrap='CJK'),
        'cell':ParagraphStyle('cell',fontName='GyeopKR',fontSize=8.2,leading=12.5,textColor=INK,wordWrap='CJK'),
        'head':ParagraphStyle('head',fontName='GyeopKRBold',fontSize=8.2,leading=12.5,textColor=INK,wordWrap='CJK'),
        'environment_cell':ParagraphStyle('environment_cell',fontName='GyeopKR',fontSize=9,leading=13,textColor=INK,wordWrap='CJK'),
        'environment_head':ParagraphStyle('environment_head',fontName='GyeopKRBold',fontSize=9,leading=13,textColor=INK,wordWrap='CJK'),
    }
    def para(text,style='body'):return Paragraph(escape(str(text)).replace('\n','<br/>'),styles[style])
    def table(rows,widths=None,header=True,compact=False,environment=False):
        prefix='environment_' if environment else ''
        cells=[[para(v,prefix+('head' if i==0 and header else 'cell')) for v in row] for i,row in enumerate(rows)]
        t=Table(cells,colWidths=widths or [WIDTH/len(rows[0])]*len(rows[0]),repeatRows=1 if header else 0,hAlign='LEFT')
        commands=[('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),9),('RIGHTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),5 if compact else 8),('BOTTOMPADDING',(0,0),(-1,-1),5 if compact else 8),('LINEBELOW',(0,0),(-1,-1),.4,LINE)]
        if header:commands.append(('BACKGROUND',(0,0),(-1,0),PALE))
        t.setStyle(TableStyle(commands));return t
    def heading(number,title,subtitle):return [para(f'{number}  {title}','section'),para(subtitle,'small'),Spacer(1,6)]
    def kv(rows):return table(rows,[145,WIDTH-145],False)
    pages=[]
    def fem_pages(number):
        result=data['fem'];f=result['input'];s=result['section'];summary=result.get('summary');eq=result.get('equilibrium');solver=result['solver']
        status={'succeeded':'계산 완료','failed':'계산 실패','equilibrium_failed':'평형 오차 초과'}.get(solver['status'],solver['status'])
        first=heading(number,'3D 프레임 유한요소 해석','PyNite 선형탄성 해석 / 사용자 입력 하중과 이상화 주 골조의 수치 해')
        if req['kind']=='fem':first.insert(0,para(req['project_name'],'title'))
        first += [para(f"{status} · {solver['name']} {solver['version']} · {len(result['nodes'])}절점 / {len(result['members'])}부재",'body'),FrameDrawing(result),Spacer(1,12)]
        if summary:
            first += [table([['최대 변위¹ / mm','정상응력 상한 / MPa','입력 항복강도 대비'],[f"{summary['max_sampled_displacement_mm']:.3f}",f"{summary['max_normal_stress_upper_mpa']:.2f}",f"{summary['max_normal_stress_yield_ratio']:.3f}"]],compact=True,environment=True),Spacer(1,7),
                      para('¹ 부재별 13개 위치의 변위 최댓값. 응력은 연속 부재력 극값의 보수적 조합 상한. 전단·비틀림 복합응력 미포함.','small'),Spacer(1,7)]
        else:first += [para('해석 결과 미산정. 구속조건·부재 강성·불안정 확인 필요.','body')]
        if eq:
            rows=[['전역축','외력 합계 / kN','반력 합계 / kN'],*[[axis,f"{load/1000:,.3f}",f"{reaction/1000:,.3f}"] for axis,load,reaction in zip('XYZ',eq['applied_force_n'],eq['reaction_force_n'])]]
            first += [table(rows,[83,(WIDTH-83)/2,(WIDTH-83)/2],compact=True),Spacer(1,7),para(f"힘·모멘트 정규화 평형 잔차 {eq['relative_error']:.2e} / 허용 1e-6 / "+('수치 평형 충족' if eq['passed'] else '평형 검토 필요'),'small')]
            force_moment=' / '.join(f'{v/1000:,.3f}' for v in eq['applied_moment_nm']);reaction_moment=' / '.join(f'{v/1000:,.3f}' for v in eq['reaction_moment_nm'])
            first += [para(f'전역 원점 기준 합성 모멘트 [Mx / My / Mz], kN·m\n외력 {force_moment} / 지점 {reaction_moment}','small')]
        for warning in result['warnings'][:3]:first.append(para('주의: '+warning,'small'))
        first += [para('외피 패널·경사 리브·접합부·기초 내력은 해석 범위 밖. 계산 성공이 구조 안전 승인을 의미하지 않음.','small')]
        second=heading(f'{int(number)+1:02d}','구조 해석 조건과 범위','재현 가능한 하중·단면·지지 조건 및 해석 가정')
        second += [kv([
            ['구성 / 지지',('2동 / 1층' if f['layout']=='two' else '하부 4동 + 상부 4동 / 2층')+' / '+('기초 완전 고정' if f['support']=='fixed' else '기초 회전 자유')],
            ['각형강관 / 재료',f"{f['section_width_mm']:g} × {f['section_depth_mm']:g} × {f['thickness_mm']:g} mm / E {f['elastic_modulus_gpa']:g} GPa / ν {f['poisson_ratio']:g}"],
            ['항복강도 / 밀도',f"{f['yield_strength_mpa']:g} MPa / {f['density_kg_m3']:g} kg/m³"],
            ['지붕 고정 / 활 / 적설',f"{f['roof_dead_kpa']:g} / {f['roof_live_kpa']:g} / {f.get('roof_snow_kpa',0):g} kPa"],
            ['바닥 고정 / 활하중',f"{f['floor_dead_kpa']:g} / {f['floor_live_kpa']:g} kPa"],
            ['횡방향 등가 면압',f"{f['lateral_pressure_kpa']:g} kPa / 전역 XY 힘 방향 {f['lateral_direction_deg']:g}°"],
            ['부재 자중', '포함 / A × 밀도 × 9.80665' if f['include_self_weight'] else '미포함'],
            ['단면 상수',f"A {s['area_m2']:.6g} m² / Iy {s['iy_m4']:.6g} m⁴ / Iz {s['iz_m4']:.6g} m⁴"],
        ]),Spacer(1,13),para('모델과 하중 전달','section')]
        for assumption in result['assumptions'][:5]:second.append(para(assumption,'small'))
        second += [Spacer(1,7),para('미포함 검토','section')]
        for assumption in result['assumptions'][5:]:second.append(para(assumption,'small'))
        second += [Spacer(1,8),para('재현 기록','section'),para('모델 '+result['model_version']+' / 입력 SHA-256 '+result['input_fingerprint'],'small'),
                   para('좌표 X 동쪽·Y 북쪽·Z 높이, 길이 m·힘 N·모멘트 N·m·회전 rad. 동일 요청에서 서버 재계산한 결과만 수록.','small'),
                   Paragraph('<link href="https://pynite.readthedocs.io/en/latest/FEModel3D.html" color="#315ee8">해석 엔진: PyNite FEModel3D 공식 문서</link>',styles['small'])]
        evidence=f.get('scenario_provenance')
        if not evidence:return [first,second]
        from .environment_loads import LoadcaseInput, preview as loadcase_preview
        scenario=loadcase_preview(LoadcaseInput(**{k:v for k,v in evidence.items() if k not in {'version','input_fingerprint'}}))
        c=scenario['conditions'];m=scenario['metrics'];patch=scenario['fem_patch']
        third=heading(f'{int(number)+2:02d}','환경 조건의 구조 하중 적용','사용자가 확인한 가정과 서버 재계산값. 법정 설계하중 승인 아님')
        third += [kv([
            ['적용 역할',' / '.join(label for key,label in [('roof_snow_kpa','적설 수직하중'),('lateral_pressure_kpa','등가 횡하중')] if key in patch)],
            ['적설 깊이 / 밀도',f"{c['snow_depth_cm']:g} cm / {c['snow_density_kg_m3']:g} kg/m³"],
            ['지붕 수평투영 기준',f"중량 {m['snow_mass_kg_m2']:g} kg/m² / 수직 면하중 {m['snow_pressure_kpa']:.6g} kPa"+(' / 적용' if 'roof_snow_kpa' in patch else ' / 미적용')],
            ['풍속 / 불어오는 방향',f"{c['wind_speed_m_s']:g} m/s / 북쪽 기준 시계방향 {c['wind_from_deg']:g}°"],
            ['동압 / 사용자 등가 계수',f"{m['wind_dynamic_pressure_pa']:g} Pa / "+('미지정' if evidence['equivalent_wind_coefficient'] is None else f"{evidence['equivalent_wind_coefficient']:g}")],
            ['등가 횡압 / 힘 방향',('미적용' if 'lateral_pressure_kpa' not in patch else f"{patch['lateral_pressure_kpa']:.6g} kPa / 동쪽 +X 기준 반시계 {patch['lateral_direction_deg']:g}°")],
            ['동시 하중 합산','기존 고정·활하중 보존 + 적설 + 횡하중 / 각 계수 1.0'],
        ]),Spacer(1,10),para('계산과 미포함 범위','section'),
            para('p_snow = 밀도 × 깊이(m) × 9.80665 / 1000 kPa\nq = 0.5 × 1.2 × 풍속² Pa / p_eq = 사용자 계수 × q / 1000 kPa\n힘 방향 = (270 - 불어오는 풍향) mod 360','small')]
        third += [para(item,'small') for item in scenario['limitations']]
        third += [Spacer(1,6),para('적용 시나리오 SHA-256 '+scenario['input_fingerprint'],'small'),
                  para('지문은 입력·계산의 일치 확인용. 사용자 적설·계수 가정의 현장 정확성 인증 아님. 보고서 환경 조건과 일치 여부를 서버에서 확인한 적용 조건.','small')]
        for source in scenario['sources']:
            third.append(Paragraph(f'<link href="{escape(source["url"])}" color="#315ee8">{escape(source["title"])}</link>',styles['small']))
        return [first,second,third]
    def context_page(number):
        context=data['site_context'];climate=context['climate'];surroundings=context['surroundings'];query=context['input']
        annual=climate.get('annual') or {};counts=surroundings.get('counts') or {};expected=climate.get('coverage',{}).get('expected_days',365)
        def value(v,decimals=1):return '미수신' if v is None else f'{v:,.{decimals}f}'
        page=heading(number,'대상지 기상·주변 현황','연결된 원본 자료 보존. 보고서 생성 시 외부 조회 없음' if context.get('evidence') else '고정 근거 미연결 · 출력 시점의 유효 캐시 참고. 저장 당시 자료와 다를 수 있음')
        page += [para(f"대상 {query['latitude']:.6f}, {query['longitude']:.6f} / 반경 {query['radius_m']} m / 기상 {query['year']}년"),
                 para('ERA5 재분석 격자 자료 · 현장 실측 아님. 연간 설계 성능에 사용하는 대전 TMY와 별도.','environment_cell'),Spacer(1,9)]
        if not context.get('cache_available'):page += [para(context['message'],'body')]
        annual_rows=[['연평균 기온','연 강수량','연 강설량','최대 일풍속'],
                     [value(annual.get('temperature_mean_c'))+' °C',value(annual.get('precipitation_mm'))+' mm',value(annual.get('snowfall_cm'))+' cm',value(annual.get('wind_max_ms'))+' m/s']]
        page += [table(annual_rows,compact=True,environment=True),Spacer(1,7)]
        valid=annual.get('valid_days',{})
        page += [para('유효 일수 / '+str(expected)+'일: '+ ' · '.join(f'{label} {valid.get(key,0)}' for key,label in [('temperature_mean_c','기온'),('precipitation_mm','강수'),('snowfall_cm','강설'),('wind_max_ms','바람')]),'environment_cell'),Spacer(1,10)]
        monthly=climate.get('monthly',[])
        if monthly:
            page += [table([['월','평균 기온 / °C','강수량 / mm','강설량 / cm','최대 일풍속 / m/s']]+[
                [str(row['month']),value(row.get('temperature_mean_c')),value(row.get('precipitation_mm')),value(row.get('snowfall_cm')),value(row.get('wind_max_ms'))] for row in monthly[:12]
            ],[35,112,112,112,WIDTH-371],compact=True,environment=True),Spacer(1,12)]
        else:page += [para('월별 기상 통계 미수신','environment_cell'),Spacer(1,12)]
        page += [para('주변 등록 객체','section'),table([['건물 객체','도로 구간 객체','녹지 객체','수계 객체'],
                 [value(counts.get(key),0) for key in ('buildings','road_segments','green_features','water_features')]],compact=True,environment=True),Spacer(1,7)]
        elevation=context.get('elevation',{}).get('elevation_m');snapshot=(surroundings.get('period') or {}).get('osm_snapshot')
        page += [para(f"기상 보정용 지형 고도 {value(elevation)} m / OSM 자료 시점 {display_kst(snapshot)}",'environment_cell'),
                 para('등록 객체 수이며 건물·도로 전수 조사 아님. 도로 구간 수의 도로 개수 해석 불가. 녹지·수계 면적, 높이·음영·침수 위험 미산정.','environment_cell'),Spacer(1,10)]
        links=' · '.join(f'<link href="{escape(item["url"],quote=True)}" color="#315ee8">{escape(item["name"])}</link>' for item in (climate['source'],surroundings['source']))
        page += [Paragraph('출처: '+links,styles['environment_cell']),
                 para(climate['source']['attribution']+' / '+surroundings['source']['attribution'],'environment_cell'),
                 para('미확인: '+' · '.join(context.get('unknown',[])),'environment_cell')]
        if context.get('evidence'):
            page += [para('자료 조회 시점: 기상 '+display_kst(climate.get('fetched_at'))+' / 주변 현황 '+display_kst(surroundings.get('fetched_at')),'environment_cell'),para('원본 '+context['evidence']['id']+' / SHA-256 '+context['evidence']['sha256'],'environment_cell'),para(context['evidence_scope'],'environment_cell')]
        return page
    def environment_page(number):
        env=data['environmental_screening'];c=env['conditions'];em=env['metrics']
        season={'summer':'여름','winter':'겨울','shoulder':'중간기'}[c['season']]
        page=heading(number,'환경 조건 시나리오','입력한 한 시점의 조건별 계산. 연간 8,760시간 열수지와 별도 산정')
        page += [para(f"{season} / 외기 {c['outdoor_c']:g}℃ · {c['outdoor_rh']:g}%RH / 실내 {c['indoor_c']:g}℃ · {c['indoor_rh']:g}%RH"),
                 para(f"바람 {c['wind_speed_m_s']:g} m/s · 풍향 {c['wind_from_deg']:g}° / 강우 {c['rain_mm_h']:g} mm/h / 적설 {c['snow_depth_cm']:g} cm · 밀도 {c['snow_density_kg_m3']:g} kg/m³\n지붕 경사 {c['roof_slope_deg']:g}° · 외피 개구율 {c['porosity_pct']:g}%: 현재 모델 기준 / 통기층 {c['cavity_mm']:g} mm",'environment_cell'),Spacer(1,10)]
        metrics=[['항목','계산값','항목','계산값'],
                 ['실내 이슬점',f"{em['indoor_dewpoint_c']:.2f}℃",'추정 벽 표면',f"{em['wall_surface_c']:.2f}℃"],
                 ['이슬점 여유',f"{em['condensation_margin_c']:.2f}℃",'필요 풍량¹',f"{em['air_flow_m3_h']:,.1f} m³/h"],
                 ['열회수 후 현열',f"{em['sensible_ventilation_w']:,.1f} W",'참고 동압',f"{em['dynamic_pressure_pa']:,.1f} Pa"],
                 ['적설 중량 / 압력',f"{em['snow_mass_kg_m2']:g} kg/m²\n{em['snow_pressure_kpa']:.4f} kPa",'지붕 집수량',f"{em['rain_flow_l_min']:,.1f} L/min"]]
        page += [table(metrics,[129,115,129,WIDTH-373],compact=True,environment=True),Spacer(1,8),
                 para(f"¹ 입력 환기량 {c['ventilation_l_s_person']:g} L/s·인 × {em['occupants']:g}명. 법정 필요량 판정 제외.",'environment_cell'),Spacer(1,12)]
        states={'attention':'주의','review':'추가 검토','screened':'간이 검토','calculated':'계산 완료','reference':'참고값','not_active':'미발생 조건','not_assessed':'미산정'}
        rows=[['검토 항목','상태','산정 범위']]+[[r['title'],states.get(r['status'],r['status']),r['detail']] for r in env['checks']]
        source_names={'dewpoint':'MetPy 이슬점','ventilation':'DOE 열수지','wind':'NASA 동압','snow':'NOAA 적설','rain':'USGS 강수','surface':'평면벽 열류 연구'}
        source_links=' · '.join(f'<link href="{escape(s["url"],quote=True)}" color="#315ee8">{escape(source_names[s["id"]])}</link>' for s in env['sources'])
        page += [table(rows,[112,68,WIDTH-180],compact=True,environment=True),Spacer(1,11),
                 para('계산식과 적용 범위','section'),
                 para('이슬점: Magnus형 근사 / 표면온도: 실내온도 - U × 0.13 × 실내외 온도차\n현열: 1.2 × 1006 × 풍량(m³/s) × |온도차| × (1 - 효율) / 동압: 1.2 × 풍속² ÷ 2\n적설 압력(kPa): 밀도 × 깊이(m) × 9.80665 ÷ 1000 / 집수량: 면적 × 강우량 ÷ 60','environment_cell'),Spacer(1,7),
                 Paragraph('근거: '+source_links,styles['environment_cell']),Spacer(1,5),
                 para('단일 평면벽·정상상태 가정. 열교·CFD·법정 적설하중·배수 상세 미검증. 구조 내력과 장기 결로 방지의 보증 제외.','environment_cell')]
        return page
    if req['kind'] in ('analysis','combined'):
        page=[para(req['project_name'],'title'),para('종합 설계 검토서' if req['kind']=='combined' else '부지·환경 분석 보고서'),para('입력 경계와 설계 조건에 따른 계산 결과. 현장 측량·구조 안전·인허가 확정 자료 제외.','small'),Spacer(1,12)]
        page+=heading('01','부지와 배치','외부 지도·DEM 조회 없이 입력 경계의 미터 좌표 변환 및 배치 재계산')
        page += [ParcelDrawing(geo),Spacer(1,12),kv([
            ['경계 출처',geo['source']],['좌표 기준',f"EPSG:4326 / 중심 {geo['origin']['latitude']:.6f}, {geo['origin']['longitude']:.6f}"],['필지 / 가용 면적',f"{geo['area_m2']:,.2f} / {geo['usable_area_m2']:,.2f} m²"],['배치 결과','이격 조건 내 수용' if geo['fits'] else f"충돌 면적 {geo['conflict_area_m2']:,.3f} m²"],['입력 이격 / 실제 최소 경계 거리',f"{p['setback_m']:.2f} / {geo['minimum_boundary_clearance_m']:.3f} m"],['위치 이동',f"동 {geo['parameters']['east_m']:.2f} m / 북 {geo['parameters']['north_m']:.2f} m"]
        ]),Spacer(1,9),para('도면은 실제 입력 벡터 경계·내부 제외 영역·돌출부의 계산 형상. 경계 출처의 측량 정확도 및 법정 이격거리 적합성 미검증.','small')]
        pages.append(page)
        if data.get('site_report'):
            site=data['site_report'];dem=site['dem'];available=dem.get('status')=='available'
            dempage=heading(f'{len(pages)+1:02d}','부지 지형 근거','좌표가 일치하는 서버 보관 보고서 · 현재 배치 검토는 앞 페이지에서 재계산')
            dempage += [kv([['부지 보고서',site['id']],['조회 좌표',f"{site['latitude']:.6f}, {site['longitude']:.6f}"],['기록 시점',display_kst(site['created_at'])],['고도',f"{dem.get('elevation_m')} m" if available else '미수신'],['주변 180 m 지역 경사',f"{dem.get('regional_slope_deg')}°" if available else '미수신'],['하지 / 동지 남중고도',f"{site['summer_noon_altitude']}° / {site['winter_noon_altitude']}°"]]),Spacer(1,14)]
            if available:
                dempage += [table([['위도','경도','고도 / m']]+[[f"{s['latitude']:.6f}",f"{s['longitude']:.6f}",str(s['elevation_m'])] for s in dem.get('samples',[])[:5]],compact=True),Spacer(1,12)]
            dempage += [para('자료: '+dem.get('source','출처 미확인'),'small'),para('90 m DEM의 지역 경사. 모듈 부지 내부 경사·기초 높이 결정 불가. 원본의 이전 직사각형 배치 판정은 재사용하지 않음.','small'),para('SHA-256 '+site['evidence_sha256'],'small')]
            pages.append(dempage)
        if data.get('site_context'):pages.append(context_page(f'{len(pages)+1:02d}'))
        if data.get('environmental_screening'):pages.append(environment_page(f'{len(pages)+1:02d}'))
        page=heading(f'{len(pages)+1:02d}','환경 성능','기본형 기준 기상년 8,760시간 열수지 · 선택 지붕·외피 형식 미반영')
        page += [table([['연간 냉난방 전력','여름 차폐','겨울 직달일사 유입'],[f"{m['annual_hvac_kwh']:,} kWh",f"{m['summer_shade_pct']:.1f}%",f"{m['winter_admission_pct']:.1f}%"]]),Spacer(1,16),MonthlyChart(m['monthly_kwh']),Spacer(1,12),kv([
            ['구성 / 계획 연면적','2동 결합 / 72 m²' if p['layout']=='two' else '하부 4동·상부 4동 / 288 m²'],['방위각 / 재실 인원',f"{p['azimuth_deg']:.1f}° / 교실당 {p['occupants_per_classroom']:.0f}명"],['처마 돌출 / 낙차',f"{p['projection_m']:.3f} / {p['drop_m']:.3f} m"],['벽체 열관류율 / 창 SHGC',f"{p['wall_u']:.3f} W/(m²·K) / {p['window_shgc']:.2f}"],['전열교환 효율',f"{p['erv_efficiency']*100:.1f}%"],['난방 / 냉방 전력',f"{m['heating_kwh']:,} / {m['cooling_kwh']:,} kWh"],['최대 냉방 부하',f"{m['peak_cooling_kw']:.2f} kW"]
        ]),Spacer(1,12),para('계산 근거','section'),para(f"기상: 대전 TMYx 2009-2023 / 입력 위치와 관측점 거리 {data['weather_distance_km']:.1f} km. 엔진 {m['method']}. 월별 값의 반올림에 따른 연간 합계 오차 가능.",'small'),para('단일존 기본형 열수지. 지붕 형식·경사와 외피 방식·개구율의 차이 미반영. 실제 리비전 메시의 일사 검사와 별도 결과. 현장 계측 보정, EnergyPlus 검증, 주변 건물의 3차원 음영 및 CFD 풍환경 계산 미수행. 형상 차폐율과 실제 운전 에너지 절감률의 직접 동일시 불가.','small'),para('기상 원자료: '+m['source'],'small')]
        pages.append(page)
    if req['kind']=='design' or data.get('rendered'):
        page=heading(f'{len(pages)+1:02d}','설계 형상','현재 리비전의 형상과 입력 조건')
        if req['kind']=='design':page.insert(0,para(req['project_name'],'title'))
        rendered=data.get('rendered')
        if rendered:
            picture=Image(rendered['image_path'])
            scale=min(WIDTH/picture.imageWidth,(WIDTH*2/3)/picture.imageHeight)
            picture.drawWidth=picture.imageWidth*scale;picture.drawHeight=picture.imageHeight*scale
            picture.hAlign='CENTER'
            page += [picture,Spacer(1,9)]
            options=rendered['options'];camera={'hero':'전체 투시','facade':'외피 상세','roof':'상부 구조','current':'저장한 웹 시점'}[options['camera']]
            finish={'original':'원본','ivory':'아이보리','silver':'실버','graphite':'흑연색'}[options['skin_finish']]
            page += [para(f"{camera} / {finish} 마감 / Blender Cycles / {options['resolution']} px. 조명·마감은 표현용이며 분석의 재료 물성 변경 미포함.",'small')]
        else:page += [ParcelDrawing(geo,height=220),Spacer(1,9),para('입력 경계와 모델 배치. 설계 화면에서 고화질 렌더 생성 시 이미지 수록.','small')]
        roofs={'stepped':'분절형','mono':'편경사','butterfly':'중앙 집수형','sawtooth':'톱니형'}
        facades={'triangular':'삼각 다공성','vertical_fins':'수직 핀'}
        page += [kv([['모듈 구성','2동 결합' if p['layout']=='two' else '4동 + 4동'],['지붕 / 외피',roofs[p['roof_profile']]+' / '+facades[p['facade_pattern']]],['방위 / 지붕 경사',f"{p['azimuth_deg']:g}° / {p['roof_slope_deg']:g}°"],['차양 돌출 / 낙차',f"{p['projection_m']:g} m / {p['drop_m']:g} m"],['외피 개구율',f"{p['porosity_pct']:g}%"],['모델 리비전',str(req['revision_id'])]]),Spacer(1,10),para('원본 골조 유지 · 접합면 외피 제외 · 외곽 외피 연속. 제작 공차·접합부 상세·정착·시공 승인 별도.','small')]
        pages.append(page)
    def cost_page(number):
        page=heading(number,'비용과 산정 조건','입력 단가와 현재 설계 조건의 재계산. 제조사 견적·확정 공사비 미포함')
        partial=cost.get('estimate_scope')=='partial'
        budget_note='미산정 품목 있음 / 예산 충족 판정 보류' if partial else '예산 미설정' if p['budget_krw'] is None else f"설정 예산 {p['budget_krw']:,.0f} 원 / "+('예산 이내' if cost['total_krw']<=p['budget_krw'] else '예산 초과')
        if partial and cost.get('evaluation',{}).get('budget')=='exceeded' and p['budget_krw'] is not None:
            budget_note=f"현재 산정액만으로 설정 예산 {p['budget_krw']:,.0f} 원 초과 / 미산정 품목·별도 공사비 추가 가능"
        page += [para(f"{'현재 산정액' if partial else '모델 범위 산정액'} {cost['total_krw']:,} 원",'title'),para(budget_note)]
        rows=[['항목','수량','단가(원)','금액(원)']]+[[r['name'],f"{r['quantity']:g} {r['unit']}",f"{r['rate_krw']:,}",f"{r['amount_krw']:,}"] for r in cost['items']]
        page += [table(rows,[180,77,100,WIDTH-357]),Spacer(1,13),table([['직접비','설계비','예비비','부가세'],[f"{cost['subtotal_krw']:,} 원",f"{cost['design_krw']:,} 원",f"{cost['contingency_krw']:,} 원",f"{cost['vat_krw']:,} 원"]],compact=True),Spacer(1,16)]
        if len(cost['items'])>8:page += [PageBreak(),*heading(number,'단가·수량 산정 근거','모델 품목의 산정 범위 및 별도 검토')]
        page.append(para('산정 범위','section'))
        for row in cost['items']:page.append(para(row['name']+': '+row['basis'],'small'))
        if cost.get('unpriced_items'):
            if len(cost['unpriced_items'])>4:page += [PageBreak(),*heading(number,'비용 산정 후속 검토','미산정 항목 및 별도 공사 범위')]
            page += [Spacer(1,12),para('미산정 품목','section'),para('아래 품목은 합계에서 제외. 0원으로 간주하지 않음.','body')]
            pending=[['품목','수량','미산정 사유']]
            for item in cost['unpriced_items']:
                quantity='산출 필요' if item.get('quantity') is None else f"{item['quantity']:,.3f} {item.get('unit','')}"
                pending.append([item['name'],quantity,item.get('reason','단가 미입력')])
            page.append(table(pending,[195,120,WIDTH-315],compact=True))
        page += [Spacer(1,9),para('별도 비용','section'),para(' / '.join(cost['exclusions']),'small'),para(cost['method'],'small')]
        return page
    if req['kind'] in ('analysis','combined'):pages.append(cost_page(f'{len(pages)+1:02d}'))
    if req['kind'] in ('verification','combined'):
        page=heading(f'{len(pages)+1:02d}','검증 결과','검사 완료·실패·미수행 항목 구분. 구조·제작 승인 판정 제외')
        if req['kind']=='verification':page.insert(0,para(req['project_name'],'title'))
        states={'pass':'검사 통과','fail':'검사 실패','review':'검토 필요','not_verified':'미검증'}
        rows=[['검토 항목','상태','판정 근거'],['필지·돌출부·이격거리','검사 통과' if geo['fits'] else '검사 실패',f"경계 충돌 {geo['conflict_area_m2']:.3f} m²"],['연간 열수지','계산 완료',f"{m['hours']:,}시간 / 지붕·외피 형식 미반영"],['모델 리비전','조건 일치' if revision else '미수행',str(req['revision_id']) if revision else '현재 조건의 Blender 모델 생성 필요']]
        if quality:
            rows += [[c['label'],states.get(c['status'],c['status']),c.get('detail','')] for c in quality.get('checks',[])[:8]]
        else:rows.append(['모델 기하·부재 검사','미수행','일치 리비전의 품질 검사 기록 없음'])
        structural_note='주 골조 선형 FEM 별도 수록 / 좌굴·접합·정착·용접 미검토' if data.get('fem') else '설계 하중·재료 강도·정착·용접 계산 미수행'
        rows += [['구조 내력·접합부','미검증',structural_note],['열교·장기 결로·방화','미검증','장기 열습기 해석·법규 검토 미수행'],terrain_verification(data)]
        page += [table(rows,[145,83,WIDTH-228],compact=True),Spacer(1,14)]
        if quality:
            page += [para('모델 검사 기록','section'),para(f"전체 {quality['components']:,}개 / 폐쇄 메쉬 {quality['closed_meshes']:,}개 / 열린 메쉬 {quality['open_meshes']:,}개 / 기하 이슈 {len(quality.get('issues',[])):,}건",'body')]
            issues=quality.get('issues',[])
            for issue in issues[:3]:page.append(para(str(issue.get('name',''))+': '+str(issue.get('message','')),'small'))
            if len(issues)>3:page.append(para(f"추가 {len(issues)-3}건: 리비전 model-quality.json 참조",'small'))
            page.append(para('열린 메쉬의 체적 미산정. 부재 수량은 형상 기준이며 중공 강재·나사산·용접·공차 확정 전. 가정 접합 상세의 구조 인증 미포함.','small'))
        if revision:
            rays=revision.get('solar_by_floor',[])
            if rays:
                page.append(para('실제 메쉬 직달일사 검사','section'));page.append(table([['층','하지 차폐','동지 차폐']]+[[str(r['floor'])+'층',str(r['summer']['blocked_pct'])+'%',str(r['winter']['blocked_pct'])+'%'] for r in rays]))
                page.append(para('전면(-Y) 주 창 6개·하지/동지 태양시 09–15시의 형상 검사. 재질 투명도 미반영. 연간 창면 직달일사와 별도 결과이며 냉난방 절감률로 해석하지 않음.','small'))
        cond=data.get('condensation')
        if cond:
            info=cond['input'];label={'risk':'이슬점 이하','watch':'주의 구간','normal':'이슬점 상회'}.get(cond['status'],'미판정')
            basis={'risk':'표면 수분·누기·제습 상태 점검 필요','watch':'표면온도와 이슬점 차 2℃ 미만. 추세·환기 상태 점검 필요','normal':'입력 지점의 표면온도가 이슬점보다 높은 상태'}.get(cond['status'],'추가 입력 필요')
            page += [Spacer(1,9),para('표면 결로 간이 판정','section'),table([['수동 입력','이슬점 / 표면온도차','판정'],[f"{info['indoor_c']:.1f}℃ / {info['indoor_rh']:.1f}%RH / 표면 {info['surface_c']:.1f}℃",f"{cond['dewpoint_c']:.2f}℃ / {cond['margin_c']:.2f}℃",label]]),para(basis+'. 보고서 요청 시점의 수동 입력값. 센서 실측·장기 열습기 해석 결과 제외.','small')]
        else:page.append(para('표면 결로 간이 판정: 미수행 / 실내 온습도·표면온도 입력 없음','small'))
        page += [Spacer(1,9),para('검토 범위: 입력 경계의 평면 수용성, 간이 열수지, 모델 기록 일치. 안전·결로 방지·시공 가능성의 종합 인증 아님.','small')]
        pages.append(page)
        if req['kind']=='verification':
            if data.get('environmental_screening'):pages.append(environment_page('02'))
            pages.append(cost_page(f'{len(pages)+1:02d}'))
    if data.get('fem') is not None:pages.extend(fem_pages(f'{len(pages)+1:02d}'))
    buffer=BytesIO();stamp=datetime.now(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST');ref=sha256(json.dumps(req,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:10]
    doc=BaseDocTemplate(buffer,pagesize=A4,leftMargin=48,rightMargin=48,topMargin=62,bottomMargin=45,title=req['project_name'],author='GCL modular AI',allowSplitting=1)
    def decorate(c,doc):
        c.saveState();c.setFont('GyeopKRBold',10);c.setFillColor(INK);brand_end=draw_wordmark(c,48,A4[1]-32,10);c.drawString(brand_end+5,A4[1]-32,'/ 분석·검증 보고서');c.setFont('GyeopKR',7);c.setFillColor(MUTED);c.drawRightString(A4[0]-48,A4[1]-31,stamp);c.setStrokeColor(LINE);c.line(48,A4[1]-43,A4[0]-48,A4[1]-43);c.line(48,33,A4[0]-48,33);c.drawString(48,20,f'GCL modular AI · {ref} · 외부 API 호출 0회');c.drawRightString(A4[0]-48,20,f'{doc.page}');c.restoreState()
    doc.addPageTemplates([PageTemplate(id='report',frames=[Frame(48,45,WIDTH,A4[1]-107,leftPadding=0,bottomPadding=0,rightPadding=0,topPadding=0)],onPage=decorate)])
    story=[]
    for index,page in enumerate(pages):
        if index:story.append(PageBreak())
        story.extend(page)
    doc.build(story)
    if data.get('cfd') or data.get('mesh_solar'):
        from pypdf import PdfReader, PdfWriter
        from .cfd_report import render_pdf as render_cfd_pdf
        merged=PdfWriter()
        merged.append(PdfReader(BytesIO(buffer.getvalue())),outline_item='부지·설계·검증')
        if data.get('cfd'):
            merged.append(PdfReader(BytesIO(render_cfd_pdf(data['cfd']))),outline_item='2차원 유동 해석')
        if data.get('mesh_solar'):
            from .mesh_solar_report import render_pdf as render_solar_pdf
            merged.append(PdfReader(BytesIO(render_solar_pdf(data['mesh_solar']))),outline_item='모델 창면 일사')
        merged.add_metadata({'/Title':req['project_name'],'/Author':'GCL modular AI'})
        output=BytesIO();merged.write(output);return output.getvalue()
    return buffer.getvalue()


@router.post('/pdf')
def download_pdf(req:PDFInput):
    data=compute_report(req);pdf=render_pdf(data)
    filename=f'gyeop-{req.kind}-{datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")}.pdf'
    calculations='fem' if req.kind=='fem' else 'parcel,8760h,cost,site-cache'+(',environment' if data.get('environmental_screening') else '')+(',fem' if data.get('fem') else '')
    if data.get('cfd'):calculations+=',cfd-stored-result'
    if data.get('mesh_solar'):calculations+=',mesh-solar-stored-result'
    if data.get('rendered'):calculations+=',revision-render'
    return Response(pdf,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="{filename}"','X-External-API-Calls':'0','X-Report-Calculations':calculations,'Cache-Control':'no-store'})
