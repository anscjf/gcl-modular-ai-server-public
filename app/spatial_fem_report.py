"""PDF of a newly solved canonical spatial frame; client results are never trusted."""
from html import escape
from io import BytesIO
import math
import unicodedata

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import Field, field_validator
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

from .analysis_resource import FEM_GATE
from .brand import draw_wordmark
from .report_pdf import register_fonts, display_kst
from .schemas import StrictModel
from . import spatial_fem

router=APIRouter(prefix='/api/spatial',tags=['Spatial frame PDF'])
INK=colors.HexColor('#253244');MUTED=colors.HexColor('#677383');BLUE=colors.HexColor('#315ee8')
LINE=colors.HexColor('#dce2e9');PALE=colors.HexColor('#f3f5f8');WIDTH=A4[0]-96


class SpatialFEMReportInput(StrictModel):
    analysis:spatial_fem.SpatialFEMInput
    project_name:str=Field(default='공간 골조 검토',min_length=1,max_length=80)

    @field_validator('project_name')
    @classmethod
    def plain_name(cls,value):
        if any(unicodedata.category(char).startswith('C') for char in value):
            raise ValueError('프로젝트 이름에 제어 문자 포함')
        value=value.strip()
        if not value:raise ValueError('프로젝트 이름 입력 필요')
        return value


def compute_report(req):
    if not FEM_GATE.acquire(blocking=False):raise HTTPException(503,'해석 실행 중 · 잠시 후 재시도',headers={'Retry-After':'3'})
    try:
        result=spatial_fem.solve_spatial_frame(req.analysis)
        return {'project_name':req.project_name,'result':result}
    finally:FEM_GATE.release()


def number(value,digits=2):
    return '미산정' if value is None else f'{value:,.{digits}f}'


class FrameDiagram(Flowable):
    """Vector line drawing directly from solved node/member positions (metres)."""
    def __init__(self,result,mode='iso',height=240):
        super().__init__();self.result=result;self.mode=mode;self.width=WIDTH;self.height=height

    def draw(self):
        c=self.canv;nodes=self.result['nodes'];points={n['id']:n['position_m'] for n in nodes}
        def project(point):
            x,y,z=point
            # Align the drawing camera to the building axes. A fixed world
            # camera collapses one beam direction near azimuth 225 degrees.
            # This rotates the view, never the analysis positions or reactions.
            if self.mode=='iso':
                theta=math.radians(180-self.result['input']['azimuth_deg']);co,si=math.cos(theta),math.sin(theta)
                x,y=x*co+y*si,-x*si+y*co
            return ((x-y)/math.sqrt(2),(x+y)/math.sqrt(6)+z*math.sqrt(2/3)) if self.mode=='iso' else (x,y)
        raw={key:project(point) for key,point in points.items()};xs=[p[0] for p in raw.values()];ys=[p[1] for p in raw.values()]
        lo,hi,bottom,top=min(xs),max(xs),min(ys),max(ys)
        scale=min((self.width-64)/max(hi-lo,1),(self.height-50)/max(top-bottom,1))
        def page(key):
            x,y=raw[key];return ((x-(lo+hi)/2)*scale+self.width/2,(y-(bottom+top)/2)*scale+self.height/2)
        c.saveState();c.setFillColor(PALE);c.setStrokeColor(LINE);c.rect(0,0,self.width,self.height,fill=1,stroke=1)
        for member in sorted(self.result['members'],key=lambda m:(points[m['i']][2]+points[m['j']][2])):
            c.setStrokeColor(BLUE if member['kind']=='stack_link' else INK)
            c.setLineWidth(.8 if member['kind']=='column' else .55)
            c.setDash(2,2) if member['kind']=='stack_link' else c.setDash()
            c.line(*page(member['i']),*page(member['j']))
        c.setDash();c.setFillColor(BLUE)
        for node in nodes:
            if any(node['support_dofs']):
                x,y=page(node['id']);c.rect(x-1.8,y-1.8,3.6,3.6,stroke=0,fill=1)
        c.setFont('GyeopKR',7);c.setFillColor(MUTED)
        c.drawString(12,12,'등각 투영 · 실제 중심선' if self.mode=='iso' else '평면 투영 · 전층 중첩 · 북쪽 상단')
        c.drawRightString(self.width-12,12,'청색: 지점 / 점선: 층간 가정 연결부')
        if self.mode=='top':
            c.setStrokeColor(BLUE);c.line(self.width-20,self.height-40,self.width-20,self.height-18)
            c.line(self.width-20,self.height-18,self.width-23,self.height-24);c.line(self.width-20,self.height-18,self.width-17,self.height-24)
            c.setFillColor(BLUE);c.drawCentredString(self.width-20,self.height-13,'N')
        c.restoreState()


def render_pdf(data):
    register_fonts();r=data['result'];inp=r['input'];load=inp['loads'];geo=r['geometry'];summary=r.get('summary') or {};balance=r.get('equilibrium')
    buffer=BytesIO();styles={
        'title':ParagraphStyle('sf-title',fontName='GyeopKRBold',fontSize=23,leading=29,textColor=INK,wordWrap='CJK',spaceAfter=6),
        'section':ParagraphStyle('sf-section',fontName='GyeopKRBold',fontSize=12,leading=18,textColor=INK,wordWrap='CJK',spaceBefore=11,spaceAfter=6,keepWithNext=True),
        'body':ParagraphStyle('sf-body',fontName='GyeopKR',fontSize=8.5,leading=13,textColor=INK,wordWrap='CJK',spaceAfter=5),
        'small':ParagraphStyle('sf-small',fontName='GyeopKR',fontSize=7,leading=10.5,textColor=MUTED,wordWrap='CJK',spaceAfter=4),
        'head':ParagraphStyle('sf-head',fontName='GyeopKRBold',fontSize=8,leading=12,textColor=INK,wordWrap='CJK'),
        'cell':ParagraphStyle('sf-cell',fontName='GyeopKR',fontSize=7.8,leading=11.5,textColor=INK,wordWrap='CJK')}
    def p(text,style='body'):return Paragraph(escape(str(text)),styles[style])
    def table(rows,widths=None):
        formatted=[[p(cell,'head' if i==0 else 'cell') for cell in row] for i,row in enumerate(rows)]
        t=Table(formatted,colWidths=widths or [WIDTH/len(rows[0])]*len(rows[0]),repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),PALE),('LINEBELOW',(0,0),(-1,0),.6,LINE),('LINEBELOW',(0,1),(-1,-1),.3,LINE),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
        return t
    def heading(text):return p(text,'section')
    status={'succeeded':'선형 해석 완료','failed':'해석 실패','equilibrium_failed':'평형 검토 불일치'}.get(r['solver']['status'],'해석 미완료')
    story=[p(data['project_name'],'title'),p('공간 설계 주골조 검토','body'),p(f"{status} · {geo['module_count']}모듈 / {geo['floors']}개 층 · {len(r['nodes'])}절점 / {len(r['members'])}부재",'small'),
        table([['전체 방위 / 배치','지붕 하중 면적','바닥 하중 면적'],[f"{number(inp['azimuth_deg'],1)}° / 동 {number(inp['east_m'],1)}m · 북 {number(inp['north_m'],1)}m",f"{number(geo['roof_horizontal_area_m2'],0)} m²",f"{number(geo['loaded_floor_area_m2'],0)} m²"]],[WIDTH*.5,WIDTH*.25,WIDTH*.25]),
        heading('01  실제 배치 기반 골조'),FrameDiagram(r,height=245),Spacer(1,10),FrameDiagram(r,'top',height=175),Spacer(1,7),
        p('표시 형상: 변형 전 주골조 중심선. 렌더 외피·지붕 패널은 해석 부재에서 제외. 중복 부재는 별도 보존하며 평면 투영에서 겹쳐 표시. 도면 축척 지정 없음.','small'),
        PageBreak(),heading('02  변위·응력·지점반력'),
        table([['해석 상태','표본 최대 변위','정상응력 상한 / 항복비'],[status,f"{number(summary.get('max_sampled_displacement_mm'),3)} mm",f"{number(summary.get('max_normal_stress_upper_mpa'),2)} MPa / {number(summary.get('max_normal_stress_yield_ratio'),3)}"]]),
        p('변위는 각 부재 13개 표본의 최대값. 정상응력은 축력·양축 휨의 보수적 상한이며, 항복비 1 이하는 구조 안전 판정이 아님.','small')]
    completed=bool(summary)
    if completed:
        members=sorted(r['members'],key=lambda m:m.get('normal_stress_upper_mpa',0),reverse=True)[:6]
        story+=[heading('정상응력 상한 상위 부재 · 최대 6개'),table([['부재 / 모듈','형식 / 길이(m)','응력(MPa)','항복비']]+[[f"{m['id']} / {m['module_id']}",f"{ {'beam_x':'장변보','beam_y':'단변보','column':'기둥','stack_link':'층간 연결'}[m['kind']]} / {number(m['length_m'])}",number(m['normal_stress_upper_mpa']),number(m['normal_stress_yield_ratio'],3)] for m in members],[WIDTH*.32,WIDTH*.3,WIDTH*.2,WIDTH*.18])]
        supports=sorted([n for n in r['nodes'] if any(n['support_dofs'])],key=lambda n:math.hypot(*n['reaction_force_n']),reverse=True)[:6]
        story+=[heading('반력 벡터 크기 상위 지점 · 최대 6개'),table([['절점','동 Fx(kN)','북 Fy(kN)','수직 Fz(kN)','|M|(kN·m)']]+[[n['id'],*[number(v/1000) for v in n['reaction_force_n']],number(math.hypot(*n['reaction_moment_nm'])/1000)] for n in supports]),p('반력 부호: 동·북·상향 양수. |M|은 해당 지점의 반력 모멘트 벡터 크기. 표는 일부 지점이며 아래 평형 합계는 모든 지점 포함.','small')]
    else:story.append(p('완료된 변위·응력·반력 없음. 실패 결과를 검토 통과값으로 표시하지 않음.'))
    story.append(heading('전체 힘·모멘트 평형'))
    if balance:
        rows=[['성분 / 단위','작용 합계','반력 합계','잔차']]
        for prefix,key,unit in [('F','force','kN'),('M','moment','kN·m')]:
            for axis,i in zip('XYZ',range(3)):
                suffix='n' if key=='force' else 'nm'
                rows.append([f'{prefix}{axis} ({unit})',number(balance[f'applied_{key}_{suffix}'][i]/1000,4),number(balance[f'reaction_{key}_{suffix}'][i]/1000,4),f"{balance[f'{key}_residual_{suffix}'][i]/1000:.2e}"])
        story.extend([table(rows),p(f"정규화 평형 상대오차 {balance['relative_error']:.3e} / 허용값 1.000e-06 · {'일치' if balance['passed'] else '불일치'}. 모멘트는 전역 원점 기준. 지점 고유 모멘트와 위치×반력 포함.",'small')])
    else:story.append(p('평형 검토 미완료.'))
    if r['warnings']:story.append(p('검토 사항: '+' / '.join(r['warnings']),'small'))
    story+=[PageBreak(),heading('03  입력 조건·해석 범위')]
    rows=[['재료 / 단면','입력값','하중 / 지점','입력값']]
    left=[('탄성계수',f"{number(load['elastic_modulus_gpa'])} GPa"),('포아송비',number(load['poisson_ratio'],3)),('각형강관 폭 × 높이',f"{number(load['section_width_mm'],0)} × {number(load['section_depth_mm'],0)} mm"),('두께',f"{number(load['thickness_mm'])} mm"),('항복강도',f"{number(load['yield_strength_mpa'],0)} MPa"),('밀도',f"{number(load['density_kg_m3'],0)} kg/m³"),('풍력 진행방향',f"{number(load['lateral_direction_deg'],1)}°"),('자중 반영','포함' if load['include_self_weight'] else '제외')]
    right=[('지붕 고정하중',f"{number(load['roof_dead_kpa'])} kPa"),('지붕 활하중',f"{number(load['roof_live_kpa'])} kPa"),('지붕 적설하중',f"{number(load['roof_snow_kpa'])} kPa"),('바닥 고정하중',f"{number(load['floor_dead_kpa'])} kPa"),('바닥 활하중',f"{number(load['floor_live_kpa'])} kPa"),('등가 풍압',f"{number(load['lateral_pressure_kpa'])} kPa"),('지점 조건','고정' if load['support']=='fixed' else '핀'),('하중계수','모든 입력 1.0')]
    rows.extend([[*a,*b] for a,b in zip(left,right)]);story.append(table(rows))
    story.append(heading('적용 가정 및 제외 항목'))
    story.extend(p(f'{i+1:02d}  {text}','small') for i,text in enumerate(r['assumptions']))
    story+=[heading('계산 이력'),p(f"PyNiteFEA {r['solver']['version']} · {r['model_version']} · 서버 재계산 · 외부 API 호출 0회",'small'),
        p('입력 지문: '+r['input_fingerprint'],'small'),p('계획 지문: '+r['plan_fingerprint'],'small'),p('형상 소스 SHA256: '+geo['source_sha256'],'small'),
        p('계산 모델: web/spatial-geometry.js의 고정 주골조 중심선. 해석 API 참고: https://pynite.readthedocs.io/en/latest/FEModel3D.html','small')]
    def page(canvas,doc):
        canvas.saveState();draw_wordmark(canvas,48,A4[1]-32,10);canvas.setFont('GyeopKR',7);canvas.setFillColor(MUTED);canvas.drawRightString(A4[0]-48,A4[1]-31,display_kst(r['created_at']));canvas.setStrokeColor(LINE);canvas.line(48,A4[1]-43,A4[0]-48,A4[1]-43);canvas.line(48,33,A4[0]-48,33);canvas.drawString(48,20,'공간 주골조 · 입력 시나리오 검토 / 구조 안전 인증·시공 승인 아님');canvas.drawRightString(A4[0]-48,20,str(doc.page));canvas.restoreState()
    doc=BaseDocTemplate(buffer,pagesize=A4,title=data['project_name'],author='GCL modular AI',leftMargin=48,rightMargin=48,topMargin=60,bottomMargin=48)
    doc.addPageTemplates(PageTemplate(id='spatial-frame',frames=[Frame(48,48,WIDTH,A4[1]-108,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)],onPage=page));doc.build(story)
    return buffer.getvalue()


@router.post('/fem/report')
def report_endpoint(req:SpatialFEMReportInput):
    data=compute_report(req);result=data['result']
    return Response(render_pdf(data),media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="gcl-spatial-fem-report.pdf"','Cache-Control':'no-store','X-External-API-Calls':'0','X-Plan-Fingerprint':result['plan_fingerprint'],'X-Analysis-Fingerprint':result['input_fingerprint'],'X-Analysis-Status':result['solver']['status']})
