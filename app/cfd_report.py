"""Two-page, server-owned numerical CFD result. No recomputation/network."""
from io import BytesIO
import math
import numpy as np
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.lib.pagesizes import A4
from .brand import draw_wordmark


def field_image(result):
    values=np.asarray(result['fields']['speed_ratio'],dtype=float)
    solid=np.asarray(result['fields']['solid'])
    ratio=np.nan_to_num(values,nan=0).clip(0,1.6)/1.6
    stops=np.array([[238,242,240],[127,179,173],[35,96,105],[224,147,71]],float)
    scaled=ratio*3;idx=np.minimum(scaled.astype(int),2);frac=scaled-idx
    rgb=(stops[idx]*(1-frac[...,None])+stops[idx+1]*frac[...,None]).astype(np.uint8)
    rgb[solid]=[36,40,43]
    height=round(1080*values.shape[0]/values.shape[1])
    image=Image.fromarray(rgb[::-1]).resize((1080,height),Image.Resampling.NEAREST)
    draw=ImageDraw.Draw(image)
    u=np.asarray(result['fields']['u_ratio'],dtype=float);v=np.asarray(result['fields']['v_ratio'],dtype=float)
    ny,nx=u.shape
    for j in range(5,ny,9):
        for i in range(5,nx,12):
            if solid[j,i] or not np.isfinite(u[j,i]):continue
            length=math.hypot(u[j,i],v[j,i])
            if length<.02:continue
            px=(i+.5)*1080/nx;py=height-(j+.5)*height/ny
            dx=9*u[j,i]/length;dy=-9*v[j,i]/length
            draw.line((px-dx*.5,py-dy*.5,px+dx,py+dy),fill=(250,250,250),width=1)
            draw.line((px+dx-dx/3-dy/5,py+dy-dy/3+dx/5,px+dx,py+dy,
                       px+dx-dx/3+dy/5,py+dy-dy/3-dx/5),fill=(250,250,250),width=1)
    stream=BytesIO();image.save(stream,format='PNG');return stream.getvalue()


def render_pdf(result):
    from .report_pdf import register_fonts
    register_fonts();out=BytesIO();c=canvas.Canvas(out,pagesize=A4)
    width,height=A4;left=48;right=width-48
    c.setTitle('GCL modular AI · 2차원 유동 해석');c.setAuthor('GCL modular AI')
    def text(x,y,value,size=9,bold=False):
        c.setFont('GyeopKRBold' if bold else 'GyeopKR',size);c.setFillColorRGB(.14,.16,.17);c.drawString(x,y,str(value))
    def header(number,title):
        brand_end=draw_wordmark(c,left,height-48,10);text(brand_end+5,height-48,'/ 2차원 기준 유동',10,True);text(left,height-91,title,24,True)
        c.setStrokeColorRGB(.82,.84,.85);c.line(left,height-110,right,height-110)
        text(left,30,'수치 계산 결과 · 현장 풍압·구조 안전 판정 미지원',8);text(right-18,30,f'{number}/2',8)
    def row(y,label,value):
        text(left,y,label,9);text(left+176,y,value,9);c.setStrokeColorRGB(.91,.92,.93);c.line(left,y-10,right,y-10)
    scope=result['scope'];d=result['diagnostics'];p=result['input']['parameters']
    header(1,'평면 유속장')
    status={'converged':'정상 수렴','iteration_limit':'반복 한도 · 미수렴','time_limit':'시간 한도 · 미수렴'}[result['status']]
    layout_label='2동 결합' if p['layout']=='two' else '4동 × 2층'
    text(left,704,f"{layout_label} · 방위각 {p['azimuth_deg']:g}° · 유입 {result['input']['wind_speed_m_s']:g} m/s · 풍향 {result['input']['wind_from_deg']:g}°",10)
    text(left,679,status,12,True)
    image_height=(right-left)*result['grid']['ny']/result['grid']['nx']
    c.drawImage(ImageReader(BytesIO(field_image(result))),left,379,width=right-left,height=image_height)
    text(left,362,'유속비 |u|/U · 좌 → 우 유입 · 검정 영역: 불투과 건물 평면',9)
    max_speed=np.nanmax(np.asarray(result['fields']['speed_ratio'],dtype=float))
    text(left,344,f'색 범위 0~1.6 (초과값 색상 포화) · 최대 {max_speed:.3f} · 흰 선: 유동 방향',8)
    rows=[('실제 공기 Re / 해석 Re',f"{scope['actual_air_reynolds']:,.1f} / {scope['solved_reynolds']:g}"),
          ('실제 / 등가 동점성',f"{scope['air_kinematic_viscosity_m2_s']:.3g} / {scope['effective_kinematic_viscosity_m2_s']:.3g} m²/s"),
          ('계산 격자 / 간격',f"{result['grid']['nx']} × {result['grid']['ny']} / {result['grid']['dx_m']:.3g} m"),
          ('계산 단계 / 소요시간',f"{d['steps']:,} / {result['elapsed_seconds']:.1f}초"),
          ('유속장 변화 / 질량유량 불균형',f"{d['residual']:.3g} / {d['mass_flux_imbalance']:.3g}"),
          ('격자 최대 마하수',f"{d['max_lattice_mach']:.3g}")]
    for index,(key,value) in enumerate(rows):row(311-index*33,key,value)
    text(left,85,'기준 유체의 수치 해석. 난류·건물 높이·외피 개구·지붕·지형 효과 제외.',9)
    c.showPage();header(2,'해석 조건과 계산 근거')
    y=702
    for key,label in [('inlet','입구'),('outlet','출구'),('sides','상하 경계'),('obstacle','건물 표면'),('initial','초기 조건')]:
        row(y,label,result['boundary_conditions'][key]);y-=37
    text(left,y-4,'수렴 판단',12,True);y-=29
    for line in ['100단계마다 유속장 상대 L2 변화와 입출구 질량유량 비교.',
                 f"상대 변화 < {d['tolerance']:g}, 질량 불균형 < 0.005, 연속 3회 충족 시 수렴.",
                 '영역 통과시간 이후 판단. 미수렴 결과의 정상상태 성능 사용 불가.']:
        text(left,y,line);y-=21
    text(left,y-6,'적용 범위',12,True);y-=31
    for line in ['D2Q9 TRT 충돌·전파·반사 계산. 대표길이 12m, Re 20~100.',
                 'reference_2d: 요청 풍속과 기준 Re에 맞춘 등가 점성의 가상 유체.',
                 'physical_air: 실제 공기 Re가 적용 범위일 때만 계산 허용.',
                 'Cp는 출구 압력 기준의 무차원 압력계수. 설계 풍압으로 환산 불가.',
                 '계단형 장애물·유한 계산영역. 추가 격자·영역 독립성 검증 필요.']:
        text(left,y,line);y-=21
    text(left,y-6,'계산식',12,True);y-=31
    for line in ['Re=UL/ν, ν_lattice=(τ_even-0.5)/3, p_lattice=ρ/3',
                 'Cp=(ρ-ρ_out)/(1.5 ρ_out U_lattice²), TRT 상수 3/16']:
        text(left,y,line);y-=21
    text(left,y-6,'원문 근거',12,True);y-=31
    for source in result['sources']:
        label=source['title'];text(left,y,label,8)
        c.linkURL(source['url'],(left,y-3,right,y+10),relative=0);y-=23
    if result.get('storage')=='bounded-continuation':
        text(left,78,'서버에서 이어 계산한 결과 · 상태 10분 임시 유지 · 영구 보관 없음',8)
        text(left,61,'입력 지문 '+result['input_fingerprint'],7)
    elif result.get('storage')=='stateless':
        text(left,78,'요청 입력 재계산 · 서버 결과 보관 없음',8)
        text(left,61,'입력 지문 '+result['input_fingerprint'],7)
    else:text(left,70,f"계산 식별자 {result.get('id','local-verification')}",8)
    c.save();return out.getvalue()
