"""Deterministic scenario loads. Input identity checks are not code approval."""
import hashlib
import json
import math
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, model_validator

from .climate_scenarios import EnvironmentInput, GRAVITY, RHO_AIR, conditions_for_design

router = APIRouter(prefix='/api/environment', tags=['Environmental load cases'])
VERSION = 'environment-loadcase-v1'
SOURCES = [
    {'title': 'NOAA NWS · Snow Loads', 'url': 'https://www.weather.gov/media/ajk/articles/snowloads.pdf', 'supports': '적설 깊이만으로 지붕 중량 확정 불가. 지붕에 남은 눈의 수분·중량 기준 필요.'},
    {'title': 'NASA Glenn · Drag Equation', 'url': 'https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/drag-equation/', 'supports': 'F = C × (ρV²/2) × A. 계수는 형상·유동·기준 면적에 의존.'},
    {'title': 'NASA Glenn · Reynolds Number', 'url': 'https://www.grc.nasa.gov/www/k-12/airplane/reynolds.html', 'supports': 'Re = VL/ν. 저 Reynolds 수 기준 유동은 실규모 대기와 동역학적으로 동일하지 않음.'},
]
LIMITATIONS = [
    '사용자 가정에 따른 하중 시나리오. 법정 설계 풍속·지상적설하중·하중계수·조합 검토 아님.',
    '적설은 지붕 수평투영면 단위면적당 잔류 중량의 등분포 수직하중. 지상 적설·누적 강설량의 자동 지붕 변환 없음.',
    '적설 편재·쌓임·미끄러짐·처마 집중하중·융설·우수 고임 미포함. 지붕 경사에 따른 임의 감산 없음.',
    '등가 항력계수는 사용자가 지정하는 전체 건물 투영면적 기준 가정. 실제 형상 계수·국부 외압·내압·지붕 양력 아님.',
    '공기 밀도 1.2 kg/m³ 고정. 돌풍·지표 거칠기·높이·지형 보정 미포함.',
    'FEM은 기존 고정·활하중과 적설·횡하중을 계수 1.0으로 단순 동시 합산. 법정 사용성·강도 하중조합 아님.',
    'CFD는 저 Reynolds 수 2D 기준 문제. 실제 풍압·환기량 예측 및 구조 하중 자동 전달 없음.',
]


def _values(req):
    c = req.conditions
    snow_mass = c.snow_density_kg_m3 * c.snow_depth_cm / 100
    q = .5 * RHO_AIR * c.wind_speed_m_s ** 2
    return {'snow_mass_kg_m2': snow_mass, 'snow_pressure_kpa': snow_mass * GRAVITY / 1000,
            'wind_dynamic_pressure_pa': q,
            'equivalent_wind_pressure_kpa': None if req.equivalent_wind_coefficient is None else req.equivalent_wind_coefficient * q / 1000,
            'fem_direction_deg': (270 - c.wind_from_deg) % 360,
            'air_density_kg_m3': RHO_AIR, 'gravity_m_s2': GRAVITY}


class LoadcaseInput(EnvironmentInput):
    snow_basis: Literal['unspecified', 'roof_vertical_equivalent'] = 'unspecified'
    equivalent_wind_coefficient: float | None = Field(default=None, ge=0, le=5)

    @model_validator(mode='after')
    def bounded_loads(self):
        metrics = _values(self)
        if self.snow_basis != 'unspecified' and metrics['snow_pressure_kpa'] > 20:
            raise ValueError('적설 시나리오가 구조 입력 범위 20 kPa 초과. 자동 축소 없이 적용 중단')
        if metrics['equivalent_wind_pressure_kpa'] is not None and metrics['equivalent_wind_pressure_kpa'] > 10:
            raise ValueError('등가 횡압이 구조 입력 범위 10 kPa 초과. 자동 축소 없이 적용 중단')
        return self


def fingerprint(req):
    raw = {'version': VERSION, **{k: getattr(req, k) for k in ['snow_basis', 'equivalent_wind_coefficient']},
           'parameters': req.parameters.model_dump(mode='json'), 'conditions': req.conditions.model_dump(mode='json')}
    return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class ScenarioProvenance(LoadcaseInput):
    version: Literal['environment-loadcase-v1'] = VERSION
    input_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')

    @model_validator(mode='after')
    def valid_fingerprint(self):
        if self.input_fingerprint != fingerprint(self):
            raise ValueError('환경 하중 시나리오 지문 불일치. 적용 조건 재검토 필요')
        return self


def fem_patch(req):
    values = _values(req)
    patch = {}
    if req.snow_basis == 'roof_vertical_equivalent':
        patch['roof_snow_kpa'] = values['snow_pressure_kpa']
    if req.equivalent_wind_coefficient is not None:
        patch.update(lateral_pressure_kpa=values['equivalent_wind_pressure_kpa'], lateral_direction_deg=values['fem_direction_deg'])
    return patch


def verify_fem_provenance(fem):
    evidence = fem.scenario_provenance
    if evidence is None:
        return
    if fem.parameters is None or fem.parameters.model_dump() != evidence.parameters.model_dump():
        raise ValueError('환경 하중의 설계 조건 불일치. 현재 설계에서 시나리오 재적용 필요')
    patch = fem_patch(evidence)
    if not patch:
        raise ValueError('적용된 환경 하중이 없는 근거. 시나리오 역할 선택 필요')
    for key, expected in patch.items():
        if not math.isclose(getattr(fem, key), expected, rel_tol=1e-10, abs_tol=1e-10):
            raise ValueError('환경 하중과 입력값 불일치. 수동 하중이면 시나리오 연결 해제 필요')


def verify_integrated_environment(parameters, conditions, fem):
    """Saved designs/reports must not present an old scenario as the current one."""
    if fem is None or fem.scenario_provenance is None:
        return
    evidence = fem.scenario_provenance
    if conditions is None or parameters.model_dump() != evidence.parameters.model_dump():
        raise ValueError('환경 하중 연결 불일치. 현재 환경 조건에서 하중 재적용 필요')
    if conditions_for_design(parameters, conditions).model_dump() != evidence.conditions.model_dump():
        raise ValueError('환경 하중 연결 불일치. 현재 환경 조건에서 하중 재적용 필요')


def preview(req: LoadcaseInput):
    ident = fingerprint(req)
    c = req.conditions
    return {'parameters': req.parameters.model_dump(mode='json'), 'conditions': c.model_dump(mode='json'),
            'scenario_id': ident[:16], 'input_fingerprint': ident, 'fem_patch': fem_patch(req),
            'cfd_patch': {'mode': 'reference_2d', 'wind_speed_m_s': c.wind_speed_m_s, 'wind_from_deg': c.wind_from_deg} if 0 < c.wind_speed_m_s <= 30 else None,
            'provenance': {'version': VERSION, **req.model_dump(mode='json'), 'input_fingerprint': ident},
            'metrics': _values(req), 'limitations': LIMITATIONS, 'sources': SOURCES}


@router.post('/loadcase-preview')
def preview_loadcase(req: LoadcaseInput):
    return preview(req)
