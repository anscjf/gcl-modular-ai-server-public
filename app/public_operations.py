"""Stateless, visitor-owned operating-condition calculations and reports.

These routes do not create projects, read telemetry tables or retain readings.
Every result (including reports) is calculated from the bounded request body.
"""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from html import escape
from io import BytesIO
import json
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from . import engine
from .schemas import StrictModel, TelemetryInput

router = APIRouter(prefix='/api/public/operations', tags=['Public operating conditions'])
REPORT_SLOT = BoundedSemaphore(1)
KST = timezone(timedelta(hours=9))
STATUS = {'normal': '여유 확보', 'watch': '주의', 'risk': '결로 위험',
          'stale': '30분 경과', 'unknown': '표면온도 없음'}


class PublicReading(TelemetryInput):
    indoor_c: float = Field(ge=-20, le=60, strict=True)
    indoor_rh: float = Field(ge=1, le=100, strict=True)
    surface_c: float | None = Field(default=None, ge=-40, le=80, strict=True)
    outdoor_c: float | None = Field(default=None, ge=-50, le=60, strict=True)
    co2_ppm: float | None = Field(default=None, ge=250, le=10000, strict=True)
    source: Literal['manual'] = 'manual'


class OperationsInput(StrictModel):
    reading: PublicReading


class OperationsReportInput(StrictModel):
    project_name: str = Field(default='운영 기록', min_length=1, max_length=100)
    readings: list[PublicReading] = Field(min_length=1, max_length=40)


def fingerprint(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return sha256(canonical.encode('utf-8')).hexdigest()


def calculate(reading: PublicReading, now=None):
    now = now or datetime.now(timezone.utc)
    source = reading.model_dump(mode='json')
    return {'reading': source, 'assessment': engine.assess_telemetry(source, now=now),
            'calculated_at': now.isoformat(), 'input_fingerprint': fingerprint(source),
            'model_version': engine.VERSION, 'storage': 'stateless'}


@router.post('/analyse')
def analyse(payload: OperationsInput):
    return JSONResponse(calculate(payload.reading), headers={'Cache-Control': 'no-store'})


def stamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value.astimezone(KST).strftime('%Y-%m-%d %H:%M')


def number(value):
    return '-' if value is None else f'{value:g}'


def render_report(payload, rows, now, digest):
    # Lazy imports keep the inexpensive single-reading route independent of PDF.
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable
    from .report_pdf import register_fonts
    from .brand import draw_wordmark

    register_fonts()
    ink = colors.HexColor('#202832'); muted = colors.HexColor('#627080')
    line = colors.HexColor('#dce2e9'); blue = colors.HexColor('#315ee8')
    width = A4[0] - 96
    body = ParagraphStyle('operation-body', fontName='GyeopKR', fontSize=10, leading=16, textColor=ink, wordWrap='CJK')
    small = ParagraphStyle('operation-small', parent=body, fontSize=9, leading=14, textColor=muted)
    heading = ParagraphStyle('operation-heading', parent=body, fontName='GyeopKRBold', fontSize=15, leading=21, spaceAfter=13)
    title = ParagraphStyle('operation-title', parent=heading, fontSize=26, leading=34, spaceAfter=8)
    p = lambda text, style=body: Paragraph(escape(str(text)), style)
    ordered = sorted(rows, key=lambda row: datetime.fromisoformat(row['reading']['measured_at'].replace('Z', '+00:00')))

    class MarginChart(Flowable):
        def __init__(self):
            Flowable.__init__(self); self.width = width; self.height = 186

        def draw(self):
            c = self.canv; left = 38; right = width - 8; bottom = 29; top = 165
            valid = [row for row in ordered if row['assessment']['margin_c'] is not None]
            if not valid:
                c.setFillColor(muted); c.setFont('GyeopKR', 10)
                c.drawString(left, 92, '표면온도 기록 없음'); return
            values = [row['assessment']['margin_c'] for row in valid]
            low = min(-1, min(values)-1); high = max(3, max(values)+1)
            times = [datetime.fromisoformat(row['reading']['measured_at'].replace('Z', '+00:00')).timestamp() for row in ordered]
            first, last = min(times), max(times)
            x = lambda index: (left+right)/2 if last == first else left+(times[index]-first)/(last-first)*(right-left)
            y = lambda value: bottom+(value-low)/(high-low)*(top-bottom)
            c.setFont('GyeopKR', 8)
            for value in (low, 0, 2, high):
                c.setStrokeColor(line); c.setLineWidth(.5); c.line(left, y(value), right, y(value))
                c.setFillColor(muted); c.drawRightString(left-7, y(value)-3, f'{value:.1f}')
            c.setFillColor(muted); c.drawString(0, top+7, '°C')
            c.drawString(left, 9, stamp(ordered[0]['reading']['measured_at']))
            if first != last: c.drawRightString(right, 9, stamp(ordered[-1]['reading']['measured_at']))
            previous = None
            for index, row in enumerate(ordered):
                value = row['assessment']['margin_c']
                if value is None: previous = None; continue
                current = (x(index), y(value)); c.setStrokeColor(blue); c.setLineWidth(1.6)
                if previous: c.line(*previous, *current)
                c.setFillColor(blue); c.circle(*current, 2.6, fill=1, stroke=0); previous = current

    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=80, bottomMargin=52,
                            title='운영 조건 보고서', author='GCL modular AI')
    def page(canvas, document):
        canvas.saveState(); draw_wordmark(canvas, 48, A4[1]-43, 10)
        canvas.setStrokeColor(line); canvas.setLineWidth(.5); canvas.line(48, A4[1]-58, A4[0]-48, A4[1]-58)
        canvas.setFont('GyeopKR', 8); canvas.setFillColor(muted)
        canvas.drawString(48, 29, '운영 조건 / 수동 입력 기록')
        canvas.drawRightString(A4[0]-48, 29, str(document.page)); canvas.restoreState()

    latest = ordered[-1]; r = latest['reading']; a = latest['assessment']
    story = [p('운영 조건 보고서', title), p(payload.project_name), Spacer(1, 12),
             p(f'기록 {len(rows)}건  /  발행 {stamp(now)} KST', small), Spacer(1, 24), p('최근 기록', heading)]
    metrics = [[p(label, small) for label in ('실내온도', '상대습도', '표면온도', '결로 여유')],
               [p(value) for value in (number(r['indoor_c'])+' °C', number(r['indoor_rh'])+' %',
                                      number(r['surface_c'])+' °C', number(a['margin_c'])+' °C')]]
    summary = Table(metrics, colWidths=[width/4]*4)
    summary.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),
                                ('BOTTOMPADDING',(0,0),(-1,-1),8),('LINEBELOW',(0,-1),(-1,-1),.5,line)]))
    story += [summary, Spacer(1, 10), p(f"{stamp(r['measured_at'])} KST  /  {STATUS[a['status']]}", small),
              Spacer(1, 23), p('결로 여유 추이', heading), MarginChart(), Spacer(1, 16), p('검토 범위', heading)]
    for text in ('입력 출처: 사용자가 직접 입력한 온습도와 표면온도. 센서 수신·교정 여부는 확인하지 않음.',
                 '산출: Magnus 식(a=17.62, b=243.12°C)으로 이슬점 계산. 결로 여유는 표면온도에서 이슬점을 뺀 값.',
                 '판정: 여유 0°C 이하 결로 위험, 0°C 초과 2°C 미만 주의. 2°C 이상은 해당 입력 지점의 여유 확보. '
                 '30분을 넘긴 기록은 현재 상태 판정에서 제외. 전체 건물의 결로·곰팡이 또는 구조 안전을 보증하지 않음.'):
        story += [p(text, small), Spacer(1, 5)]
    story += [PageBreak(), p('입력·계산 기록', heading), p('모든 기록 시각 KST / 아래 판정은 보고서 발행 시점 기준', small), Spacer(1, 14)]
    columns = [83, 50, 44, 53, 53, 53, width-336]
    data = [[p(text, small) for text in ('기록 시각', '실내 °C', '습도 %', '표면 °C', '이슬점 °C', '여유 °C', '판정')]]
    for row in reversed(ordered):
        reading = row['reading']; assessment = row['assessment']
        date_text, time_text = stamp(reading['measured_at']).split(' ')
        data.append([Paragraph(date_text+'<br/>'+time_text, small)] + [p(value, small) for value in (number(reading['indoor_c']),
                      number(reading['indoor_rh']), number(reading['surface_c']), number(assessment['dewpoint_c']),
                      number(assessment['margin_c']), STATUS[assessment['status']])])
    table = Table(data, colWidths=columns, repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),5),
                              ('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),7),
                              ('BOTTOMPADDING',(0,0),(-1,-1),7),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#f3f5f8')),
                              ('LINEBELOW',(0,0),(-1,-1),.3,line)]))
    story += [table, Spacer(1, 18), p('산출 정보', heading),
              p(f'계산 버전 {engine.VERSION} / 요청 내용으로 재계산 / 서버 기록 보관 없음', small),
              p('입력 식별값 SHA-256', small), p(digest, small)]
    if any(row['reading'].get('co2_ppm') is not None or row['reading'].get('outdoor_c') is not None for row in ordered):
        story += [Spacer(1, 15), p('추가 입력', heading)]
        for row in ordered:
            reading = row['reading']
            if reading.get('co2_ppm') is not None or reading.get('outdoor_c') is not None:
                story += [p(f"{stamp(reading['measured_at'])} / 외기 {number(reading.get('outdoor_c'))} °C / CO₂ {number(reading.get('co2_ppm'))} ppm", small)]
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return out.getvalue()


@router.post('/report')
def report(payload: OperationsReportInput):
    if not REPORT_SLOT.acquire(blocking=False):
        raise HTTPException(429, '보고서 생성 중 · 잠시 후 다시 시도', headers={'Retry-After': '3'})
    try:
        now = datetime.now(timezone.utc)
        rows = [calculate(reading, now) for reading in payload.readings]
        digest = fingerprint(payload.model_dump(mode='json'))
        content = render_report(payload, rows, now, digest)
        return Response(content, media_type='application/pdf', headers={
            'Cache-Control': 'no-store', 'Content-Disposition': 'attachment; filename="gcl-operations.pdf"',
            'X-Analysis-Fingerprint': digest})
    finally:
        REPORT_SLOT.release()
