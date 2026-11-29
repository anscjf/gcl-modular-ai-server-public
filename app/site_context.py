"""Bounded, opt-in site statistics. Research APIs; not survey or code design loads."""
import calendar
from contextlib import contextmanager
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Header
from pydantic import Field, model_validator
from pyproj import Geod
from .schemas import StrictModel

router = APIRouter(prefix='/api/sites', tags=['Site context'])
CACHE_PATH = Path(__file__).resolve().parents[1] / 'data/gis/site-context.sqlite'
TTL = 30 * 86400
CACHE_MAX_RECORDS = 1000
MAX_DAILY_BATCHES = 300
INFLIGHT_TTL = 120
UA = 'ModularAIResearch/1.0 (local educational architectural site screening)'
WEATHER_URL = 'https://archive-api.open-meteo.com/v1/archive'
OSM_URL = 'https://overpass-api.de/api/interpreter'
VARIABLES = {'temperature_2m_mean': ('temperature_mean_c', 'mean', '°C'),
             'precipitation_sum': ('precipitation_mm', 'sum', 'mm'),
             'snowfall_sum': ('snowfall_cm', 'sum', 'cm'),
             'wind_speed_10m_max': ('wind_max_ms', 'max', 'm/s')}
VALUE_BOUNDS = {'temperature_2m_mean': (-100, 70), 'precipitation_sum': (0, 3000),
                'snowfall_sum': (0, 2000), 'wind_speed_10m_max': (0, 150)}


class ContextInput(StrictModel):
    latitude: float = Field(ge=33, le=39, allow_inf_nan=False)
    longitude: float = Field(ge=124, le=132, allow_inf_nan=False)
    radius_m: int = Field(default=300, ge=50, le=300)
    year: int = Field(default_factory=lambda: date.today().year - 1, ge=1940)

    @model_validator(mode='after')
    def completed_year(self):
        if self.year >= date.today().year:
            raise ValueError('완료된 연도만 조회 가능')
        return self


@contextmanager
def _db():
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CACHE_PATH, timeout=3)
    try:
        db.execute('CREATE TABLE IF NOT EXISTS context_cache (key TEXT PRIMARY KEY, expires REAL NOT NULL, data TEXT NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS context_cache_expiry ON context_cache(expires)')
        db.execute('CREATE TABLE IF NOT EXISTS context_gate (id INTEGER PRIMARY KEY, next_at REAL NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS context_quota (day INTEGER PRIMARY KEY, batches INTEGER NOT NULL)')
        now=time.time()
        db.execute('DELETE FROM context_cache WHERE expires<=?', (now,))
        # Preserve in-flight leases. Bound public cache growth without
        # discarding a pending request and allowing a duplicate provider call.
        count=db.execute('SELECT count(*) FROM context_cache').fetchone()[0]
        if count>CACHE_MAX_RECORDS:
            db.execute('DELETE FROM context_cache WHERE key IN (SELECT key FROM context_cache WHERE expires>? ORDER BY expires LIMIT ?)', (now+INFLIGHT_TTL, count-CACHE_MAX_RECORDS))
        db.execute('DELETE FROM context_quota WHERE day<?', (int(now//86400),))
        db.commit()
        with db:
            yield db
    finally:
        db.close()


def _fingerprint(p):
    return hashlib.sha256(json.dumps(p.model_dump(), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _source(name, url, policy, attribution):
    return {'name': name, 'url': url, 'policy_url': policy, 'attribution': attribution}


def _empty(p):
    return {
        'input': p.model_dump(), 'input_fingerprint': _fingerprint(p),
        'climate': {'status': 'unavailable', 'monthly': [], 'annual': None,
                    'period': {'start': f'{p.year}-01-01', 'end': f'{p.year}-12-31'},
                    'coverage': {'expected_days': 366 if calendar.isleap(p.year) else 365, 'received_days': 0},
                    'source': _source('Open-Meteo / ERA5', 'https://open-meteo.com/en/docs/historical-weather-api', 'https://open-meteo.com/en/terms', 'Open-Meteo · Copernicus ERA5 · CC BY 4.0'),
                    'limitations': ['재분석 격자 기상 · 현장 관측값 아님', 'ERA5 약 25 km 격자 · 주변 건물·수목 미반영', '법정 설계풍속·설계적설량 아님', '현재 대전 TMY 에너지 계산과 별도 자료']},
        'surroundings': {'status': 'unavailable', 'counts': None, 'period': None,
                         'coverage': {'radius_m': p.radius_m, 'completeness': 'unknown'},
                         'source': _source('OpenStreetMap / Overpass', 'https://www.openstreetmap.org/copyright', 'https://dev.overpass-api.de/overpass-doc/en/preface/commons.html', '© OpenStreetMap contributors · ODbL'),
                         'limitations': ['OSM 등록 객체 수 · 실제 건물·도로 전수 통계 아님', '도로는 분할 선 객체 수 · 도로 개수·길이 아님', '녹지·수계는 태그 기반 객체 수 · 면적·침수 위험 아님', '객체의 반경 교차 조건 집계 · 주변 높이·음영 미검증']},
        'elevation': {'status': 'unavailable', 'elevation_m': None, 'source': 'Open-Meteo archive elevation / Copernicus DEM', 'resolution_m': 90, 'limitations': ['기상 보정용 지형 고도 · 측량·기초 설계용 아님']},
        'unknown': ['지적·용도지역·인허가', '인구·재학생 수', '침수위·지반', '건물 높이·수목 음영', '부지 내부 측량 경사'],
        'errors': [], 'cached': False, 'external_api_calls': 0,
    }


def _aggregate(rows, expected):
    out = {'expected_days': expected, 'valid_days': {}}
    for field, (key, operation, _) in VARIABLES.items():
        values = [r[field] for r in rows if r[field] is not None]
        out['valid_days'][key] = len(values)
        # Incomplete totals/means/extremes must not masquerade as a full period.
        out[key] = round((sum(values)/len(values) if operation == 'mean' else sum(values) if operation == 'sum' else max(values)), 2) if len(values) == expected else None
    return out


def _weather(data, p):
    for field, low, high in [('latitude', -90, 90), ('longitude', -180, 180)]:
        value = data.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError('기상 격자 좌표 오류')
    _,_,grid_distance=Geod(ellps='WGS84').inv(p.longitude,p.latitude,data['longitude'],data['latitude'])
    if grid_distance>75000:
        raise ValueError('요청 대상지와 기상 격자 불일치')
    daily = data.get('daily'); units = data.get('daily_units')
    if not isinstance(daily, dict) or not isinstance(units, dict):
        raise ValueError('기상 응답 형식 오류')
    days = daily.get('time')
    if not isinstance(days, list) or not days or len(days) > 366 or len(set(days)) != len(days):
        raise ValueError('기상 날짜 형식 오류')
    for field, (_, _, unit) in VARIABLES.items():
        if units.get(field) != unit or not isinstance(daily.get(field), list) or len(daily[field]) != len(days):
            raise ValueError('기상 단위·관측 길이 오류')
    rows = []
    for i, text in enumerate(days):
        day = date.fromisoformat(text)
        if day.year != p.year: raise ValueError('요청 연도와 기상 자료 불일치')
        row = {'month': day.month}
        for field in VARIABLES:
            v = daily[field][i]
            low,high=VALUE_BOUNDS[field]
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low<=v<=high):
                raise ValueError('기상 값 형식 오류')
            row[field] = v
        rows.append(row)
    monthly = [{'month': m, **_aggregate([r for r in rows if r['month'] == m], calendar.monthrange(p.year, m)[1])} for m in range(1, 13)]
    annual = _aggregate(rows, 366 if calendar.isleap(p.year) else 365)
    return {'status': 'available' if all(v == annual['expected_days'] for v in annual['valid_days'].values()) else 'partial', 'monthly': monthly, 'annual': annual,
            'coverage': {'expected_days': annual['expected_days'], 'received_days': len(rows), 'valid_days': annual['valid_days'], 'grid_resolution_km': 25},
            'grid': {'latitude': data.get('latitude'), 'longitude': data.get('longitude')}, 'model': 'ERA5'}


def _query(p):
    around = f'(around:{p.radius_m},{p.latitude},{p.longitude})'
    return f'''[out:json][timeout:15][maxsize:16777216];
nwr[building][building!="no"]{around}->.buildings;
way[highway]{around}->.roads;
(nwr[landuse~"^(forest|grass|meadow|recreation_ground)$"]{around};nwr[leisure="park"]{around};nwr[natural~"^(wood|grassland)$"]{around};)->.green;
(nwr[natural="water"]{around};nwr[waterway]{around};)->.water;
.buildings out count; .roads out count; .green out count; .water out count;'''


def _surroundings(data):
    # A timeout may return partial elements plus a remark. Discard all counts.
    if data.get('remark'): raise ValueError('지도 공급자 부분 응답')
    elements = data.get('elements')
    if not isinstance(elements, list) or len(elements) != 4:
        raise ValueError('지도 집계 응답 형식 오류')
    counts = {}
    for key, item in zip(['buildings', 'road_segments', 'green_features', 'water_features'], elements):
        if not isinstance(item, dict) or item.get('type') != 'count': raise ValueError('지도 집계 타입 오류')
        tags = item.get('tags', {})
        vals = [str(tags.get(k, '')) for k in ['nodes', 'ways', 'relations', 'total']]
        if not all(v.isdigit() and len(v) < 10 for v in vals): raise ValueError('지도 집계 수치 오류')
        nums = list(map(int, vals))
        if sum(nums[:3]) != nums[3]: raise ValueError('지도 집계 합계 오류')
        counts[key] = nums[3]
    timestamp = (data.get('osm3s') or {}).get('timestamp_osm_base')
    if timestamp is not None:
        if not isinstance(timestamp, str) or len(timestamp) > 40: raise ValueError('지도 자료 시점 오류')
        datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
    return {'status': 'available', 'counts': counts, 'period': {'osm_snapshot': timestamp}, 'snapshot_missing': not bool(timestamp)}


def _json_request(method, url, **kwargs):
    # One request per provider, no redirects, retries, paid keys or raw-body logs.
    if (method,url) not in {('GET',WEATHER_URL),('POST',OSM_URL)}:
        raise ValueError('허용되지 않은 공급자 요청')
    deadline=time.monotonic()+25
    with httpx.Client(timeout=httpx.Timeout(10, connect=5), headers={'User-Agent': UA}, follow_redirects=False) as client:
        with client.stream(method, url, **kwargs) as response:
            response.raise_for_status()
            chunks = []; size = 0
            for chunk in response.iter_bytes():
                if time.monotonic()>deadline: raise ValueError('공급자 전체 수신 시간 초과')
                size += len(chunk)
                if size > 1_000_000: raise ValueError('공급자 응답 크기 초과')
                chunks.append(chunk)
    data = json.loads(b''.join(chunks))
    if not isinstance(data, dict): raise ValueError('공급자 응답 형식 오류')
    return data


def context(p, mode='demo'):
    result = _empty(p); result['mode'] = mode
    key = result['input_fingerprint']; now = time.time()
    try:
        with _db() as db:
            row = db.execute('SELECT data FROM context_cache WHERE key=? AND expires>?', (key, now)).fetchone()
            if row:
                cached = json.loads(row[0])
                if cached.get('input') == p.model_dump():
                    cached.update(mode=mode, cached=True, external_api_calls=0)
                    return cached
            if mode == 'demo':
                result['message'] = '데모 모드 · 해당 좌표의 검증된 저장 통계 없음'
                return result
            if os.getenv('MODULAR_DEPLOYMENT_USE', 'research') != 'research':
                result['errors'].append({'component': 'providers', 'code': 'research_only', 'message': '공개 연구용 공급자 비활성 · 상용 공급 계약 또는 자체 서버 필요'})
                return result
            # Persist an in-flight lease so another worker cannot duplicate calls.
            db.execute('BEGIN IMMEDIATE')
            lease = db.execute('SELECT data FROM context_cache WHERE key=? AND expires>?', (key, now)).fetchone()
            if lease:
                cached = json.loads(lease[0]); cached.update(mode=mode, cached=True, external_api_calls=0); return cached
            gate = db.execute('SELECT next_at FROM context_gate WHERE id=1').fetchone()
            if gate and now < gate[0]:
                result['errors'].append({'component': 'providers', 'code': 'rate_limited', 'message': '공개 자료 조회 대기 · 3초 후 재시도'})
                return result
            day=int(now//86400)
            quota=db.execute('SELECT batches FROM context_quota WHERE day=?',(day,)).fetchone()
            if quota and quota[0]>=MAX_DAILY_BATCHES:
                result['errors'].append({'component':'providers','code':'daily_limit','message':'공개 자료 일일 조회 상한 도달 · 저장된 자료 사용 가능'})
                return result
            db.execute('INSERT INTO context_quota VALUES (?,1) ON CONFLICT(day) DO UPDATE SET batches=batches+1',(day,))
            pending = {**result, 'message': '동일 대상지 조회 진행 중', 'pending': True}
            db.execute('INSERT OR REPLACE INTO context_cache VALUES (?,?,?)', (key, now + INFLIGHT_TTL, json.dumps(pending, ensure_ascii=False)))
            db.execute('INSERT OR REPLACE INTO context_gate VALUES (1,?)', (now + 3,)); db.commit()
    except (sqlite3.Error, OSError, ValueError):
        result['errors'].append({'component': 'cache', 'code': 'cache_unavailable', 'message': '캐시 사용 불가 · 외부 호출 생략'})
        return result
    params = {'latitude': p.latitude, 'longitude': p.longitude, 'start_date': f'{p.year}-01-01', 'end_date': f'{p.year}-12-31',
              'daily': ','.join(VARIABLES), 'timezone': 'Asia/Seoul', 'wind_speed_unit': 'ms', 'models': 'era5'}
    for component, method, url, kwargs in [('climate', 'GET', WEATHER_URL, {'params': params}), ('surroundings', 'POST', OSM_URL, {'data': {'data': _query(p)}})]:
        result['external_api_calls'] += 1
        try:
            data = _json_request(method, url, **kwargs)
            result[component].update(_weather(data, p) if component == 'climate' else _surroundings(data))
            result[component]['fetched_at'] = datetime.now(timezone.utc).isoformat()
            if component == 'climate':
                elevation = data.get('elevation')
                if isinstance(elevation, (int, float)) and not isinstance(elevation, bool) and math.isfinite(elevation) and -500<=elevation<=9000:
                    result['elevation'].update(status='available', elevation_m=elevation)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            result['errors'].append({'component': component, 'code': 'provider_unavailable', 'message': '공개 자료 수신 실패 · 값 미산정'})
    result['created_at'] = datetime.now(timezone.utc).isoformat()
    # Failed queries have a short negative cache; successful data lasts 30 days.
    expires = now + (300 if result['errors'] else TTL)
    try:
        with _db() as db:
            db.execute('INSERT OR REPLACE INTO context_cache VALUES (?,?,?)', (key, expires, json.dumps(result, ensure_ascii=False)))
    except (sqlite3.Error, OSError):
        result['errors'].append({'component': 'cache', 'code': 'cache_write_failed', 'message': '조회 완료 · 캐시 저장 실패'})
    return result


@router.post('/context')
def site_context_endpoint(p: ContextInput, mode: Annotated[Literal['demo', 'live'], Header(alias='X-Gyeop-Mode')]='demo'):
    from .site_evidence import store_context
    return store_context(context(p, mode))


@router.get('/evidence/{identity}')
def site_evidence_endpoint(identity: str, sha256: str):
    from .site_evidence import SiteEvidenceRef, load_context
    from fastapi import HTTPException
    try:reference=SiteEvidenceRef(id=identity,sha256=sha256)
    except ValueError:raise HTTPException(422,'부지 근거 식별자·해시 확인 필요')
    return load_context(reference)
