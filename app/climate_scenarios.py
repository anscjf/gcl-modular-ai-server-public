"""Transparent single-condition environmental screening, separate from annual energy.

No external requests, trained prediction or code-compliance/structural approval.
"""
import hashlib
import json
import math
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, model_validator

from .design_ai import DesignInput
from .schemas import StrictModel

router = APIRouter(prefix='/api/environment', tags=['Environmental scenarios'])
VERSION = 'environment-screening-v1'
RHO_AIR = 1.2
CP_AIR = 1006.0
GRAVITY = 9.80665
RSI = .13
AIR_PRESSURE = 101325.0

SOURCES = [
    {'id':'dewpoint','title':'Unidata MetPy · Dewpoint / Bolton equation',
     'url':'https://unidata.github.io/MetPy/latest/api/generated/metpy.calc.dewpoint.html',
     'supports':'수증기압에 따른 이슬점 역산. 물 기준 Magnus형 근사식.'},
    {'id':'ventilation','title':'U.S. DOE · Ventilation-Integrated Comfort System, Appendix B',
     'url':'https://www.energy.gov/sites/default/files/2021-06/ventilation-integrated-comfort-system.pdf',
     'supports':'풍량·공기 밀도·비열·온도차를 이용한 현열과 열회수 효율 정의.'},
    {'id':'wind','title':'NASA Glenn Research Center · Dynamic Pressure',
     'url':'https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/dynamic-pressure-2/',
     'supports':'동압 q = ρV²/2. 건축물 외압계수·돌풍·안전계수 별도.'},
    {'id':'snow','title':'NOAA NWS · How to Take Snow Measurements',
     'url':'https://madis-data.ncep.noaa.gov/snow_measurements.html',
     'supports':'적설 깊이만으로 중량 확정 불가. 밀도·수분·압밀 상태에 따른 적설 중량.'},
    {'id':'rain','title':'USGS · Rain and Precipitation',
     'url':'https://www.usgs.gov/water-science-school/science/rain-and-precipitation',
     'supports':'강우 깊이와 수평 집수면적에 따른 물의 부피.'},
    {'id':'surface','title':'EnergySkin research · Building physics, Eq. 1',
     'url':'https://doi.org/10.3389/fbuil.2026.1728896',
     'supports':'정상상태 평면벽 열류 q = U·ΔT. 실내 표면저항 0.13은 본 서비스의 고정 가정.'},
]


class ClimateConditions(StrictModel):
    season: Literal['summer','winter','shoulder'] = 'summer'
    outdoor_c: float = Field(default=32,ge=-40,le=50)
    outdoor_rh: float = Field(default=70,ge=1,le=100)
    indoor_c: float = Field(default=26,ge=5,le=40)
    indoor_rh: float = Field(default=50,ge=1,le=100)
    wind_speed_m_s: float = Field(default=3,ge=0,le=60)
    wind_from_deg: float = Field(default=180,ge=0,lt=360)
    rain_mm_h: float = Field(default=0,ge=0,le=300)
    snow_depth_cm: float = Field(default=0,ge=0,le=500)
    snow_density_kg_m3: float = Field(default=200,ge=10,le=917)
    ventilation_l_s_person: float = Field(default=6,ge=0,le=30)
    roof_slope_deg: float = Field(default=5,ge=0,le=60)
    cavity_mm: float = Field(default=100,ge=0,le=600)
    porosity_pct: float = Field(default=40,ge=0,le=100)


class EnvironmentInput(StrictModel):
    parameters: DesignInput = Field(default_factory=DesignInput)
    conditions: ClimateConditions = Field(default_factory=ClimateConditions)

    @model_validator(mode='after')
    def align_geometry(self):
        self.conditions = conditions_for_design(self.parameters, self.conditions)
        return self


def conditions_for_design(parameters: DesignInput, conditions: ClimateConditions):
    """Keep the climate scenario tied to the actual geometry without editing it."""
    return conditions.model_copy(update={
        'roof_slope_deg': parameters.roof_slope_deg,
        'porosity_pct': parameters.porosity_pct,
    })


def saturation_pa(temp):
    return 611.2 * math.exp(17.67 * temp/(243.5+temp))


def dewpoint(temp, relative_humidity):
    gamma = math.log(relative_humidity/100) + 17.67*temp/(243.5+temp)
    return 243.5*gamma/(17.67-gamma)


def humidity_ratio(temp, relative_humidity):
    vapor = saturation_pa(temp)*relative_humidity/100
    return .622*vapor/(AIR_PRESSURE-vapor)


def analyse(p: EnvironmentInput):
    d,c = p.parameters,p.conditions
    rooms = 1 if d.layout=='two' else 4
    people = d.occupants_per_classroom*rooms
    roof_area = 72 if d.layout=='two' else 144  # plan catchment, not all storeys
    flow_l_s = people*c.ventilation_l_s_person
    flow_m3_s = flow_l_s/1000
    delta_t = c.indoor_c-c.outdoor_c
    before = RHO_AIR*CP_AIR*flow_m3_s*abs(delta_t)
    after = before*(1-d.erv_efficiency)
    inside_dp,outside_dp = dewpoint(c.indoor_c,c.indoor_rh),dewpoint(c.outdoor_c,c.outdoor_rh)
    surface = c.indoor_c-d.wall_u*RSI*delta_t
    margin = surface-inside_dp
    snow_mass = c.snow_density_kg_m3*c.snow_depth_cm/100
    snow_kpa = snow_mass*GRAVITY/1000
    rain_flow = roof_area*c.rain_mm_h/60
    w_in,w_out = humidity_ratio(c.indoor_c,c.indoor_rh),humidity_ratio(c.outdoor_c,c.outdoor_rh)
    moisture = RHO_AIR*flow_m3_s*(w_out-w_in)*3600
    direction = 'heating' if delta_t>0 else 'cooling' if delta_t<0 else 'neutral'
    metrics = {
        'classrooms':rooms,'occupants':people,'roof_area_m2':roof_area,
        'indoor_dewpoint_c':round(inside_dp,2),'outdoor_dewpoint_c':round(outside_dp,2),
        'wall_surface_c':round(surface,2),'condensation_margin_c':round(margin,2),
        'air_flow_l_s':round(flow_l_s,3),'air_flow_m3_h':round(flow_m3_s*3600,3),
        'ventilation_before_recovery_w':round(before,2),'sensible_ventilation_w':round(after,2),
        'recovered_sensible_w':round(before-after,2),
        'dynamic_pressure_pa':round(.5*RHO_AIR*c.wind_speed_m_s**2,2),
        'wind_relative_angle_deg':round(abs((c.wind_from_deg-d.azimuth_deg+180)%360-180),2),
        'snow_mass_kg_m2':round(snow_mass,3),'snow_pressure_kpa':round(snow_kpa,4),
        'rain_flow_l_min':round(rain_flow,3),
        'indoor_humidity_ratio_g_kg':round(w_in*1000,3),'outdoor_humidity_ratio_g_kg':round(w_out*1000,3),
        'ventilation_moisture_kg_h':round(moisture,3),
    }
    checks = []
    recommendations = []
    def check(ident,title,status,detail,sources):
        checks.append({'id':ident,'title':title,'status':status,'detail':detail,'source_ids':sources})
    def recommend(ident,title,reason,fields,source_ids,values=None):
        recommendations.append({'id':ident,'title':title,'reason':reason,'fields':fields,
            'proposed_values':values or {},'auto_apply':False,'requires_review':True,
            'basis':'scenario_rule','source_ids':source_ids})

    check('condensation','평면벽 표면 결로', 'attention' if margin<=0 else 'review' if margin<=2 else 'screened',
          f'추정 표면 {surface:.1f}°C · 실내 이슬점 {inside_dp:.1f}°C · 여유 {margin:.1f}°C. 접합부·열교 미포함.', ['dewpoint','surface'])
    if margin<=2:
        recommend('surface_detail','접합부·표면온도 추가 검토','평면벽 이슬점 여유 2°C 이하. 2°C는 법정 기준이 아닌 검토 여유 가정.',
                  ['wall_u','indoor_rh'],['dewpoint','surface'])
    check('ventilation','재실 인원 기준 환기', 'attention' if flow_l_s==0 else 'calculated',
          f'{people}명 × {c.ventilation_l_s_person:g} L/s·인 = {flow_l_s:g} L/s. 법정·설비 기준 충족 판정 별도.', ['ventilation'])
    check('sensible','환기 현열', 'calculated',
          f'열회수 전 {before:.0f} W → 후 {after:.0f} W. 잠열·팬 동력·제상 제외.', ['ventilation'])
    if flow_l_s==0:
        recommend('ventilation_rate','환기량 입력 확인','재실 인원에 대한 환기량 0 입력. 법정 요구량과 기기 풍량 확인.',
                  ['ventilation_l_s_person'],['ventilation'])
    if c.outdoor_c<0:
        recommend('frost','전열교환기 제상 조건 확인','영하 외기 시 제조사 운전 범위·응축수 배수·제상 조건 확인.',
                  ['erv_efficiency','ventilation_l_s_person'],['ventilation'])
    if moisture>0:
        recommend('humidity','도입 외기의 제습 조건 검토','외기 절대습도가 실내보다 높음. 자연환기만으로 제습 효과 보장 불가.',
                  ['outdoor_rh','indoor_rh','ventilation_l_s_person'],['dewpoint','ventilation'])
    check('wind','바람의 참고 동압','reference',
          f'{metrics["dynamic_pressure_pa"]:g} Pa · 정면 기준 풍향차 {metrics["wind_relative_angle_deg"]:g}°. 풍압계수·돌풍·CFD 미포함.', ['wind'])
    check('rain','수평 지붕 집수량','review' if c.rain_mm_h>0 else 'not_active',
          f'{roof_area} m² × {c.rain_mm_h:g} mm/h ÷ 60 = {rain_flow:.1f} L/min. 배수구 성능·막힘 여유 미산정.', ['rain'])
    if c.rain_mm_h>0:
        recommend('drainage','홈통·배수구 용량 검토',f'시나리오 집수량 {rain_flow:.1f} L/min. 재료별 최소 경사와 배수 상세 확인.',
                  ['roof_slope_deg'],['rain'])
        if c.wind_speed_m_s>0:
            recommend('driving_rain','급배기구 빗물 유입 검토','강우와 바람 동시 입력. 후드·드립·배수 경로의 상세 검토.',
                      ['porosity_pct','cavity_mm'],['rain','wind'])
    check('snow','입력 적설의 단위면적 중량','review' if c.snow_depth_cm>0 else 'not_active',
          f'{snow_mass:.1f} kg/m² · {snow_kpa:.3f} kPa. 법정 적설하중·편적설·안전계수·내력 판정 제외.', ['snow'])
    if c.snow_depth_cm>0:
        recommend('snow_structure','지붕 적설 상세 검토','입력 밀도·깊이의 중량만 산정. 경사에 따른 자동 저감 없이 편적설·낙설·접합부 별도 검토.',
                  ['snow_depth_cm','snow_density_kg_m3','roof_slope_deg'],['snow'])
        if c.outdoor_c>=0 or c.rain_mm_h>0:
            recommend('snow_melt','융설수·재결빙 배수 검토','적설과 영상 기온 또는 강우의 동시 입력. 융설속도와 재결빙량 미산정.',
                      ['roof_slope_deg'],['snow','rain'])
    check('cavity','통기층·다공성 외피','not_assessed',
          f'통기층 {c.cavity_mm:g} mm · 개구율 {c.porosity_pct:g}%. 연속 개구·압력손실 미입력으로 자연환기량 미산정.', ['wind','ventilation'])
    if c.cavity_mm==0 or c.porosity_pct==0:
        recommend('cavity_path','외피 통기 경로 확인','통기층 또는 개구율 0 입력. 배수·급배기 경로 확보 여부 검토.',
                  ['cavity_mm','porosity_pct'],['ventilation'])
    if c.season=='summer' and c.outdoor_c>c.indoor_c and d.projection_m<1.4:
        recommend('summer_shade','하절기 차양 대안 비교','하절기 외기 과열 조건. 차양 증가의 일사·겨울 유입·비용 상충 비교 필요.',
                  ['projection_m'],[],{'projection_m':round(min(1.4,d.projection_m+.05),3)})
    if c.season=='winter' and c.outdoor_c<c.indoor_c and d.erv_efficiency<.85:
        recommend('winter_recovery','동절기 열회수 효율 대안 비교','동절기 환기 열손실 조건. 효율 증가에 따른 비용·제상 운전 확인.',
                  ['erv_efficiency'],['ventilation'],{'erv_efficiency':round(min(.85,d.erv_efficiency+.05),2)})
    # Validate dumped defaults again so 20 and HTTP-roundtripped 20.0 have the
    # same typed representation, without rounding real input differences.
    canonical=json.dumps(EnvironmentInput.model_validate(p.model_dump()).model_dump(),sort_keys=True,separators=(',',':'))
    return {
        'version':VERSION,'status':'succeeded','method':'입력 기후 시나리오의 식 기반 예비 검토',
        'scenario_id':hashlib.sha256(canonical.encode()).hexdigest()[:20],
        'parameters':d.model_dump(),'conditions':c.model_dump(),'metrics':metrics,
        'geometry_condition_source':'parameters',
        'thermal_direction':direction,'checks':checks,'model_recommendations':recommendations,
        'units':{'indoor_dewpoint_c':'°C','outdoor_dewpoint_c':'°C','wall_surface_c':'°C',
                 'condensation_margin_c':'°C','air_flow_l_s':'L/s','air_flow_m3_h':'m³/h',
                 'ventilation_before_recovery_w':'W','sensible_ventilation_w':'W','recovered_sensible_w':'W',
                 'dynamic_pressure_pa':'Pa','wind_relative_angle_deg':'°','snow_mass_kg_m2':'kg/m²',
                 'snow_pressure_kpa':'kPa','roof_area_m2':'m²','rain_flow_l_min':'L/min',
                 'indoor_humidity_ratio_g_kg':'g/kg','outdoor_humidity_ratio_g_kg':'g/kg',
                 'ventilation_moisture_kg_h':'kg/h','occupants':'명','classrooms':'실'},
        'formulas':[
            {'id':'dewpoint','equation':'γ = ln(RH/100) + 17.67T/(243.5+T); Td = 243.5γ/(17.67−γ)','source_ids':['dewpoint']},
            {'id':'surface','equation':'Tsi = Ti − U × Rsi × (Ti−To); margin = Tsi−Tdi','source_ids':['surface','dewpoint']},
            {'id':'flow','equation':'Vdot = people × L/s/person ÷ 1000; Qs = ρair × cp × Vdot × |Ti−To| × (1−ηs)','source_ids':['ventilation']},
            {'id':'wind','equation':'q = 0.5 × ρair × V²','source_ids':['wind']},
            {'id':'snow','equation':'m/A = ρsnow × depth_cm/100; p_kPa = (m/A) × g/1000','source_ids':['snow']},
            {'id':'rain','equation':'flow_L/min = horizontal_roof_area_m² × rain_mm/h ÷ 60','source_ids':['rain']},
            {'id':'moisture','equation':'w = 0.622pv/(Patm−pv); moisture_kg/h = ρair × Vdot × (wo−wi) × 3600','source_ids':['dewpoint','ventilation']},
        ],
        'sources':SOURCES,
        'assumptions':[
            {'key':'air_density_kg_m3','value':RHO_AIR,'note':'고정 밀도. 고도·온도 보정 제외'},
            {'key':'air_specific_heat_j_kg_k','value':CP_AIR,'note':'고정 정압비열'},
            {'key':'gravity_m_s2','value':GRAVITY,'note':'표준 중력'},
            {'key':'inside_surface_resistance_m2_k_w','value':RSI,'note':'평면벽 고정 가정. 열교·코너 제외'},
            {'key':'air_pressure_pa','value':AIR_PRESSURE,'note':'해수면 기준 고정 기압'},
            {'key':'condensation_review_margin_c','value':2,'note':'검토 여유 가정. 법정 결로 기준 아님'},
        ],
        'limitations':['연간 8,760시간 결과와 독립된 단일 기후 시나리오. 연간 에너지 재추정 아님.',
                       '현열 열회수만 반영. 잠열 교환·팬 동력·제상·실제 기기 제어 제외.',
                       '수증기압·이슬점은 물 기준 근사. 영하에서 서리점 및 동결 수분 이동 미산정.',
                       '외피 개구율·통기층·지붕 경사로 자연환기량이나 적설 저감 계수를 추정하지 않음.',
                       '바람·적설은 입력값의 참고 물리량. 법정 하중·외압계수·내력·제작 상세 검증 별도.',
                       '지붕 집수량은 본체 수평 투영면적 기준. 돌출 차양·풍우·유출 손실·배수 성능 제외.'],
        'annual_model_modified':False,'geometry_modified':False,'external_api_calls':0,
    }


@router.post('/analyse')
def analyse_endpoint(payload: EnvironmentInput):
    return analyse(payload)
