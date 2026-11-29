"""Portable vector PDF for a specific whole-building spatial plan and GIS placement."""
from datetime import datetime, timedelta, timezone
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
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import (
    BaseDocTemplate, Flowable, Frame, PageBreak, PageTemplate,
    Paragraph, Spacer, Table, TableStyle,
)
from shapely.geometry import Polygon, box, shape
from shapely.ops import unary_union

from .brand import draw_wordmark
from .report_pdf import register_fonts
from .spatial_design import bounds, check_geometry
from .spatial_gis import SpatialParcelInput, analyse_spatial_parcel

router = APIRouter(prefix='/api/spatial', tags=['Spatial PDF'])
INK = colors.HexColor('#253244')
MUTED = colors.HexColor('#66717f')
BLUE = colors.HexColor('#315ee8')
LINE = colors.HexColor('#dce2e9')
PALE = colors.HexColor('#f3f5f8')
FAIL = colors.HexColor('#a84035')
WIDTH = A4[0]-96


class SpatialReportInput(SpatialParcelInput):
    project_name: str = Field(default='공간 설계 검토', min_length=1, max_length=80)
    # Arbitrary mesh transforms are not represented by this geometric DSL.
    # Reject them, rather than generating an apparently matching analysis PDF.
    direct_edits: list[dict] | None = Field(default=None, max_length=0)

    @field_validator('project_name')
    @classmethod
    def plain_name(cls, value):
        if any(unicodedata.category(char).startswith('C') and char not in '\n\r\t' for char in value):
            raise ValueError('프로젝트 이름에 제어 문자 포함')
        value = ' '.join(value.split())
        if not value:
            raise ValueError('프로젝트 이름 입력 필요')
        return value


def compute_report(req: SpatialReportInput):
    parcel_input = SpatialParcelInput.model_validate(req.model_dump(exclude={'project_name', 'direct_edits'}))
    gis = analyse_spatial_parcel(parcel_input)
    check_geometry(req.plan)
    floors = []
    for projected in gis['projected']['floors']:
        level = projected['floor']
        modules = [module for module in req.plan.modules if module.floor == level]
        polygons = [box(*bounds(module)) for module in modules]
        shared = sum(a.boundary.intersection(b.boundary).length
                     for i, a in enumerate(polygons) for b in polygons[i+1:])
        floors.append({
            **projected, 'module_count': len(modules),
            'shared_edge_m': round(shared, 6),
            'exterior_edge_m': round(unary_union(polygons).length, 6),
        })
    return {
        'input': req.model_dump(mode='json'), 'gis': gis, 'floors': floors,
        'geometric_checks': {'no_module_overlap': True, 'connected_module_faces': True,
                             'upper_exact_support': True, 'entry_front_clearance': True},
        'budget': {'provided_krw': req.conditions.budget_krw,
                   'estimated_cost_krw': None, 'within_budget': None, 'status': 'unpriced'},
        'scope': 'spatial-plan-geometry-and-parcel',
        'fem': None, 'cfd': None, 'thermal': None,
        'external_api_calls': 0,
    }


class PlanDiagram(Flowable):
    """Vector planar drawing; all coordinates already use the GIS metre CRS."""
    def __init__(self, gis, *, level=None, width=WIDTH, height=280):
        super().__init__()
        self.gis, self.level, self.width, self.height = gis, level, width, height

    def draw(self):
        c = self.canv
        g = self.gis
        all_modules = [m for m in g['projected']['modules'] if m['floor'] == (self.level or 0)]
        frame = shape(g['geometry']['boundary']) if self.level is None else unary_union([shape(m['geometry']) for m in all_modules])
        # Keep both an out-of-parcel building and its conflict visible.
        if self.level is None:
            frame = unary_union([frame, shape(g['geometry']['envelope'])])
        x0, y0, x1, y1 = frame.bounds
        margin = 26
        scale = min((self.width-2*margin)/max(x1-x0, 1), (self.height-2*margin)/max(y1-y0, 1))
        dx = (self.width-(x1-x0)*scale)/2-x0*scale
        dy = (self.height-(y1-y0)*scale)/2-y0*scale

        def path(geometry, fill, stroke, line_width=.7, dashed=False):
            if geometry.is_empty:
                return
            if geometry.geom_type in ('MultiPolygon', 'GeometryCollection'):
                for part in geometry.geoms:
                    path(part, fill, stroke, line_width, dashed)
                return
            if geometry.geom_type != 'Polygon':
                return
            p = c.beginPath()
            for ring in [geometry.exterior, *geometry.interiors]:
                coordinates = list(ring.coords)
                p.moveTo(coordinates[0][0]*scale+dx, coordinates[0][1]*scale+dy)
                for x, y in coordinates[1:]:
                    p.lineTo(x*scale+dx, y*scale+dy)
                p.close()
            c.setFillColor(fill or colors.white)
            c.setStrokeColor(stroke)
            c.setLineWidth(line_width)
            c.setDash(3, 2) if dashed else c.setDash()
            c.drawPath(p, stroke=1, fill=int(fill is not None), fillMode=0)
            c.setDash()

        c.saveState()
        c.setFillColor(colors.white)
        c.setStrokeColor(LINE)
        c.rect(0, 0, self.width, self.height, fill=1, stroke=1)
        if self.level is None:
            path(shape(g['geometry']['boundary']), PALE, MUTED)
            path(shape(g['geometry']['usable']), colors.white, colors.HexColor('#9aa8b9'), dashed=True)
            path(shape(g['geometry']['envelope']), colors.HexColor('#e5ebfa'), BLUE)
            path(shape(g['geometry']['conflict']), colors.HexColor('#f5d6cf'), FAIL)
        for module in all_modules:
            poly = shape(module['geometry'])
            path(poly, colors.HexColor('#e6ebf1'), INK, .7)
            if self.level is not None:
                # The fixed 12 m module has columns at 0/4/8/12 m on both
                # long edges. Drawing from projected edges preserves azimuth.
                points = list(poly.exterior.coords)
                c.setFillColor(INK)
                for a, b in zip(points, points[1:]):
                    if abs(math.hypot(b[0]-a[0], b[1]-a[1])-12) < 1e-6:
                        for fraction in (0, 1/3, 2/3, 1):
                            c.circle((a[0]+(b[0]-a[0])*fraction)*scale+dx,
                                     (a[1]+(b[1]-a[1])*fraction)*scale+dy, 1.15, stroke=0, fill=1)
            # Skip dense labels in a wide site view; the module schedule remains
            # complete. Floor diagrams always reserve readable module labels.
            if min(poly.bounds[2]-poly.bounds[0], poly.bounds[3]-poly.bounds[1])*scale >= 13:
                center = poly.centroid
                c.setFont('GyeopKR', 7)
                c.setFillColor(INK)
                label = module['id']
                available = max(12, min(poly.bounds[2]-poly.bounds[0], poly.bounds[3]-poly.bounds[1])*scale-4)
                if pdfmetrics.stringWidth(label, 'GyeopKR', 7) > available:
                    while label and pdfmetrics.stringWidth(label+'...', 'GyeopKR', 7) > available:
                        label = label[:-1]
                    label += '...'
                c.drawCentredString(center.x*scale+dx, center.y*scale+dy-2.4, label)
        # North is +GIS y, independent of building azimuth.
        nx, ny = self.width-17, self.height-40
        c.setStrokeColor(INK)
        c.setFillColor(INK)
        c.setLineWidth(1)
        c.line(nx, ny, nx, ny+19)
        arrow = c.beginPath(); arrow.moveTo(nx, ny+21); arrow.lineTo(nx-3, ny+14); arrow.lineTo(nx+3, ny+14); arrow.close()
        c.drawPath(arrow, fill=1, stroke=0)
        c.setFont('GyeopKRBold', 7); c.drawCentredString(nx, ny+25, 'N')
        target = (self.width*.17)/scale
        step = 10**math.floor(math.log10(max(target, .001)))
        length = max(value*step for value in (1, 2, 5, 10) if value*step <= target) if target >= step else step
        c.setLineWidth(1); c.line(13, 12, 13+length*scale, 12)
        for x in (13, 13+length*scale): c.line(x, 9, x, 15)
        c.setFont('GyeopKR', 6.7); c.drawString(13, 18, f'{length:g} m')
        c.restoreState()


def render_pdf(data):
    register_fonts()
    req, g, floors = data['input'], data['gis'], data['floors']
    plan, conditions = req['plan'], req['conditions']
    styles = {
        'title': ParagraphStyle('spatial-title', fontName='GyeopKRBold', fontSize=23, leading=30, textColor=INK, wordWrap='CJK', spaceAfter=7),
        'section': ParagraphStyle('spatial-section', fontName='GyeopKRBold', fontSize=12, leading=18, textColor=INK, spaceAfter=7, wordWrap='CJK'),
        'body': ParagraphStyle('spatial-body', fontName='GyeopKR', fontSize=9, leading=14, textColor=INK, wordWrap='CJK'),
        'small': ParagraphStyle('spatial-small', fontName='GyeopKR', fontSize=8, leading=12, textColor=MUTED, wordWrap='CJK'),
        'value': ParagraphStyle('spatial-value', fontName='GyeopKRBold', fontSize=20, leading=27, textColor=INK),
    }

    def para(text, style='body'):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), styles[style])

    def table(rows, widths, header=True, compact=False):
        rendered = [[para(cell, 'small' if compact or (header and i == 0) else 'body') for cell in row] for i, row in enumerate(rows)]
        t = Table(rendered, colWidths=widths, hAlign='LEFT', repeatRows=1 if header else 0)
        padding = 5 if compact else 7
        commands = [('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), padding),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), padding), ('LEFTPADDING', (0, 0), (-1, -1), 8),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('LINEBELOW', (0, 0), (-1, -1), .45, LINE)]
        if header: commands.append(('BACKGROUND', (0, 0), (-1, 0), PALE))
        t.setStyle(TableStyle(commands))
        return t

    def heading(title, subtitle):
        return [para(title, 'title'), para(subtitle, 'small'), Spacer(1, 15)]

    ref = g['design_reference']
    story = heading(req['project_name'], '공간 설계 / 부지 배치와 모듈 기하 검토')
    metrics = [('모듈', f"{ref['module_count']}동"), ('층수', f"{ref['storeys']}층"),
               ('연면적', f"{g['gross_floor_area_m2']:,.0f} m²"), ('건축 평면', f"{g['footprint_area_m2']:,.0f} m²")]
    kpis = Table([[para(label, 'small') for label, _ in metrics], [para(value, 'value') for _, value in metrics]], colWidths=[WIDTH/4]*4)
    kpis.setStyle(TableStyle([('LEFTPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    story += [kpis, Spacer(1, 14), PlanDiagram(g, height=300), Spacer(1, 7),
              para('회색: 모듈 평면 / 파랑: 외피·처마·출입 공간 / 점선: 이격 후 가용 영역 / 빨강: 충돌', 'small'), Spacer(1, 13)]
    status = '배치 적합' if g['fits'] else '경계·이격 충돌'
    story += [table([
        ['배치 판정', status, '충돌 면적', f"{g['conflict_area_m2']:,.3f} m²"],
        ['부지 면적', f"{g['area_m2']:,.2f} m²", '이격 후 면적', f"{g['usable_area_m2']:,.2f} m²"],
        ['설정 이격', f"{conditions['setback_m']:g} m", '경계 최소 거리', f"{g['minimum_boundary_clearance_m']:g} m"],
        ['배치 방위', f"{req['azimuth_deg']:g}°", '이동 E / N', f"{req['east_m']:g} / {req['north_m']:g} m"],
        ['경계 출처', g['source'], '위치', f"{g['origin']['latitude']:.6f}\n{g['origin']['longitude']:.6f}"],
    ], [82, WIDTH/2-82, 89, WIDTH/2-89], header=False)]
    story += [Spacer(1, 10), para('평면은 미터 기반 지역 좌표계에서 계산한 배치. 법정 이격거리·측량 정확도·실제 시공 적합 판정은 별도 검토.', 'small')]

    story += [PageBreak(), *heading('모듈 구성과 골조', '고정 골조 12 × 3 × 3.2 m / 층별 접합 관계')]
    if len(floors) == 1:
        story += [para('1층 평면', 'section'), PlanDiagram(g, level=0, height=195)]
    else:
        half = (WIDTH-16)/2
        diagrams = Table([[para('1층 평면', 'section'), para('2층 평면', 'section')],
                          [PlanDiagram(g, level=0, width=half, height=150), PlanDiagram(g, level=1, width=half, height=150)]], colWidths=[WIDTH/2]*2)
        diagrams.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),8)]))
        story.append(diagrams)
    story += [Spacer(1, 12), table([
        ['층', '모듈', '면적', '접합선 합계', '외곽 외피 선'],
        *[[f"{f['floor']+1}층", f"{f['module_count']}동", f"{f['area_m2']:g} m²", f"{f['shared_edge_m']:g} m", f"{f['exterior_edge_m']:g} m"] for f in floors],
    ], [48, 60, 95, 120, WIDTH-323]), Spacer(1, 9),
              para('점: 4 m 간격의 모듈 기둥 위치. 접합선은 공유 경계마다 한 번 합산. 결합면 외피 제외, 중정 면을 포함한 노출 외곽에 외피 배치. 외피 면적·제작 수량은 미산정.', 'small'), Spacer(1, 13)]
    rows = [['모듈', '층', '중심 X', '중심 Z', '회전', '상하 지지']]
    for m in plan['modules']:
        support = next((n['id'] for n in plan['modules'] if n['floor'] == 0 and n['rotation_deg'] == m['rotation_deg'] and abs(n['x_m']-m['x_m']) < 1e-7 and abs(n['z_m']-m['z_m']) < 1e-7), '')
        rows.append([m['id'], f"{m['floor']+1}층", f"{m['x_m']:g} m", f"{m['z_m']:g} m", f"{m['rotation_deg']}°", '기초 검토' if m['floor'] == 0 else support])
    story += [table(rows, [84, 43, 87, 87, 61, WIDTH-362], compact=True), Spacer(1, 8),
              para('모듈 좌표는 설계 원점 기준. 도면에는 방위 회전·동서남북 이동 적용. 상층 지지 표시는 동일 평면의 하층 모듈 ID이며 내력 검증 결과가 아님.', 'small')]

    story += [PageBreak(), *heading('설계 조건과 검토 범위', '기하 검사와 후속 해석 항목')]
    roof = {'mono':'편경사', 'gable':'박공', 'folded':'분절 경사', 'flat':'평지붕'}[plan['roof']['style']]
    finish = {'ivory':'아이보리', 'silver':'실버', 'graphite':'흑연색'}[plan['facade']['finish']]
    story += [table([
        ['설계 조건', '입력값'], ['계획 부지', f"{conditions['site_width_m']:g} × {conditions['site_depth_m']:g} m / 설정 이격 {conditions['setback_m']:g} m"],
        ['지붕', roof + (f" / 경사 {plan['roof']['pitch_deg']:g}°" if plan['roof']['style'] != 'flat' else ' / 시각 모델 경사 0°')],
        ['외피', f"{finish} / 창 폭 비율 {plan['facade']['window_ratio']*100:g}%"],
        ['출입', f"출입구 {len(plan['circulation']['entries'])}개 / 앞 공간 깊이·폭 {plan['circulation']['width_m']:g} m"],
        ['경계 검사 외곽', f"모듈 외곽 {g['envelope_model']['outer_buffer_m']:g} m 여유 + 출입 캐노피·앞 공간"],
    ], [122, WIDTH-122]), Spacer(1, 15)]
    story += [para('검토 결과', 'section'), table([
        ['항목', '상태', '적용 범위'],
        ['모듈 접합·중첩', '기하 통과', '같은 층 중첩 없음, 변 접합으로 연결'],
        ['상하 골조 정렬', '기하 통과', '상층과 동일한 위치·회전의 하층 모듈'],
        ['결합면 외피', '접합선 산출', '공유 경계 외피 제외, 노출 외곽 선 길이 합산'],
        ['부지·돌출부·이격', status, f"충돌 {g['conflict_area_m2']:g} m² / 실제 입력 경계 기준"],
        ['출입구 앞 공간', '기하 통과', '모듈 간섭 없음 / 전체 피난·계단 동선 미검토'],
        ['FEM · CFD · 열환경', '미수행', '새 배치의 구조·바람·결로·냉난방 성능 미산정'],
    ], [123, 99, WIDTH-222]), Spacer(1, 14)]
    provided = data['budget']['provided_krw']
    story += [para('비용', 'section'), table([
        ['입력 예산', '예상 공사비', '예산 충족 판정'],
        ['미입력' if provided is None else f'{provided:,.0f} 원', '미산정', '미판정'],
    ], [WIDTH/3]*3), Spacer(1, 7), para('품목별 수량·단가·기초·운반·설비 견적 미입력. 기존 설계의 비용·해석 결과 승계 없음.', 'small'), Spacer(1, 13),
              para('검토 이력', 'section'), para('설계 '+ref['plan_fingerprint'], 'small'),
              para('배치 '+ref['placement_fingerprint'], 'small'), Spacer(1, 6),
              para('보고서 요청 시 서버에서 기하·경계를 재계산. 메시 직접 편집 결과는 입력 대상에서 제외. 임의 변형 모델은 설계 좌표 반영 후 재검토 필요.', 'small')]
    output = BytesIO()
    stamp = datetime.now(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST')
    document = BaseDocTemplate(output, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=63, bottomMargin=45,
                               title=req['project_name'], author='GCL modular AI')

    def decorate(c, doc):
        c.saveState(); end = draw_wordmark(c, 48, A4[1]-32, 10)
        c.setFont('GyeopKR', 8); c.setFillColor(MUTED); c.drawString(end+7, A4[1]-32, '/ 공간 설계')
        c.drawRightString(A4[0]-48, A4[1]-32, stamp)
        c.setStrokeColor(LINE); c.setLineWidth(.5); c.line(48, A4[1]-44, A4[0]-48, A4[1]-44)
        c.line(48, 33, A4[0]-48, 33); c.setFont('GyeopKR', 7)
        c.drawString(48, 20, '기하·경계 검토 / 구조·환경 성능 인증 제외')
        c.drawRightString(A4[0]-48, 20, str(doc.page)); c.restoreState()

    document.addPageTemplates([PageTemplate(id='spatial', frames=[Frame(48,45,WIDTH,A4[1]-108,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)], onPage=decorate)])
    document.build(story)
    return output.getvalue()


@router.post('/report')
def download_spatial_report(req: SpatialReportInput):
    try:
        data = compute_report(req)
        pdf = render_pdf(data)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    name = f"gcl-spatial-{data['gis']['design_reference']['placement_fingerprint'][:12]}.pdf"
    return Response(pdf, media_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store',
        'X-External-API-Calls': '0', 'X-Report-Calculations': 'spatial-geometry,actual-module-parcel',
        'X-Plan-Fingerprint': data['gis']['design_reference']['plan_fingerprint'],
    })
