from datetime import datetime, timezone, timedelta
from typing import Literal
import math
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator
from shapely.geometry import Polygon

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

class ProjectInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    location_label: str = Field(default='', max_length=160)
    latitude: float = Field(default=36.4, ge=33, le=39)
    longitude: float = Field(default=127.4, ge=124, le=132)
    layout: Literal['two', 'eight'] = 'two'
    site_width_m: float = Field(default=34, ge=8, le=500)
    site_depth_m: float = Field(default=26, ge=8, le=500)
    boundary: list[tuple[float, float]] | None = Field(default=None, min_length=4, max_length=500)
    azimuth_deg: float = Field(default=180, ge=0, lt=360)
    setback_m: float = Field(default=3, ge=0, le=30)
    slope_deg: float | None = Field(default=None, ge=0, le=60)
    flood_status: Literal['unknown', 'screened_low', 'flagged'] = 'unknown'
    survey_note: str = Field(default='', max_length=1000)
    occupants: int = Field(default=30, ge=1, le=500)
    winter_outdoor_c: float = Field(default=-10, ge=-40, le=15)
    summer_outdoor_c: float = Field(default=33, ge=20, le=50)
    indoor_winter_c: float = Field(default=20, ge=15, le=26)
    indoor_summer_c: float = Field(default=26, ge=20, le=30)
    indoor_rh: float = Field(default=50, ge=5, le=95)
    wall_u: float = Field(default=.4, ge=.1, le=5)
    window_u: float = Field(default=1.8, ge=.4, le=6)
    roof_u: float = Field(default=.25, ge=.08, le=5)
    floor_u: float = Field(default=.4, ge=.08, le=5)
    erv_efficiency: float = Field(default=.7, ge=0, le=.95)
    ventilation_m3h_person: float = Field(default=25, ge=5, le=100)
    source: Literal['manual', 'example'] = 'manual'

    @field_validator('name', 'location_label', 'survey_note')
    @classmethod
    def trim(cls, value):
        if not value.strip() and value != '':
            raise ValueError('공백만 입력할 수 없습니다.')
        return value.strip()

    @model_validator(mode='after')
    def validate_boundary(self):
        if not self.name:
            raise ValueError('사업명을 입력하세요.')
        if self.boundary:
            if self.boundary[0] != self.boundary[-1]:
                raise ValueError('GeoJSON 경계는 시작점과 끝점이 같아야 합니다.')
            for lon, lat in self.boundary:
                if not (math.isfinite(lon) and math.isfinite(lat) and 124 <= lon <= 132 and 33 <= lat <= 39):
                    raise ValueError('경계 좌표는 국내 경위도 [경도, 위도]로 입력하세요.')
                if abs(lat-self.latitude) > .01 or abs(lon-self.longitude) > .01:
                    raise ValueError('경계는 기준 좌표로부터 약 1 km 이내여야 합니다.')
            poly=Polygon(self.boundary)
            if not poly.is_valid or poly.area <= 0:
                raise ValueError('자기 교차가 없는 면적을 가진 경계가 필요합니다.')
        return self

class AnalysisInput(StrictModel):
    priority: Literal['balanced', 'summer', 'winter'] = 'balanced'

class SelectionInput(StrictModel):
    job_id: str
    candidate_id: str

class TelemetryInput(StrictModel):
    sensor_id: str = Field(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9_.-]+$')
    measured_at: datetime
    indoor_c: float = Field(ge=-20, le=60)
    indoor_rh: float = Field(ge=1, le=100)
    surface_c: float | None = Field(default=None, ge=-40, le=80)
    outdoor_c: float | None = Field(default=None, ge=-50, le=60)
    co2_ppm: float | None = Field(default=None, ge=250, le=10000)
    source: Literal['manual', 'sensor', 'example'] = 'manual'

    @field_validator('measured_at')
    @classmethod
    def timezone_required(cls,value):
        if value.tzinfo is None:
            raise ValueError('측정 시각에 시간대가 필요합니다.')
        value=value.astimezone(timezone.utc)
        if value > datetime.now(timezone.utc)+timedelta(minutes=5):
            raise ValueError('미래 측정값은 접수할 수 없습니다.')
        return value
