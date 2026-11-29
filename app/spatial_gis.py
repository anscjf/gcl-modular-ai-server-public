"""Parcel screening of the actual SpatialPlan footprint in local metre coordinates.

This adapter shares the existing GIS boundary validation and projection policy.
Only the footprint-dependent results are replaced; no fixed two/eight-module
geometry, cost, FEM, or environmental results are transferred to a new plan.
"""
from fastapi import APIRouter, HTTPException
from pydantic import Field
from pyproj import CRS, Transformer
from shapely.affinity import rotate, translate
from shapely.geometry import box, mapping, shape
from shapely.ops import transform, unary_union

from .gis_workspace import ParcelInput, analyse_parcel
from .schemas import StrictModel
from .spatial_design import Conditions, SpatialPlan, bounds, entry_box, fingerprint

router = APIRouter(prefix='/api/spatial', tags=['Spatial parcel geometry'])

# A conservative screening envelope, not a measured facade quantity. It covers
# the procedural roof overhangs (0.4/0.65 m), fins and foundation/entry steps.
# Entry covers can project farther and are included separately below.
OUTER_BUFFER_M = 1.15
ENTRY_COVER_WIDTH_M = 2.4


class SpatialParcelInput(StrictModel):
    plan: SpatialPlan
    conditions: Conditions
    latitude: float = Field(default=36.4, ge=33, le=39, strict=True)
    longitude: float = Field(default=127.4, ge=124, le=132, strict=True)
    azimuth_deg: float = Field(default=180, ge=0, lt=360, strict=True)
    east_m: float = Field(default=0, ge=-500, le=500, strict=True)
    north_m: float = Field(default=0, ge=-500, le=500, strict=True)
    boundary: dict | None = None
    source_label: str = Field(default='사용자 경계', max_length=120)


def entry_cover(module, entry, depth):
    """Actual 2.4 m-wide entry roof projection used by spatial-geometry.js."""
    x0, z0, x1, z1 = bounds(module)
    half = ENTRY_COVER_WIDTH_M / 2
    if entry.side in ('north', 'south'):
        x = x0 + (x1-x0) * entry.position_ratio
        return box(x-half, z1, x+half, z1+depth) if entry.side == 'north' else box(x-half, z0-depth, x+half, z0)
    z = z0 + (z1-z0) * entry.position_ratio
    return box(x1, z-half, x1+depth, z+half) if entry.side == 'east' else box(x0-depth, z-half, x0, z+half)


def analyse_spatial_parcel(p: SpatialParcelInput):
    plan, conditions = p.plan, p.conditions
    count = len(plan.modules)
    storeys = max(module.floor for module in plan.modules) + 1
    if count != conditions.module_count:
        raise ValueError('요청 모듈 수와 설계 모듈 수 불일치')
    if storeys > conditions.max_storeys:
        raise ValueError('요청 최대 층수 초과')

    # Reuse the exact CRS, GeoJSON/holes, selected-location and parcel-size checks.
    # This temporary fixed-plan result never leaves this function: all values
    # dependent on its old footprint are replaced below.
    result = analyse_parcel(ParcelInput(
        latitude=p.latitude, longitude=p.longitude,
        site_width_m=conditions.site_width_m, site_depth_m=conditions.site_depth_m,
        setback_m=conditions.setback_m, boundary=p.boundary, source_label=p.source_label,
        azimuth_deg=p.azimuth_deg, east_m=p.east_m, north_m=p.north_m,
    ))
    parcel = shape(result['geometry']['boundary'])
    usable = shape(result['geometry']['usable'])
    projection = result['coordinate_system']['calculation']
    inverse = Transformer.from_crs(CRS.from_proj4(projection), 'EPSG:4326', always_xy=True).transform

    # DSL +x is east and +z is north at azimuth=180. Rotation occurs around the
    # authored origin before a placement offset, exactly as the original GIS API.
    angle = 180 - p.azimuth_deg

    def placed(geometry):
        return translate(rotate(geometry, angle, origin=(0, 0)), p.east_m, p.north_m)

    ground = [module for module in plan.modules if module.floor == 0]
    footprint = unary_union([box(*bounds(module)) for module in ground])
    by_id = {module.id: module for module in plan.modules}
    entry_spaces = unary_union([
        box(*entry_box(by_id[entry.module_id], entry, plan.circulation.width_m))
        for entry in plan.circulation.entries
    ])
    entry_roofs = unary_union([
        entry_cover(by_id[entry.module_id], entry, plan.circulation.width_m)
        for entry in plan.circulation.entries
    ])
    local_envelope = unary_union([
        footprint.buffer(OUTER_BUFFER_M, join_style=2), entry_roofs, entry_spaces,
    ])
    floor, envelope = placed(footprint), placed(local_envelope)
    entries, canopies = placed(entry_spaces), placed(entry_roofs)
    fits = not usable.is_empty and usable.covers(envelope)
    outside = envelope.difference(usable)
    clearance = envelope.distance(parcel.boundary) if parcel.covers(envelope) else 0.0

    # A translated/rotated arrangement is checked where the user placed it. A
    # polygon upload is authoritative for this check; a rectangular design brief
    # must not silently replace a concave or perforated uploaded boundary.
    requested_rectangle = box(-conditions.site_width_m/2, -conditions.site_depth_m/2,
                              conditions.site_width_m/2, conditions.site_depth_m/2)
    rectangle_usable = requested_rectangle.buffer(-conditions.setback_m, join_style=2)
    rectangular_fit = not rectangle_usable.is_empty and rectangle_usable.covers(envelope)
    geometry = {'boundary': parcel, 'usable': usable, 'floor': floor, 'envelope': envelope, 'conflict': outside}
    result.update({
        'status': 'fits' if fits else 'conflict', 'fits': fits,
        'minimum_boundary_clearance_m': round(clearance, 3),
        'conflict_area_m2': round(outside.area, 3),
        'footprint_area_m2': round(floor.area, 6),
        'gross_floor_area_m2': count * 36.0,
        'envelope_area_m2': round(envelope.area, 6),
        'geometry': {key: mapping(value) for key, value in geometry.items()},
        'floor_geojson': mapping(transform(inverse, floor)),
        'envelope_geojson': mapping(transform(inverse, envelope)),
        'parameters': p.model_dump(mode='json', exclude={'boundary', 'plan'}),
        'design_reference': {
            'source': 'spatial-plan', 'version': plan.version,
            'plan_fingerprint': fingerprint(plan.model_dump(mode='json')),
            'placement_fingerprint': fingerprint(p.model_dump(mode='json')),
            'module_count': count, 'ground_module_count': len(ground), 'storeys': storeys,
            'within_rectangular_brief': bool(rectangular_fit),
            'scope': 'plan-footprint-and-parcel-clearance',
            'structural_certification': False, 'environmental_analysis': False,
        },
        'projected': {
            'floors': [
                {'floor': level, 'area_m2': round(sum(36.0 for module in plan.modules if module.floor == level), 6),
                 'geometry': mapping(placed(unary_union([box(*bounds(module)) for module in plan.modules if module.floor == level])))}
                for level in range(storeys)
            ],
            'modules': [
                {'id': module.id, 'floor': module.floor, 'geometry': mapping(placed(box(*bounds(module))))}
                for module in plan.modules
            ],
            'entry_clearance': mapping(entries), 'entry_canopies': mapping(canopies),
            'origin_offset_m': {'east': p.east_m, 'north': p.north_m},
            'rotation_ccw_deg': angle,
        },
        'envelope_model': {
            'method': 'conservative-buffer-plus-entry-roofs-and-clearance',
            'outer_buffer_m': OUTER_BUFFER_M, 'entry_cover_width_m': ENTRY_COVER_WIDTH_M,
            'entry_cover_depth_m': plan.circulation.width_m,
            'measured_mesh_envelope': False,
        },
        'checks': [
            {'name': '실제 모듈 배치·돌출부·이격거리', 'status': 'pass' if fits else 'fail'},
            {'name': '경계 출처', 'status': 'user_supplied' if p.boundary is not None else 'assumed'},
            {'name': '지적·측량 정확도', 'status': 'not_verified'},
            {'name': '침수·지반·주변 차폐', 'status': 'not_connected'},
        ],
    })
    result['coordinate_system'].update({
        'plan_axis': 'x=east, z=north at azimuth 180 degrees',
        'placement': 'rotate counterclockwise (180-azimuth), then translate east/north',
        'viewer_axis': 'east=+x, up=+y, north=-z',
    })
    result['limitations'] += [
        '생성 설계의 실제 1층 평면 합집합 적용. 상층 동일 지지면 중복 제외.',
        '외피·처마 1.15 m 보수적 외곽 및 출입 캐노피·앞 공간 포함. 편집 메시 실측 미포함.',
        '실측 경계 없는 경우 입력 사각 경계 기준. 전체 피난 동선·구조·열환경·비용 검토 별도.',
    ]
    return result


@router.post('/parcel')
def spatial_parcel_endpoint(payload: SpatialParcelInput):
    try:
        return analyse_spatial_parcel(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
