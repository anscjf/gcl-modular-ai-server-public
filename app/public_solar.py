"""Public weather and honest browser-computed solar report, without UUID access."""
from html import escape
from io import BytesIO
import math,unicodedata
from typing import Literal
import numpy as np
from fastapi import APIRouter,HTTPException
from fastapi.responses import Response
from pydantic import Field,model_validator,field_validator
from pyproj import Geod
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,PageBreak,Table,TableStyle,Flowable
from .schemas import StrictModel
from .design_ai import DesignInput,weather
from .report_pdf import register_fonts
from .brand import draw_wordmark

router=APIRouter(prefix='/api/public/solar',tags=['Browser model solar'])
METHOD='browser-opaque-bvh-direct-solar-v1';KEYS=('incident_direct_kwh','blocked_direct_kwh','arriving_direct_kwh')
WIDTH=A4[0]-96;BLUE=colors.HexColor('#315ee8');INK=colors.HexColor('#253244');PALE=colors.HexColor('#f3f5f8');LINE=colors.HexColor('#dce2e9')

class WeatherInput(StrictModel):
    latitude:float=Field(ge=33,le=39)
    longitude:float=Field(ge=124,le=132)

def weather_data(req):
    w=weather();meta=w['meta'];az=w['az'];alt=w['alt']
    sun=np.column_stack((np.sin(az)*np.cos(alt),np.cos(az)*np.cos(alt),np.sin(alt)))
    _,_,distance=Geod(ellps='WGS84').inv(req.longitude,req.latitude,meta['longitude'],meta['latitude'])
    return {'sun_vectors':sun.tolist(),'dni':w['df'].dni.to_numpy().tolist(),'months':w['months'].tolist(),
        'weather':{'name':'대전 TMYx 2009-2023','sha256':w['hash'],'latitude':meta['latitude'],'longitude':meta['longitude'],'site_distance_km':round(distance/1000,2),'hours':8760,'solar_position':'pvlib station coordinates, hourly midpoint, apparent elevation','axis':'east,north,up','site_weather':False}}

@router.post('/weather')
def public_weather(req:WeatherInput,response:Response):
    response.headers['Cache-Control']='no-store'
    return weather_data(req)

class Monthly(StrictModel):
    month:int=Field(ge=1,le=12,strict=True)
    incident_direct_kwh:float=Field(ge=0,le=1e9)
    blocked_direct_kwh:float=Field(ge=0,le=1e9)
    arriving_direct_kwh:float=Field(ge=0,le=1e9)
    @model_validator(mode='after')
    def conserved(self):
        if abs(self.incident_direct_kwh-self.blocked_direct_kwh-self.arriving_direct_kwh)>max(1e-6,self.incident_direct_kwh*1e-8):raise ValueError('직달일사 입사·차폐·도달 보존식 불일치')
        return self

class Window(StrictModel):
    id:str=Field(min_length=1,max_length=220)
    area_m2:float=Field(gt=0,le=100)
    normal:tuple[float,float,float]
    center_m:tuple[float,float,float]
    monthly:list[Monthly]=Field(min_length=12,max_length=12)
    @model_validator(mode='after')
    def valid_geometry(self):
        if abs(math.hypot(*self.normal)-1)>1e-5 or abs(self.normal[2])>.01:raise ValueError('수직 창면 단위 법선 필요')
        if any(abs(v)>2000 for v in self.center_m) or any(unicodedata.category(c).startswith('C') for c in self.id):raise ValueError('창면 좌표·이름 형식 오류')
        if [m.month for m in self.monthly]!=list(range(1,13)):raise ValueError('월 순서 오류')
        return self

class Summary(StrictModel):
    window_count:int=Field(ge=1,le=128,strict=True)
    window_area_m2:float=Field(gt=0,le=12800)
    incident_direct_kwh:float=Field(ge=0,le=1e9)
    blocked_direct_kwh:float=Field(ge=0,le=1e9)
    arriving_direct_kwh:float=Field(ge=0,le=1e9)

class SolarReportInput(StrictModel):
    project_name:str=Field(default='창면 일사 검토',min_length=1,max_length=80)
    parameters:DesignInput
    geometry_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    weather_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    method:Literal['browser-opaque-bvh-direct-solar-v1']
    grid_n:Literal[4,6,12]
    windows:list[Window]=Field(min_length=1,max_length=128)
    monthly:list[Monthly]=Field(min_length=12,max_length=12)
    summary:Summary
    @field_validator('project_name')
    @classmethod
    def name(cls,value):
        if not value.strip() or any(unicodedata.category(c).startswith('C') for c in value):raise ValueError('프로젝트 이름 형식 오류')
        return value.strip()

def validate_result(req):
    climate=weather_data(WeatherInput(latitude=req.parameters.latitude,longitude=req.parameters.longitude))
    if req.weather_sha256!=climate['weather']['sha256']:raise HTTPException(409,'기상 자료 변경 · 일사 재계산 필요')
    if len({w.id for w in req.windows})!=len(req.windows) or [r.month for r in req.monthly]!=list(range(1,13)):raise HTTPException(422,'창면 식별자·월 순서 오류')
    def equal(a,b):return abs(a-b)<=max(1e-5,abs(a)*1e-7)
    sun=np.asarray(climate['sun_vectors']);dni=np.asarray(climate['dni']);months=np.asarray(climate['months'])
    for window in req.windows:
        energy=dni*np.where(sun[:,2]>0,np.maximum(0,sun@np.asarray(window.normal)),0)*window.area_m2/1000
        for month in window.monthly:
            if not equal(float(energy[months==month.month].sum()),month.incident_direct_kwh):raise HTTPException(422,'서버 기상 기준 창면 입사일사 불일치')
    if req.summary.window_count!=len(req.windows) or not equal(req.summary.window_area_m2,sum(w.area_m2 for w in req.windows)):raise HTTPException(422,'창면 수·면적 불일치')
    for key in KEYS:
        for i,row in enumerate(req.monthly):
            if not equal(getattr(row,key),sum(getattr(w.monthly[i],key) for w in req.windows)):raise HTTPException(422,'창면별 월 합계 불일치')
        if not equal(getattr(req.summary,key),sum(getattr(m,key) for m in req.monthly)):raise HTTPException(422,'월별 연 합계 불일치')
    return climate['weather']

class MonthChart(Flowable):
    def __init__(self,rows):super().__init__();self.rows=rows;self.width=WIDTH;self.height=180
    def draw(self):
        c=self.canv;maximum=max(1,max(m.incident_direct_kwh for m in self.rows));pitch=(WIDTH-30)/12
        c.setFont('GyeopKR',7);c.setFillColor(INK);c.drawString(0,171,'kWh / 월')
        for i,row in enumerate(self.rows):
            x=25+i*pitch
            for amount,color in [(row.incident_direct_kwh,LINE),(row.arriving_direct_kwh,BLUE)]:c.setFillColor(color);c.rect(x,22,22,140*amount/maximum,fill=1,stroke=0)
            c.setFillColor(INK);c.drawCentredString(x+11,8,str(row.month))
        c.drawRightString(WIDTH,171,'회색: 입사 / 청색: 차폐 후 도달')

def render_pdf(req,climate):
    register_fonts();out=BytesIO();styles={k:ParagraphStyle('solar-'+k,fontName='GyeopKRBold' if k in ('title','head') else 'GyeopKR',fontSize=size,leading=size*1.5,textColor=INK,wordWrap='CJK',spaceAfter=6) for k,size in [('title',23),('head',11),('body',8.5),('small',7)]}
    def p(value,kind='body'):return Paragraph(escape(str(value)),styles[kind])
    def table(rows,widths=None):
        t=Table([[p(v,'body') for v in row] for row in rows],colWidths=widths or [WIDTH/len(rows[0])]*len(rows[0]),repeatRows=1)
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),PALE),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.4,LINE),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]));return t
    s=req.summary;rows=[['월','입사(kWh)','차폐(kWh)','도달(kWh)']]+[[m.month,*[f'{getattr(m,k):,.1f}' for k in KEYS]] for m in req.monthly]
    story=[p(req.project_name,'title'),p('현재 기기 계산 · 실제 편집 모델의 창면 직달일사','head'),p('서버 확인: 기상 자료·입사량·합계·에너지 보존식. 차폐 형상 및 광선 교차의 독립 검증 아님.','small'),
        table([['창면','차폐 후 도달','계산 격자'],[f'{s.window_count}개 / {s.window_area_m2:,.2f} m²',f'{s.arriving_direct_kwh:,.1f} kWh/년',f'{req.grid_n} × {req.grid_n} / 창면']]),Spacer(1,12),MonthChart(req.monthly),Spacer(1,10),table(rows),
        PageBreak(),p('모델·기상·계산 범위','title'),p(f"{climate['name']} · 8,760시간 · 관측소와 대상지 {climate['site_distance_km']:,.1f} km",'body'),
        p('수직 창면 · 면적 상위 12개','head'),table([['창면 ID','면적(m²)','법선(E,N,Up)']]+[[w.id,f'{w.area_m2:.3f}',', '.join(f'{v:.3f}' for v in w.normal)] for w in sorted(req.windows,key=lambda w:w.area_m2,reverse=True)[:12]],[WIDTH*.5,WIDTH*.17,WIDTH*.33]),Spacer(1,12),
        p('해석 범위 및 결과 사용','head')]
    for line in ['실제 편집 모델의 삼각형 BVH와 수직 직사각형 창면 균일 격자 사용. 월별 입사량 = 시간별 DNI × 양의 입사각 코사인 × 창면적 / 1000.','차폐량은 기기에서 계산한 불투과 삼각형 광선 교차 비율. 서버는 기하·법선·면적의 진실성이나 차폐 판정을 독립 검증하지 않음.','유리 투과율·산란광·다중반사·실내 열취득·냉난방 부하 제외. 수치 결과가 에너지 성능·구조·법규 인증을 의미하지 않음.','현재 화면의 분해도·레이어 숨김·단면 보기 제외. 직접 편집된 부재 좌표 반영. 창면 격자 수렴과 주변 지형·건물 차폐는 별도 검토.','대전 표준기상년의 관측소 태양 위치 사용. 대상지의 실제 연도별 일사 예측이나 현장 기상 자료로 간주하지 않음.']:story.append(p(line,'small'))
    story+=[p('계산 기록','head'),p('방법: '+req.method,'small'),p('기기 형상 지문(신고값): '+req.geometry_sha256,'small'),p('서버 확인 기상 지문: '+req.weather_sha256,'small'),p('외부 API 호출 0회 · 서버에 계산 기록·모델 파일 저장 없음','small')]
    def header(c,doc):
        c.saveState();draw_wordmark(c,48,A4[1]-30,10);c.setStrokeColor(LINE);c.line(48,A4[1]-42,A4[0]-48,A4[1]-42);c.setFont('GyeopKR',7);c.setFillColor(INK);c.drawString(48,24,'브라우저 계산 보고서 · 서버 기하 재검증 없음');c.drawRightString(A4[0]-48,24,str(doc.page));c.restoreState()
    SimpleDocTemplate(out,pagesize=A4,leftMargin=48,rightMargin=48,topMargin=58,bottomMargin=45,title=req.project_name,author='GCL modular AI').build(story,onFirstPage=header,onLaterPages=header)
    return out.getvalue()

@router.post('/report')
def public_report(req:SolarReportInput):
    climate=validate_result(req)
    return Response(render_pdf(req,climate),media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="gcl-browser-window-solar.pdf"','Cache-Control':'no-store','X-Result-Validation':'weather-incident-and-conservation-only'})
