"""Portable, escaped HTML report included in each user-generated design package."""
from html import escape
from .design_ai import hourly,vector
def render(d,cost,site=None,revision=None,research=None):
    p=cost['parameters'];from .design_ai import DesignInput
    m=hourly(vector(DesignInput(**p)),True)
    def row(a,b):return '<tr><td>'+escape(str(a))+'</td><td>'+escape(str(b))+'</td></tr>'
    geo='부지 보고서 미생성'
    if site:
        dem=site['dem'];geo=f"입력 좌표 {site['latitude']}, {site['longitude']}. "
        geo+=f"주변 DEM 고도 {dem['elevation_m']} m, 지역 경사 {dem['regional_slope_deg']}°. " if dem['status']=='available' else 'DEM 자료 미수신. '
        geo+='Copernicus GLO-90 / Open-Meteo. 90 m 지형 해상도이며 정밀 부지 측량을 대체하지 않습니다.'
    items=''.join('<tr>'+''.join('<td>'+escape(str(x))+'</td>' for x in [r['name'],f"{r['quantity']} {r['unit']}",f"{r['rate_krw']:,}",f"{r['amount_krw']:,}"])+'</tr>' for r in cost['items'])
    rays=''.join(row(str(f['floor'])+'층 하지 / 동지 차폐',str(f['summer']['blocked_pct'])+'% / '+str(f['winter']['blocked_pct'])+'%') for f in (revision or {}).get('solar_by_floor',[]))
    evidence=''
    if research:
        r=research['result']
        evidence='<h2>자료 조사와 출처</h2><p>'+escape(r['query'])+'</p>'
        evidence+=''.join('<p>'+escape(b['text'])+'</p>' for b in r['blocks'])
        evidence+='<table>'+''.join(row(s['title'],s.get('url','첨부 자료 또는 사용자 요청')) for s in r['sources'])+'</table>'
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>{escape(d['title'])} 설계 검토서</title><style>body{{font:14px/1.8 'Malgun Gothic',sans-serif;color:#222;max-width:880px;margin:50px auto;padding:0 25px}}h1{{font-size:30px}}h2{{margin-top:35px;font-size:20px}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ddd;padding:10px;text-align:left}}p{{color:#666}}@media print{{body{{margin:0}}button{{display:none}}@page{{size:A4;margin:18mm}}}}</style><button onclick="print()">인쇄 또는 PDF 저장</button><p><b>GCL modular AI</b></p><h1>{escape(d['title'])}</h1><p>부지 조건과 설계안 및 예산 검토</p><h2>부지 분석</h2><p>{escape(geo)}</p><h2>설계 조건과 간이 평가</h2><table>{row('구성',p['layout'])}{row('방위각',round(p['azimuth_deg'],2))}{row('차양 돌출 / 낙차',f"{p['projection_m']:.3f} / {p['drop_m']:.3f} m")}{row('연간 냉난방 전력 추정',str(m['annual_hvac_kwh'])+' kWh')}{row('여름 차폐 / 겨울 직달일사 유입',str(m['summer_shade_pct'])+'% / '+str(m['winter_admission_pct'])+'%')}{rays}</table><p>에너지 결과는 대전 표준기상년 8,760시간 단일존 정상상태 계산입니다. 실제 곡면 메시의 하지·동지 차폐 결과는 별도 기하 검사입니다. 현장 에너지·열교·내력 검증 결과가 아닙니다.</p>{evidence}<h2>예상 비용</h2><table><tr><th>항목</th><th>수량</th><th>단가 원</th><th>금액 원</th></tr>{items}</table><table>{row('설계비',f"{cost['design_krw']:,} 원")}{row('예비비',f"{cost['contingency_krw']:,} 원")}{row('부가세',f"{cost['vat_krw']:,} 원")}{row('합계',f"{cost['total_krw']:,} 원")}</table><p>{escape(cost['source'])}<br>별도: {escape(', '.join(cost['exclusions']))}</p><h2>최종 판단</h2><p>입력 외곽 수용 검토: {escape(cost['evaluation']['site_clearance'])}. 모델은 편집할 수 있으며 변경한 조건은 다시 평가해야 합니다. 구조 내력, 방화·피난, 열교·결로, 현장 시공비는 별도 검토 대상입니다.</p><h2>수정 방법</h2><p>웹의 기록에서 설계를 불러와 조건을 수정하고 다시 모델을 생성합니다. Blender에서는 design.blend를 연 뒤 동봉된 design_editor.py를 실행하고 GCL 패널에서 파라미터를 조정합니다. design.json은 설계 조건과 연결 기록입니다.</p></html>'''
