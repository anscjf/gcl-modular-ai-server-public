"""Server-revalidated solar comparisons, presented as a three-page Korean PDF."""
from .brand import draw_wordmark
from datetime import datetime, timezone, timedelta
from html import escape
from io import BytesIO
import math

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable

INK=colors.HexColor('#24344b');MUTED=colors.HexColor('#657185');LINE=colors.HexColor('#dce2e9')
BLUE=colors.HexColor('#3567c5');PALE=colors.HexColor('#f4f6f9')
WIDTH=A4[0]-96
GOALS={'summer_shade':'여름 차폐 중심','winter_sun':'겨울 일사 중심','balanced':'여름·겨울 균형 비교'}
ROOFS={'stepped':'단차형','mono':'편경사','butterfly':'버터플라이','sawtooth':'톱니형'}
FACADES={'triangular':'삼각 패널','vertical_fins':'수직 핀'}
RELATIONS={'baseline':'기준안','equivalent':'계절 지표 동률','dominates_baseline':'두 계절 지표 우세','dominated_by_baseline':'기준안 지표 우세','tradeoff':'계절 간 장단점'}


def number(value,digits=2,signed=False):
    if value is None:return '미산정'
    return f'{value:+,.{digits}f}' if signed and abs(value)>1e-10 else f'{value:,.{digits}f}'


class SeasonalChart(Flowable):
    """Two panels, each with a labelled independent zero-based scale."""
    def __init__(self,rows):super().__init__();self.rows=rows;self.width=WIDTH;self.height=206
    def draw(self):
        c=self.canv;half=(WIDTH-24)/2
        for column,(period,title) in enumerate([('summer','여름 / 6·7·8월 / 작을수록 유리'),('winter','겨울 / 12·1·2월 / 클수록 유리')]):
            left=column*(half+24);values=[r['periods'][period]['per_window_area_kwh_m2']['arriving_direct_kwh'] for r in self.rows]
            largest=max(values+[1]);power=10**math.floor(math.log10(largest));top=math.ceil(largest/power)*power
            c.setFont('GyeopKRBold',9);c.setFillColor(INK);c.drawString(left,191,title)
            c.setFont('GyeopKR',8);c.setFillColor(MUTED);c.drawString(left,175,'외측 창면 도달 직달일사 (kWh/m²)')
            x0=left+34;y0=32;plot_w=half-37;plot_h=120
            for tick in range(4):
                value=top*tick/3;y=y0+plot_h*tick/3;c.setStrokeColor(LINE);c.setLineWidth(.5);c.line(x0,y,x0+plot_w,y)
                c.setFont('GyeopKR',7.5);c.setFillColor(MUTED);c.drawRightString(x0-5,y-3,number(value,0))
            step=plot_w/len(values)
            for index,(row,value) in enumerate(zip(self.rows,values)):
                x=x0+step*index+step*.2;bar_w=step*.6;height=plot_h*value/top
                c.setFillColor(INK if index==0 else BLUE);c.rect(x,y0,bar_w,height,fill=1,stroke=0)
                c.setFont('GyeopKR',8);c.setFillColor(INK);c.drawCentredString(x+bar_w/2,y0+height+6,number(value,1))
                c.setFillColor(MUTED);c.drawCentredString(x+bar_w/2,15,row['label'])


def render_pdf(data):
    # A runtime import keeps the shared font registry without a router cycle.
    from .report_pdf import register_fonts
    register_fonts()
    if not data.get('comparable') or not 2<=len(data.get('rows',[]))<=4 or data.get('hvac_effect_calculated') is not False:
        raise ValueError('Verified comparison record required')
    styles={
        'body':ParagraphStyle('comparison-body',fontName='GyeopKR',fontSize=9,leading=14,textColor=INK,wordWrap='CJK'),
        'small':ParagraphStyle('comparison-small',fontName='GyeopKR',fontSize=8.5,leading=13,textColor=MUTED,wordWrap='CJK'),
        'title':ParagraphStyle('comparison-title',fontName='GyeopKRBold',fontSize=23,leading=30,textColor=INK,spaceAfter=11),
        'section':ParagraphStyle('comparison-section',fontName='GyeopKRBold',fontSize=12,leading=18,textColor=INK,spaceBefore=10,spaceAfter=7),
        'cell':ParagraphStyle('comparison-cell',fontName='GyeopKR',fontSize=9,leading=13,textColor=INK,wordWrap='CJK'),
        'head':ParagraphStyle('comparison-head',fontName='GyeopKRBold',fontSize=9,leading=13,textColor=INK,wordWrap='CJK'),
    }
    def para(text,style='body',markup=False):return Paragraph(text if markup else escape(str(text)),styles[style])
    def table(headers,rows,widths):
        cells=[[para(x,'head') for x in headers]]+[[para(x,'cell') for x in row] for row in rows]
        result=Table(cells,colWidths=widths,repeatRows=1,hAlign='LEFT')
        result.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),PALE),('LINEBELOW',(0,0),(-1,0),.7,LINE),('LINEBELOW',(0,1),(-1,-1),.35,LINE),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7)]))
        return result
    rows=data['rows'];common=data['common_conditions'];weather=common['weather'];goal=GOALS[data['goal']]
    rate_label='기본 가정 단가' if data.get('rate_basis','default_assumptions')=='default_assumptions' else '비교 요청의 입력 단가'
    rates=data.get('rates')
    rate_summary=(f"본체 {number(rates['module_m2'],0)}원/m² / 곡면 차양 {number(rates['shade_m2'],0)}원/m² / 지붕 판재 {number(rates['roof_panel_m2'],0)}"+('원/m²' if rates['roof_panel_m2'] is not None else '')+' · 전체 단가표는 비교 JSON 수록') if rates else '단가 상세는 비교 JSON 수록'
    # Explain missing prices without repeating the same long material list for
    # every model. Quantities/component IDs remain in the comparison JSON.
    missing_names=[list(dict.fromkeys(x['name'] for x in r['cost']['unpriced_items'])) for r in rows]
    shared_names=[name for name in missing_names[0] if all(name in names for names in missing_names[1:])]
    missing_notes=[]
    if shared_names:missing_notes.append(para('공통 미산정: '+', '.join(shared_names),'small'))
    for row,names in zip(rows,missing_names):
        extra=[name for name in names if name not in shared_names]
        if extra:missing_notes.append(para(row['label']+' 추가 미산정: '+', '.join(extra),'small'))
    if not missing_notes:missing_notes.append(para('계측 항목 내 미산정 품목 없음. 별도 공종·현장 비용은 견적 범위에서 제외.','small'))
    story=[para('모델별 계절 일사 비교','title'),para(f"{goal} / {len(rows)}개 완료 모델 / 창면 {common['grid_n']} × {common['grid_n']}점",'small'),Spacer(1,14),
           para('서버에 저장된 원본 모델과 일사 계산 결과를 다시 대조한 비교. 첫 번째 모델을 기준안으로 지정. 창면 면적당 계절 도달량으로 비교하며 절대량은 다음 쪽에 별도 표기.'),
           Spacer(1,14),SeasonalChart(rows),para('비교 순위와 기준안의 관계','section'),
           table(['설계안','순위','기준안 대비','형상'],[[r['label'],str(r['rank']),RELATIONS[r['relation_to_baseline']],f"{ROOFS[r['geometry']['roof_profile']]} / {FACADES[r['geometry']['facade_pattern']]}\n경사 {r['geometry']['roof_slope_deg']:g}° / 개구율 {r['geometry']['porosity_pct']:g}%"] for r in rows],[65,43,133,WIDTH-241]),
           Spacer(1,12),para('순위 해석','section'),
           para('균형 비교는 여름 도달량 감소와 겨울 도달량 증가의 Pareto 우열 기준. 두 목표 사이에 장단점이 있는 비지배 대안은 같은 순위. 여름·겨울 목적은 해당 계절 도달량 단독 기준. 가중 통합점수·전체 에너지 최적안의 의미 없음.'),
           Spacer(1,8),para('그래프의 두 패널은 눈금 범위가 서로 다름. 수치 동률 허용치 1e-8 kWh/m²는 반올림 오차용이며 물리적 성능 불확실성이나 격자 수렴 검증 기준 아님.','small'),PageBreak()]
    story += [para('도달량과 기준안 대비 변화','title'),para('도달량은 유리 앞면에 도달한 직달일사. 유리 투과 후 실내 열취득이나 냉난방 에너지와 구분. 단위는 표 머리글에 명시.','small')]
    for period,title in [('summer','여름 / 6·7·8월'),('winter','겨울 / 12·1·2월')]:
        values=[]
        for r in rows:
            a=r['periods'][period];d=r['delta_vs_baseline'][period]
            values.append([r['label'],number(a['absolute_kwh']['arriving_direct_kwh']),number(d['absolute_kwh']['arriving_direct_kwh'],signed=True),number(a['per_window_area_kwh_m2']['arriving_direct_kwh']),number(d['per_window_area_kwh_m2']['arriving_direct_kwh'],signed=True)])
        story += [para(title,'section'),table(['설계안','도달량\nkWh','기준안 차이\nkWh','면적당 도달\nkWh/m²','기준안 차이\nkWh/m²'],values,[65,105,110,110,WIDTH-390])]
    story += [para('연간 합계와 실제 창면','section'),table(['설계안','입사 / 차폐 / 도달\nkWh/년','창 수 / 면적\n개 / m²','기준안 면적 차이\nm²'],[[r['label'],' / '.join(number(r['periods']['annual']['absolute_kwh'][k],1) for k in ('incident_direct_kwh','blocked_direct_kwh','arriving_direct_kwh')),f"{r['window_count']} / {number(r['window_area_m2'])}",number(r['window_area_delta_m2'],signed=True)] for r in rows],[65,210,100,WIDTH-375]),Spacer(1,8),
              para('입사 = 차폐 + 도달. 실제 창면 면적이 다르면 절대량과 면적당 값의 순위가 달라질 수 있음. 연간 차폐 증가를 겨울 성능 개선이나 냉난방 절감으로 동일시하지 않음.','small'),PageBreak()]
    story += [para('비용과 계산 근거','title'),para('동일 기상·격자·해석 엔진 및 비형상 설계 조건의 결과만 비교. 기본 골조와 부지 조건 동일. 아래 비용은 순위 산정에서 제외.','small'),para('산정 항목 참고액','section'),
              table(['설계안','산정 항목 참고액\n만원','전체 비용 / 예산','미산정 항목'],[[r['label'],number(r['cost']['priced_reference_krw']/10000,1),'미산정 / 미판정' if r['cost']['total_krw'] is None else number(r['cost']['total_krw']/10000,1)+'만원 / 별도 검토',str(len(r['cost']['unpriced_items']))+'개'] for r in rows],[65,145,175,WIDTH-385]),
              Spacer(1,7),*missing_notes,Spacer(1,4),para(rate_label+' 적용. '+rate_summary,'small'),para('미입력 단가는 합계에서 제외하며 0원으로 처리하지 않음. 위 항목은 단가 미입력 또는 계측 기준 미정. 품목별 사유·수량은 비교 데이터(JSON)에서 확인. 산정 항목 참고액은 리비전 계측 수량 × 입력 단가로 전체 공사비·제조사 견적·예산 충족 판단과 구분.','small'),para('공통 기상·계산 조건','section'),
              para(f"기상: {weather['name']} / 8,760시간 / 관측점 {weather['latitude']:.4f}°, {weather['longitude']:.4f}° / 대상지 거리 {weather.get('site_distance_km',0):.2f} km"),
              para(f"방식: {common['method']} / 창마다 {common['grid_n']} × {common['grid_n']}점 / 시각 기준 {weather.get('timezone','자료 기준')}"),
              para('기상 SHA256 '+weather['sha256'],'small'),
              para('광선 엔진 SHA256 '+common['engine_hashes']['blender/mesh_solar_worker.py'],'small'),
              para('독립 검사 SHA256 '+common['engine_hashes']['app/solar_geometry.py'],'small'),
              para('선택 모델의 추적 정보','section')]
    for r in rows:
        floors=' / '.join(f"{f['floor']}층 {f['window_count']}창 {f['window_area_m2']:.2f} m²" for f in r['floors'])
        story += [para(f"{r['label']} - 작업 {r['job_id']}",'small'),para(f"리비전 {r['revision_id']} / {floors}",'small')]
    story += [Spacer(1,6),para('범위와 출처','section'),para('Blender 불투명 메시의 광선 교차 및 독립 NumPy 표본 교차 검사. 창면 균등 표본 근사이며 격자 수렴 일반화 미검증. 산란·반사·주변 건물·지형·유리 투과·냉난방 효과 미산정. 완료된 선택 모델의 계산 비교이며 AI 학습·자동 최적화·전역 최적 보장 아님.','small'),
              para('기상 원자료: <link href="https://climate.onebuilding.org/WMO_Region_2_Asia/KOR_South_Korea/index.html" color="#3567c5">Climate.OneBuilding - 대한민국 TMYx</link>. 파라미터·원본 모델 해시·월별 및 시간별 보존식 서버 재검증.','small',True),
              para('비교 지문 '+data['comparison_fingerprint'],'small')]
    if data.get('site_context') or data.get('site_report'):
        story += [PageBreak(),para('대상지 근거 기록','title'),para('대안 검토 시작 시 연결된 자료. 일사 순위는 대전 TMY 기준이며 아래 지역 통계·DEM을 가중치나 설계 하중으로 자동 변환하지 않음.','body')]
        context=data.get('site_context')
        if context:
            query=context['input'];annual=context['climate'].get('annual') or {};counts=context['surroundings'].get('counts') or {}
            story += [para('기상·주변 현황','section'),para(f"대상 {query['latitude']:.6f}, {query['longitude']:.6f} / 반경 {query['radius_m']} m / 기상 {query['year']}년"),table(['항목','저장 값'],[['연평균 기온',str(annual.get('temperature_mean_c','미수신'))+' °C'],['연 강수량',str(annual.get('precipitation_mm','미수신'))+' mm'],['등록 건물 객체',str(counts.get('buildings','미수신'))],['기상 조회 시점',context['climate'].get('fetched_at','미수신')],['주변 현황 조회 시점',context['surroundings'].get('fetched_at','미수신')]],[170,WIDTH-170]),Spacer(1,10),para('원본 '+context['evidence']['id'],'small'),para('SHA-256 '+context['evidence']['sha256'],'small'),para(context['evidence_scope'],'small'),para(context['climate']['source']['attribution']+' / '+context['surroundings']['source']['attribution'],'small')]
        site=data.get('site_report')
        if site:
            dem=site['dem']
            story += [para('지형 근거','section'),para('부지 보고서 '+site['id'],'small'),para(f"고도 {dem.get('elevation_m','미수신')} m / 주변 180 m 지역 경사 {dem.get('regional_slope_deg','미수신')}°"),para('90 m DEM으로 부지 내부 경사·기초 높이·입지 안전 판정 불가. 과거 배치 판정 재사용 제외.','small'),para('SHA-256 '+site['evidence_sha256'],'small')]
    output=BytesIO();stamp=datetime.now(timezone(timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST')
    def footer(c,doc):
        c.saveState();c.setFont('GyeopKRBold',9);c.setFillColor(INK);brand_end=draw_wordmark(c,48,A4[1]-32,9);c.drawString(brand_end+5,A4[1]-32,'/ 모델 일사 비교');c.setFont('GyeopKR',7.5);c.setFillColor(MUTED);c.drawRightString(A4[0]-48,A4[1]-31,stamp);c.setStrokeColor(LINE);c.line(48,A4[1]-43,A4[0]-48,A4[1]-43);c.line(48,37,A4[0]-48,37);c.drawString(48,24,'저장 결과 재검증 / 외부 API 호출 0회 / 냉난방 효과 미산정');c.drawRightString(A4[0]-48,24,str(doc.page));c.restoreState()
    doc=SimpleDocTemplate(output,pagesize=A4,leftMargin=48,rightMargin=48,topMargin=63,bottomMargin=52,title='GCL modular AI - 모델별 계절 일사 비교',author='GCL modular AI')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return output.getvalue()
