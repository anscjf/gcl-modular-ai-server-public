"""Two-page vector report from a server-verified immutable direct-solar result."""
from collections import defaultdict
from io import BytesIO
import math
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from .brand import draw_wordmark

INK=HexColor('#24344b');MUTED=HexColor('#657185');LINE=HexColor('#dce2e9')
BLUE=HexColor('#3567c5');GRAY=HexColor('#99a6b8');PALE=HexColor('#f4f6f9')
KEYS=('incident_direct_kwh','blocked_direct_kwh','arriving_direct_kwh')


def validate_report_result(result):
    if result.get('status') not in ('succeeded','verification_failed') or result.get('hours')!=8760:
        raise ValueError('A complete 8760-hour verified-result record is required')
    if len(result.get('monthly',[]))!=12 or [x.get('month') for x in result['monthly']]!=list(range(1,13)):
        raise ValueError('Twelve ordered monthly totals are required')
    for row in [result['summary'],*result['monthly'],*result['by_floor'],*result['windows']]:
        values=[row[k] for k in KEYS]
        if any(not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in values):raise ValueError('Invalid direct irradiation')
        if abs(values[0]-values[1]-values[2])>max(1e-4,values[0]*1e-8):raise ValueError('Direct irradiation conservation mismatch')
    for key in KEYS:
        for group in ('monthly','by_floor','windows'):
            if abs(sum(x[key] for x in result[group])-result['summary'][key])>max(1e-4,result['summary'][key]*1e-8):raise ValueError('Inconsistent grouped irradiation totals')
    if len(result['windows'])!=result['summary']['window_count']:raise ValueError('Window count mismatch')
    area=sum(x['area_m2'] for x in result['windows'])
    if abs(area-result['summary']['window_area_m2'])>1e-5:raise ValueError('Window area mismatch')


def facade_summary(result):
    rows=defaultdict(lambda:{'count':0,'area_m2':0.,**dict.fromkeys(KEYS,0.)})
    for window in result['windows']:
        row=rows[round(window['azimuth_deg'],1)%360];row['count']+=1;row['area_m2']+=window['area_m2']
        for key in KEYS:row[key]+=window[key]
    return [{'azimuth_deg':az,**row} for az,row in sorted(rows.items())]


def render_pdf(result):
    # Runtime import avoids cycles when the common report merges these pages.
    from .report_pdf import register_fonts
    validate_report_result(result);register_fonts();out=BytesIO();c=canvas.Canvas(out,pagesize=A4)
    width,height=A4;left=48;right=width-48;content=right-left
    c.setTitle('GCL modular AI · 연간 창면 직달일사');c.setAuthor('GCL modular AI')
    def text(x,y,value,size=9,bold=False,color=INK):
        c.setFillColor(color);c.setFont('GyeopKRBold' if bold else 'GyeopKR',size);c.drawString(x,y,str(value))
    def right_text(x,y,value,size=9,bold=False,color=INK):
        c.setFillColor(color);c.setFont('GyeopKRBold' if bold else 'GyeopKR',size);c.drawRightString(x,y,str(value))
    def lines(x,y,value,size=9,leading=15,max_width=content,color=MUTED):
        current=''
        for char in str(value):
            if char=='\n' or pdfmetrics.stringWidth(current+char,'GyeopKR',size)>max_width:
                text(x,y,current,size,color=color);current='' if char=='\n' else char;y-=leading
            else:current+=char
        if current:text(x,y,current,size,color=color);y-=leading
        return y
    def rule(y):
        c.setStrokeColor(LINE);c.setLineWidth(.6);c.line(left,y,right,y)
    def header(number,title):
        brand_end=draw_wordmark(c,left,height-46,10);text(brand_end+5,height-46,'/ 모델 메시 검토',10,True)
        text(left,height-86,title,23,True);rule(height-107)
        text(left,29,'유리 투과 전 창면 직달일사 · 냉난방 효과 미산정',8,color=MUTED)
        right_text(right,29,f'{number} / 2',8,color=MUTED)
    def table(y,headers,rows,stops,row_h=24):
        c.setFillColor(PALE);c.rect(left,y-row_h+5,content,row_h,fill=1,stroke=0)
        for x,label in zip(stops,headers):text(x,y-10,label,8,True)
        y-=row_h
        for row in rows:
            for x,value in zip(stops,row):text(x,y-10,value,8.5)
            y-=row_h;rule(y+5)
        return y

    p=result['parameters'];summary=result['summary'];weather=result['weather'];verify=result['verification']
    layout='2동 결합' if p['layout']=='two' else '4동 × 2층'
    roof={'stepped':'분절 지붕','mono':'편경사 지붕','butterfly':'중앙 집수 지붕','sawtooth':'톱니 지붕'}.get(p['roof_profile'],p['roof_profile'])
    facade={'triangular':'삼각 개구 외피','vertical_fins':'수직 핀 외피'}.get(p['facade_pattern'],p['facade_pattern'])
    header(1,'연간 창면 직달일사')
    text(left,710,f"{layout} · {roof} · {facade} · 방위 {p['azimuth_deg']:g}°",10)
    status='독립 광선 교차 검사 일치' if verify['passed'] and result['status']=='succeeded' else '광선 교차 검사 불일치 · 재검토 필요'
    text(left,688,status,9,True,color=BLUE if verify['passed'] else HexColor('#a63f36'))
    for i,(label,key,color) in enumerate(zip(('입사 직달량','차폐 직달량','창면 도달량'),KEYS,(INK,GRAY,BLUE))):
        x=left+i*(content/3);text(x,647,label,10,True,color=color)
        text(x,617,f"{summary[key]:,.1f}",23,True,color=color);text(x,598,'kWh/년',8,color=MUTED)
    rule(584)
    blocked=summary['blocked_pct'];blocked_label='산정 불가' if blocked is None else f'{blocked:.2f}%'
    text(left,565,f"실제 창 {summary['window_count']}개 / {summary['window_area_m2']:.2f}㎡ / 직달량 가중 차폐율 {blocked_label}",9)
    text(left,536,'월별 입사·차폐·도달량',12,True)
    # Three zero-baseline grouped bars: no energy saving or transmission inference.
    peak=max(row[key] for row in result['monthly'] for key in KEYS)
    step=10**math.floor(math.log10(max(1.,peak)))
    top=max(step,math.ceil(peak/step)*step);plot_x=left+39;plot_w=content-44;plot_y=326;plot_h=169
    for tick in range(5):
        value=top*tick/4;y=plot_y+plot_h*tick/4
        c.setStrokeColor(LINE);c.setLineWidth(.4);c.line(plot_x,y,plot_x+plot_w,y)
        right_text(plot_x-7,y-3,f'{value:,.0f}',7,color=MUTED)
    text(left,510,'kWh/월',7,color=MUTED)
    group_w=plot_w/12;bar_w=group_w*.19
    for month,row in enumerate(result['monthly']):
        x=plot_x+group_w*month+group_w*.13
        for offset,(key,color) in enumerate(zip(KEYS,(INK,GRAY,BLUE))):
            c.setFillColor(color);c.rect(x+offset*(bar_w+2),plot_y,bar_w,row[key]/top*plot_h,fill=1,stroke=0)
        text(plot_x+group_w*(month+.37),plot_y-16,str(month+1),7,color=MUTED)
    for x,label,color in [(left, '입사',INK),(left+76,'차폐',GRAY),(left+152,'도달',BLUE)]:
        c.setFillColor(color);c.rect(x,287,7,7,fill=1,stroke=0);text(x+13,287,label,8,color=MUTED)
    right_text(right,287,'입사 = 차폐 + 도달',8,color=MUTED)
    text(left,253,'층별 창면 요약',12,True)
    counts={floor['floor']:sum(w['floor']==floor['floor'] for w in result['windows']) for floor in result['by_floor']}
    rows=[[f"{row['floor']}층",f"{counts[row['floor']]}개 / {row['area_m2']:.2f}",*[f'{row[k]:,.1f}' for k in KEYS]] for row in result['by_floor']]
    table(232,['층','창 수 / 면적(㎡)','입사(kWh)','차폐(kWh)','도달(kWh)'],rows,[left+7,left+49,left+188,left+287,left+388],27)
    lines(left,120,'입사량: 해당 실제 창에 자체 건물 차폐가 없다고 가정한 직달량. 도달량: 현재 리비전의 불투명 메시에 가리지 않고 유리 앞면에 도달한 양.',8.5,14)
    lines(left,81,'기존 시간별 냉난방 예측·학습 대리모델과 독립된 결과. 창면 도달량을 에너지 절감량으로 해석하지 않음.',8.5,14)
    c.showPage();header(2,'계산 조건과 적용 범위')
    text(left,710,'기상·형상 조건',12,True)
    conditions=[('기상 자료',weather['name']+' / 8,760시간'),('기상 관측점',f"{weather['latitude']:.4f}°, {weather['longitude']:.4f}° / 현장과 {weather['site_distance_km']:.2f}km"),('표본·형상',f"창마다 {result['grid_n']} × {result['grid_n']}점 / 불투명 삼각형 {result['geometry']['triangles']:,}개"),('입력 형상',f"경사 {p['roof_slope_deg']:g}° / 개구율 {p['porosity_pct']:g}% / 처마 {p['projection_m']:g}m"),('광선 검사',f"{verify['checked_rays']:,}개 비교 / {verify['mismatches']:,}개 불일치 / 격자 수렴 일반화 미검증")]
    y=688
    for key,value in conditions:
        text(left,y,key,8.5,True);text(left+94,y,value,8.5);rule(y-9);y-=27
    text(left,535,'외측 창 법선별 요약',12,True)
    facades=facade_summary(result)
    if len(facades)>4:raise ValueError('Report supports the four generated exterior facade normals')
    rows=[[f"{row['azimuth_deg']:g}°",f"{row['count']}개 / {row['area_m2']:.2f}",*[f'{row[k]:,.1f}' for k in KEYS]] for row in facades]
    table(514,['법선 방위','창 수 / 면적(㎡)','입사(kWh)','차폐(kWh)','도달(kWh)'],rows,[left+7,left+80,left+205,left+304,left+403],24)
    text(left,376,'0° 북 · 90° 동 · 180° 남 · 270° 서 / 저장된 world matrix의 실제 방위',8,color=MUTED)
    text(left,350,'수치 검증·해석 범위',12,True)
    y=330
    for line in [
        'Blender BVH 광선 교차와 독립 NumPy 삼각형 교차의 선택 광선 대조. 모든 광선의 독립 검증이나 모든 형식의 격자 수렴을 뜻하지 않음.',
        '창마다 균등 표본을 통한 차폐 면적 근사. 입사량 = DNI × 양의 입사각 코사인 × 실제 창 면적 × 1시간. 유리 투과·SHGC 미적용.',
        '투명 창호·Glass 재료·투과 재료·지붕 채광 스크린은 불투명 장애물에서 제외. 실제 투과율 미입력으로 완전 통과 가정.',
        '산란·반사·주변 건물·지형·사용자 차폐각 제외. 대전 대표기상년 사용으로 현장 실측·해당 연도의 실제 기상과 구분.',
        '냉난방량·절감률·PV 발전량 미산정. 이 결과를 기존 9변수 학습 모델의 반영 결과로 표시하지 않음.'
    ]:y=lines(left,y,line,8.5,13.5)-6
    rule(115)
    text(left,99,'리비전 '+result['revision_id'],7.5,color=MUTED)
    text(left,84,'모델 SHA256 '+result['hashes']['model.glb'],6.8,color=MUTED)
    text(left,70,'조건 지문 '+result['input_fingerprint'],6.8,color=MUTED)
    c.save();return out.getvalue()
