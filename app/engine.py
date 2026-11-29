"""Transparent screening calculations. No structural certification or trained model."""
import math
from datetime import datetime, timezone
from shapely.geometry import Polygon, box, mapping
from shapely.affinity import rotate, translate
from .schemas import ProjectInput

VERSION='screening-1.0.0'
PROFILES=[
    dict(id='seasonal',name='계절 균형',projection=.85,drop=.10),
    dict(id='summer',name='차양 우선',projection=1.15,drop=.35),
    dict(id='daylight',name='채광 우선',projection=.65,drop=.08),
]

def dewpoint(temp, rh):
    q=math.log(rh/100)+17.62*temp/(243.12+temp)
    return 243.12*q/(17.62-q)

def solar_vector(latitude, declination, hour):
    lat,dec,ha=map(math.radians,(latitude,declination,(hour-12)*15))
    return (-math.cos(dec)*math.sin(ha),math.cos(lat)*math.sin(dec)-math.sin(lat)*math.cos(dec)*math.cos(ha),math.sin(lat)*math.sin(dec)+math.cos(lat)*math.cos(dec)*math.cos(ha))

def shade_fraction(latitude, azimuth, projection, drop, declination):
    """Continuous horizontal eave section; direct sun, 5 solar hours, incidence weighted."""
    a=math.radians(azimuth);nx,ny=math.sin(a),math.cos(a)
    numerator=denominator=0; samples=[]
    for hour in [9,10.5,12,13.5,15]:
        sx,sy,sz=solar_vector(latitude,declination,hour);inc=sx*nx+sy*ny
        if inc<=0 or sz<=0:
            samples.append({'hour':hour,'blocked':None});continue
        # Window bottom 1.2m, top 2.95m; eave rear edge 3.4m.
        shadow_line=3.4-drop-projection*sz/inc
        fraction=max(0,min(1,(2.95-shadow_line)/1.75))
        numerator+=fraction*inc;denominator+=inc;samples.append({'hour':hour,'blocked':round(fraction,4)})
    return (numerator/denominator if denominator else None),samples

def site_geometry(p):
    if p.boundary:
        kx=111320*math.cos(math.radians(p.latitude));ky=111320
        return Polygon([((lon-p.longitude)*kx,(lat-p.latitude)*ky) for lon,lat in p.boundary])
    return box(-p.site_width_m/2,-p.site_depth_m/2,p.site_width_m/2,p.site_depth_m/2)

def footprint(p, azimuth):
    depth=6 if p.layout=='two' else 12
    shape=rotate(box(-6,-depth/2,6,depth/2),180-azimuth,origin=(0,0))
    center=site_geometry(p).centroid
    return translate(shape,center.x,center.y)

def site_check(p):
    site=site_geometry(p);usable=site.buffer(-p.setback_m)
    # Roof projection included in clearance, not just the occupied floor footprint.
    plan=footprint(p,p.azimuth_deg);roof=plan.buffer(1.15,join_style=2)
    fits=not usable.is_empty and usable.covers(roof)
    issues=[]
    if not fits:issues.append('지붕 돌출과 이격거리를 포함한 외곽이 부지 안에 들어오지 않습니다.')
    if p.slope_deg is None:issues.append('경사 자료가 없습니다. 측량 또는 DEM 확인이 필요합니다.')
    elif p.slope_deg>5:issues.append('입력 경사가 5°를 넘습니다. 정지·기초 계획을 검토하세요. 5°는 서비스 선별 기준입니다.')
    if p.flood_status=='unknown':issues.append('침수위험 자료가 확인되지 않았습니다.')
    elif p.flood_status=='flagged':issues.append('침수위험이 표시된 부지입니다. 입지 검토가 우선입니다.')
    issues.append('주변 건물·수목 그림자는 미반영입니다.')
    return {'area_m2':round(site.area,1),'fits':fits,'status':'review' if fits else 'does_not_fit',
            'boundary_xy':list(site.exterior.coords),'footprint_xy':list(plan.exterior.coords),
            'roof_xy':list(roof.exterior.coords),'issues':issues,'slope_deg':p.slope_deg,'flood_status':p.flood_status,
            'geometry_source':'입력 GeoJSON' if p.boundary else '입력 치수로 만든 직사각형',
            'terrain_source':'사용자 입력' if p.slope_deg is not None else '미확인'}

def loads(p, blocked):
    floors=1 if p.layout=='two' else 2;depth=6 if floors==1 else 12
    area=12*depth*floors;wall_area=2*(12+depth)*3.3*floors
    glazing=wall_area*.35;opaque=wall_area-glazing;roof=12*depth
    ua=opaque*p.wall_u+glazing*p.window_u+roof*p.roof_u+roof*p.floor_u
    flow=p.occupants*p.ventilation_m3h_person;vent_ua=.33*flow*(1-p.erv_efficiency)
    winter=(ua+vent_ua)*max(0,p.indoor_winter_c-p.winter_outdoor_c)/1000
    # Explicit simplified design-hour sensible load. No latent load/equipment sizing.
    south_glazing=12*3.3*floors*.35
    summer=((ua+vent_ua)*max(0,p.summer_outdoor_c-p.indoor_summer_c)+south_glazing*500*.45*(1-blocked)+p.occupants*70+area*8)/1000
    return {'heating_sensible_kw':round(winter,2),'cooling_sensible_kw':round(summer,2),'ventilation_m3h':round(flow),'area_m2':area,
            'assumptions':{'glazing_ratio':.35,'incident_solar_w_m2':500,'shgc':.45,'occupant_sensible_w':70,'equipment_w_m2':8,'latent_load_included':False}}

def analyze(payload, priority='balanced', progress=lambda *args:None):
    p=ProjectInput.model_validate(payload);progress('site',15,'부지 경계와 이격거리 계산')
    site=site_check(p);progress('physics',35,'태양고도·차양·현열부하 계산')
    candidates=[]
    for profile in PROFILES:
        summer,summer_samples=shade_fraction(p.latitude,p.azimuth_deg,profile['projection'],profile['drop'],23.44)
        winter,winter_samples=shade_fraction(p.latitude,p.azimuth_deg,profile['projection'],profile['drop'],-23.44)
        valid_sun=summer is not None and winter is not None
        score=None
        if valid_sun:
            weights={'balanced':(.5,.5),'summer':(.8,.2),'winter':(.2,.8)}[priority]
            score=round(100*(summer*weights[0]+(1-winter)*weights[1]),1)
        candidates.append({**profile,'eligible':site['fits'] and valid_sun,'score':score,
            'summer_shade_pct':round(summer*100,1) if summer is not None else None,
            'winter_admission_pct':round((1-winter)*100,1) if winter is not None else None,
            'chord_angle_deg':round(math.degrees(math.atan2(profile['drop'],profile['projection']-.48)),1),
            'solar_samples':{'summer':summer_samples,'winter':winter_samples},
            'loads':loads(p,summer or 0),'facade_area_m2':round(2*(12+(6 if p.layout=='two' else 12))*3.3*(1 if p.layout=='two' else 2),1),
            'internal_interface_skin_count':0,'footprint_xy':site['footprint_xy']})
    progress('search',65,'계절별 가중치로 후보 비교')
    eligible=[c for c in candidates if c['eligible']]
    eligible.sort(key=lambda c:c['score'],reverse=True)
    for c in candidates:
        c['pareto']=c['eligible'] and not any(o['eligible'] and o['summer_shade_pct']>=c['summer_shade_pct'] and o['winter_admission_pct']>=c['winter_admission_pct'] and (o['summer_shade_pct']>c['summer_shade_pct'] or o['winter_admission_pct']>c['winter_admission_pct']) for o in candidates)
    progress('operations',80,'입력 온습도에서 이슬점 계산')
    dew=dewpoint(p.indoor_winter_c,p.indoor_rh)
    surface=p.indoor_winter_c-p.wall_u*(p.indoor_winter_c-p.winter_outdoor_c)*.13
    progress('report',90,'입력 조건·계산 가정·결과 정리')
    return {'engine_version':VERSION,'project':p.model_dump(),'priority':priority,'site':site,'candidates':candidates,
        'recommended_id':eligible[0]['id'] if eligible else None,
        'condensation':{'dewpoint_c':round(dew,2),'wall_surface_estimate_c':round(surface,2),'margin_c':round(surface-dew,2),'method':'평면 벽체 정상상태 1D 근사, 열교·누기·수분 이동 미반영'},
        'pipeline':[{'id':k,'name':n} for k,n in [('site','부지 검토'),('physics','물리 계산'),('search','후보 비교'),('operations','운영 기준'),('report','결과서')]],
        'sources':[{'name':'부지·설계 조건','status':'example' if p.source=='example' else 'manual','description':'예시 입력' if p.source=='example' else '사용자 입력'},
                   {'name':'기상청·V-World·DEM·침수지도','status':'not_connected','description':'이 작업에 사용하지 않음'},
                   {'name':'주변 음영·바람장미','status':'not_computed','description':'관측 시계열·주변 형상 필요'}],
        'limitations':['차양은 연속 차양 단면 근사이며 이전 Blender 메시 일사 검사와 별개입니다.','대표일의 5개 태양시만 계산합니다. 연간 에너지 절감률이 아닙니다.','현열부하는 가정값을 사용한 선별 계산입니다. 잠열·침기·설비 용량을 확정하지 않습니다.','경사·침수·주변 음영 확인 전 입지 적합을 확정하지 않습니다.','구조 내력·방화·피난·결로 방지 성능은 별도 설계 검토 대상입니다.'],
        'search_method':'3개 사전 정의 후보의 결정론적 탐색. 학습 대리모델과 LLM은 사용하지 않습니다.'}

def assess_telemetry(reading, now=None):
    now=now or datetime.now(timezone.utc);timestamp=reading['measured_at']
    if isinstance(timestamp,str):timestamp=datetime.fromisoformat(timestamp.replace('Z','+00:00'))
    if timestamp.tzinfo is None:timestamp=timestamp.replace(tzinfo=timezone.utc)
    stale=(now-timestamp).total_seconds()>1800
    dew=dewpoint(reading['indoor_c'],reading['indoor_rh']);surface=reading.get('surface_c')
    margin=None if surface is None else surface-dew
    status='stale' if stale else 'unknown' if margin is None else 'risk' if margin<=0 else 'watch' if margin<2 else 'normal'
    advice=[]
    if stale:advice.append('최근 30분 이내 측정값을 확인하세요. 현재 상태를 판정하지 않습니다.')
    elif surface is None:advice.append('표면온도 센서가 없어 결로 위험을 판정할 수 없습니다.')
    elif margin<=0:advice.append('측정 표면온도가 이슬점 이하입니다. 표면 수분·누기·제습 상태를 점검하세요.')
    elif margin<2:advice.append('표면온도와 이슬점 차가 2℃ 미만입니다. 추세와 환기 상태를 확인하세요.')
    else:advice.append('현재 측정 지점의 표면온도가 이슬점보다 높습니다.')
    if not stale and reading.get('co2_ppm') is not None and reading['co2_ppm']>1000:advice.append('CO₂가 서비스 점검 기준 1,000 ppm을 넘었습니다. 재실·환기 상태를 점검하세요.')
    return {'status':status,'dewpoint_c':round(dew,2),'margin_c':None if margin is None else round(margin,2),'advice':advice,'stale':stale,'automatic_control':False}
