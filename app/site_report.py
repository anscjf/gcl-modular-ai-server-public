"""Geographic evidence intake. Coarse DEM is never interpreted as parcel survey."""
import math,json,time,hashlib,os
import httpx
from pyproj import Geod
from .design_ai import ROOT,fit,weather
from .engine import site_check
from .schemas import ProjectInput

def report(p,allow_network=True):
    geo=Geod(ellps='WGS84');coords=[]
    for dx,dy in [(0,0),(-90,0),(90,0),(0,-90),(0,90)]:
        lon,lat,_=geo.fwd(p.longitude,p.latitude,math.degrees(math.atan2(dx,dy)),math.hypot(dx,dy));coords.append((lat,lon))
    key=hashlib.sha256(json.dumps(coords).encode()).hexdigest()[:20];cache=ROOT/'data'/'geography';cache.mkdir(exist_ok=True)
    file=cache/(key+'.json');dem={'status':'unavailable','source':'Copernicus GLO-90 via Open-Meteo','resolution_m':90,'url':'https://open-meteo.com/en/docs/elevation-api'}
    if not allow_network:
        dem.update(status='demo_not_requested',message='데모 모드 · 외부 DEM 조회 생략')
    elif file.exists() and time.time()-file.stat().st_mtime<86400*30:dem=json.loads(file.read_text(encoding='utf8'));dem['cached']=True
    else:
        try:
            params={'latitude':','.join(str(c[0]) for c in coords),'longitude':','.join(str(c[1]) for c in coords)}
            api_key=os.getenv('OPEN_METEO_API_KEY')
            url='https://customer-api.open-meteo.com/v1/elevation' if api_key else 'https://api.open-meteo.com/v1/elevation'
            if api_key:params['apikey']=api_key
            response=httpx.get(url,params=params,timeout=12);response.raise_for_status();values=response.json()['elevation']
            if len(values)!=5 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):raise ValueError('Invalid DEM')
            slope=math.degrees(math.atan(math.hypot((values[2]-values[1])/180,(values[4]-values[3])/180)))
            dem.update(status='available',elevation_m=values[0],regional_slope_deg=round(slope,2),samples=[{'latitude':c[0],'longitude':c[1],'elevation_m':v} for c,v in zip(coords,values)],fetched_at=time.time(),cached=False)
            file.write_text(json.dumps(dem,ensure_ascii=False),encoding='utf8')
        except (httpx.HTTPError,KeyError,ValueError) as exc:dem['message']='DEM 수신 실패. 현장 고도·경사를 확인하세요.'
    pr=ProjectInput(name='부지 검토',layout=p.layout,latitude=p.latitude,longitude=p.longitude,site_width_m=p.site_width_m,site_depth_m=p.site_depth_m,setback_m=p.setback_m,azimuth_deg=p.azimuth_deg)
    geometry=site_check(pr);geometry['fits']=fit(p,p.azimuth_deg,p.projection_m)<=0
    _,_,distance=geo.inv(p.longitude,p.latitude,weather()['meta']['longitude'],weather()['meta']['latitude'])
    return {'parameters':p.model_dump(),'created_at':time.time(),'geometry':geometry,'dem':dem,'weather_distance_km':round(distance/1000,1),'latitude':p.latitude,'longitude':p.longitude,'summer_noon_altitude':round(90-p.latitude+23.44,1),'winter_noon_altitude':round(90-p.latitude-23.44,1),'weather':'대전 표준기상년을 비교 기준으로 사용. 대상지 현장 기상 아님.','checks':[{'name':'외곽·이격거리','status':'screened' if geometry['fits'] else 'fail'},{'name':'주변 180 m 지형','status':dem['status']},{'name':'지적경계·부지 내부 경사','status':'survey_required'},{'name':'침수·지반·풍압·적설','status':'not_verified'},{'name':'주변 건물·수목 음영','status':'not_verified'}],'limitations':['90 m DEM의 지역 경사는 12 m 모듈 부지의 경사·기초 높이를 결정할 수 없습니다.','부지 외곽은 입력 치수의 직사각형입니다. 지적·측량 경계가 아닙니다.','남중고도는 하지·동지 태양시 정오 기하값입니다.','입지 적합·인허가·구조 안전 확정 보고서가 아닙니다.'],'attribution':'Copernicus DEM GLO-90 / Open-Meteo. 무료 API는 비상업 용도; 상업 운영은 계약 키 설정.'}
