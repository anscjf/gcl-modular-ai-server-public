"""Parcel geometry screening in a metre-based local CRS; local geometry only.

The separate opt-in place-search endpoint may query Photon in live mode.

Boundary provenance remains explicit. The result is not a cadastral, flood or
structural certification. Concave boundaries and interior exclusion rings are
preserved; invalid geometries are rejected instead of silently repaired.
"""
import json
import math
from typing import Literal, Annotated

from fastapi import APIRouter, HTTPException, Header
from pydantic import Field
from pyproj import CRS, Geod, Transformer
from shapely.affinity import rotate, translate
from shapely.geometry import Point, Polygon, box, mapping, shape
from shapely.ops import transform
from shapely.validation import explain_validity

from .schemas import StrictModel
from .place_search import search_places

router = APIRouter(prefix='/api/gis', tags=['Parcel geometry'])
GEOD = Geod(ellps='WGS84')


class PlaceSearchInput(StrictModel):
    query: str = Field(min_length=2, max_length=160)
    source: Literal['demo', 'live'] = 'demo'


@router.post('/geocode')
def geocode_endpoint(p: PlaceSearchInput, mode: Annotated[Literal['demo','live'], Header(alias='X-Gyeop-Mode')]='demo'):
    return search_places(p.query, p.source, mode)


class CoordinateInput(StrictModel):
    latitude: float = Field(ge=33, le=39)
    longitude: float = Field(ge=124, le=132)
    east_m: float = Field(ge=-20000, le=20000)
    north_m: float = Field(ge=-20000, le=20000)


@router.post('/coordinate')
def coordinate_endpoint(p: CoordinateInput):
    crs = CRS.from_proj4(f'+proj=aeqd +lat_0={p.latitude} +lon_0={p.longitude} +datum=WGS84 +units=m +no_defs')
    lon, lat = Transformer.from_crs(crs, 'EPSG:4326', always_xy=True).transform(p.east_m, p.north_m)
    if not (124 <= lon <= 132 and 33 <= lat <= 39):
        raise HTTPException(422, '대한민국 지원 범위 밖의 좌표입니다.')
    return {'latitude': lat, 'longitude': lon, 'external_api_calls': 0}


class ParcelInput(StrictModel):
    latitude: float = Field(default=36.4, ge=33, le=39)
    longitude: float = Field(default=127.4, ge=124, le=132)
    site_width_m: float = Field(default=34, ge=8, le=500)
    site_depth_m: float = Field(default=26, ge=8, le=500)
    setback_m: float = Field(default=3, ge=0, le=30)
    layout: Literal['two', 'eight'] = 'two'
    azimuth_deg: float = Field(default=180, ge=0, lt=360)
    projection_m: float = Field(default=.85, ge=.65, le=1.4)
    east_m: float = Field(default=0, ge=-500, le=500)
    north_m: float = Field(default=0, ge=-500, le=500)
    boundary: dict | None = None
    source_label: str = Field(default='사용자 경계', max_length=120)


def polygon_from_geojson(value):
    """Accept one closed WGS84 Polygon, including holes. No CRS guessing."""
    try:
        encoded = json.dumps(value, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise ValueError('GeoJSON 좌표는 유한한 숫자만 사용 가능합니다.')
    if len(encoded.encode('utf8')) > 180_000:
        raise ValueError('경계 파일은 180 KB 이하로 제한됩니다.')
    if not isinstance(value, dict):
        raise ValueError('GeoJSON 객체가 필요합니다.')
    if 'crs' in value:
        raise ValueError('CRS 지정 파일은 지원하지 않습니다. EPSG:4326 경도·위도로 변환 후 업로드하세요.')
    if value.get('type') == 'FeatureCollection':
        features = value.get('features', [])
        if not isinstance(features, list) or len(features) != 1:
            raise ValueError('필지 1개만 선택하세요. 여러 Feature의 자동 병합은 지원하지 않습니다.')
        value = features[0]
        if isinstance(value, dict) and 'crs' in value:
            raise ValueError('EPSG:4326 경도·위도 좌표만 지원합니다.')
    if isinstance(value, dict) and value.get('type') == 'Feature':
        value = value.get('geometry')
    if not isinstance(value, dict) or value.get('type') != 'Polygon':
        raise ValueError('단일 Polygon만 지원합니다. MultiPolygon은 사용할 필지를 분리하세요.')
    if 'crs' in value:
        raise ValueError('EPSG:4326 경도·위도 좌표만 지원합니다.')
    rings = value.get('coordinates')
    if not isinstance(rings, list) or not 1 <= len(rings) <= 21:
        raise ValueError('외곽 경계 1개와 내부 제외 영역 최대 20개만 지원합니다.')
    count = 0
    for ring in rings:
        if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
            raise ValueError('각 경계는 첫 점과 끝 점이 일치하는 닫힌 선이어야 합니다.')
        count += len(ring)
        if count > 2000:
            raise ValueError('경계 꼭짓점은 총 2,000개 이하로 제한됩니다.')
        for point in ring:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError('좌표는 [경도, 위도]의 2차원 배열이어야 합니다.')
            if any(isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) for n in point):
                raise ValueError('좌표에 유효하지 않은 값이 있습니다.')
            lon, lat = point
            if not (124 <= lon <= 132 and 33 <= lat <= 39):
                raise ValueError('지원 범위 밖의 경계입니다. 대한민국 EPSG:4326 좌표와 좌표 순서를 확인하세요.')
    parcel = shape(value)
    if parcel.is_empty or not parcel.is_valid or parcel.area <= 0:
        raise ValueError('경계 자체 교차 또는 내부 링 오류: ' + explain_validity(parcel))
    return parcel


def analyse_parcel(p: ParcelInput):
    source = '입력 치수 기반 가상 경계'
    geo = polygon_from_geojson(p.boundary) if p.boundary is not None else None
    origin_lon, origin_lat = (geo.centroid.x, geo.centroid.y) if geo is not None else (p.longitude, p.latitude)
    projection = f'+proj=aeqd +lat_0={origin_lat} +lon_0={origin_lon} +datum=WGS84 +units=m +no_defs'
    crs = CRS.from_proj4(projection)
    forward = Transformer.from_crs('EPSG:4326', crs, always_xy=True).transform
    inverse = Transformer.from_crs(crs, 'EPSG:4326', always_xy=True).transform
    if geo is None:
        parcel = box(-p.site_width_m/2, -p.site_depth_m/2, p.site_width_m/2, p.site_depth_m/2)
        geo = transform(inverse, parcel)
    else:
        parcel = transform(forward, geo)
        source = p.source_label or '사용자 GeoJSON'
    xmin, ymin, xmax, ymax = parcel.bounds
    if xmax-xmin > 2000 or ymax-ymin > 2000 or parcel.area > 1_000_000 or parcel.area < 1:
        raise ValueError('필지 분석 범위는 폭·깊이 2 km, 면적 1 m²~1 km²입니다.')
    if not parcel.is_valid:
        raise ValueError('미터 좌표 변환 후 경계 오류가 발생했습니다. 원본 경계를 확인하세요.')
    if p.boundary is not None:
        selected = Point(*forward(p.longitude, p.latitude))
        # A site reference may lie in an exclusion hole or at the centroid of a
        # concave parcel. Neither grants building permission: covers() below
        # still checks the actual parcel, including holes and setbacks.
        exterior = Polygon(parcel.exterior)
        if exterior.distance(selected) > 10 and selected.distance(Point(0, 0)) > 10:
            raise ValueError('선택 좌표와 업로드 경계의 위치가 다릅니다. 경계 중심 좌표를 사용하거나 새 위치에서 치수 경계로 전환하세요.')
    depth = 6 if p.layout == 'two' else 12
    floor = translate(rotate(box(-6, -depth/2, 6, depth/2), 180-p.azimuth_deg, origin=(0, 0)), p.east_m, p.north_m)
    # Conservative outer envelope includes frame and eave, all sides.
    envelope = floor.buffer(max(1.15, p.projection_m), join_style=2)
    usable = parcel.buffer(-p.setback_m, join_style=2)
    fits = not usable.is_empty and usable.covers(envelope)
    outside = envelope.difference(usable)
    clearance = envelope.distance(parcel.boundary) if parcel.covers(envelope) else 0
    # GEOD ring orientation may vary in uploaded files; compute holes explicitly.
    outer_area = abs(GEOD.geometry_area_perimeter(Polygon(geo.exterior))[0])
    holes_area = sum(abs(GEOD.geometry_area_perimeter(Polygon(ring))[0]) for ring in geo.interiors)
    geometry = {'boundary': parcel, 'usable': usable, 'floor': floor, 'envelope': envelope, 'conflict': outside}
    return {
        'status': 'fits' if fits else 'conflict', 'fits': fits,
        'area_m2': round(parcel.area, 2), 'geodesic_area_m2': round(outer_area-holes_area, 2),
        'usable_area_m2': round(usable.area, 2), 'minimum_boundary_clearance_m': round(clearance, 3),
        'conflict_area_m2': round(outside.area, 3), 'footprint_area_m2': floor.area,
        'origin': {'latitude': origin_lat, 'longitude': origin_lon},
        'bounds_m': [xmin, ymin, xmax, ymax],
        'geometry': {key: mapping(value) for key, value in geometry.items()},
        'boundary_geojson': mapping(geo),
        'envelope_geojson': mapping(transform(inverse, envelope)),
        'parameters': p.model_dump(exclude={'boundary'}),
        'source': source, 'source_kind': 'uploaded' if p.boundary else 'dimensions',
        'coordinate_system': {'input': 'EPSG:4326', 'calculation': projection, 'units': 'm', 'axis': 'east, north'},
        'checks': [
            {'name': '필지·돌출부·이격거리', 'status': 'pass' if fits else 'fail'},
            {'name': '경계 출처', 'status': 'user_supplied' if p.boundary else 'assumed'},
            {'name': '지적·측량 정확도', 'status': 'not_verified'},
            {'name': '침수·지반·주변 차폐', 'status': 'not_connected'},
        ],
        'external_api_calls': 0,
        'location_reference_policy': '외곽 링 내부·10 m 이내 또는 경계 중심 10 m 이내. 배치 적합 판정과 별도.',
        'limitations': ['평면 배치와 입력 이격거리 검토. 법정 이격거리 자동 판정 미포함.',
                        '내부 제외 영역을 포함한 경계 검사. 항공영상·지적도·침수지도 미연결.',
                        '음의 버퍼로 분리된 가용 영역도 그대로 반영. 구조 안전·3차원 지형 검토 별도.'],
    }


class BoundaryOriginInput(StrictModel):
    boundary: dict


@router.post('/boundary-origin')
def boundary_origin_endpoint(payload: BoundaryOriginInput):
    """Validate an upload before replacing the selected site's coordinates."""
    try:
        geo = polygon_from_geojson(payload.boundary)
        origin = geo.centroid
        result = analyse_parcel(ParcelInput(latitude=origin.y, longitude=origin.x, boundary=payload.boundary))
        return {'origin': result['origin'], 'external_api_calls': 0}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post('/parcel')
def parcel_endpoint(payload: ParcelInput):
    try:
        return analyse_parcel(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
