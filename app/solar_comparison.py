"""Compare completed, server-verified mesh solar results. No solver or AI calls."""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal
from uuid import UUID

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import Field, field_validator

from . import mesh_solar
from .costing import CostInput, UnitRates, estimate
from .design_ai import DesignInput
from .mesh_solar_report import KEYS, validate_report_result
from .schemas import StrictModel
from .site_evidence import SiteEvidenceRef, checked_site_report, load_context

router = APIRouter(prefix='/api/simulation/solar-comparison', tags=['mesh-solar-comparison'])
GEOMETRY_FIELDS = ('azimuth_deg','projection_m','drop_m','roof_slope_deg','porosity_pct','roof_profile','facade_pattern')
NONPHYSICAL_FIELDS = ('prompt','goal')
ENGINE_FILES = {'blender/mesh_solar_worker.py','app/solar_geometry.py'}
MONTH_HOURS = (744,672,744,720,744,720,744,744,720,744,720,744)
PERIODS = {'annual':tuple(range(1,13)), 'summer':(6,7,8), 'winter':(12,1,2)}
NUMERICAL_TOLERANCE = 1e-8  # Rounding equality only, not physical uncertainty.


class SolarComparisonInput(StrictModel):
    job_ids: list[UUID] = Field(min_length=2, max_length=4)
    goal: Literal['summer_shade','winter_sun','balanced'] = 'balanced'
    rates: UnitRates = Field(default_factory=UnitRates)
    site_evidence: SiteEvidenceRef | None = None
    site_report_id: UUID | None = None
    site_report_sha256: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')

    @field_validator('job_ids')
    @classmethod
    def distinct_jobs(cls, value):
        if len(set(value)) != len(value):
            raise ValueError('서로 다른 일사 작업 2~4개 필요')
        return value


def close(a, b):
    return math.isclose(float(a), float(b), rel_tol=1e-8, abs_tol=1e-4)


def finite_number(value, positive=False):
    return not isinstance(value,bool) and isinstance(value,(int,float)) and math.isfinite(value) and (value>0 if positive else value>=0)


def read_json(path: Path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:
        raise ValueError('Missing or oversized server record')
    return json.loads(path.read_text(encoding='utf8'))


def checked_result(ident: UUID):
    """UUID-only paths, original mesh checks, and all aggregation identities."""
    base=mesh_solar.JOBS.resolve();folder=base/str(ident)
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent!=base:
        raise HTTPException(404, f'{str(ident)[:8]} · 일사 작업 없음')
    try:
        request=read_json(folder/'request.json',8_000_000)
        read_json(folder/'result.json',8_000_000)  # Size and symlink boundary before shared verifier.
        result=mesh_solar.verified_output(folder)
        if result is None or result.get('status')!='succeeded':
            raise ValueError('Successful result required')
        validate_report_result(result)
        for group in [result['summary'],*result['monthly'],*result['by_floor'],*result['windows']]:
            if any(not finite_number(group[k]) for k in KEYS):
                raise ValueError('Invalid numeric energy type')
        verification=result['verification']
        if verification.get('passed') is not True or verification.get('mismatches')!=0 or not finite_number(verification.get('checked_rays'),True):
            raise ValueError('Independent ray checks required')
        parameters=DesignInput.model_validate(result['parameters'])
        for field in ('method','grid_n','weather','engine_hashes'):
            if field not in result or result[field]!=request.get(field):
                raise ValueError('Immutable calculation metadata mismatch')
        engines=result['engine_hashes']
        if set(engines)!=ENGINE_FILES or any(not isinstance(v,str) or len(v)!=64 or any(c not in '0123456789abcdef' for c in v) for v in engines.values()):
            raise ValueError('Engine provenance missing')
        weather=result['weather']
        if not isinstance(weather.get('sha256'),str) or len(weather['sha256'])!=64 or weather.get('hours')!=8760:
            raise ValueError('Weather provenance missing')
        if result['grid_n'] not in (4,6,12) or not isinstance(result['method'],str) or not result['method']:
            raise ValueError('Calculation settings invalid')
        months=np.asarray(request['months'])
        if not np.array_equal(months,np.repeat(np.arange(1,13),MONTH_HOURS)):
            raise ValueError('Non-leap 8760-hour month sequence required')
        for key in KEYS:
            raw=result['hourly'][key]
            if len(raw)!=8760 or any(not finite_number(v) for v in raw):
                raise ValueError('Invalid hourly energy')
            values=np.asarray(raw,dtype=float)
            for row in result['monthly']:
                if not close(values[months==row['month']].sum(),row[key]):
                    raise ValueError('Hourly/monthly conservation mismatch')
        arrays=[np.asarray(result['hourly'][k],dtype=float) for k in KEYS]
        if not np.allclose(arrays[0],arrays[1]+arrays[2],rtol=1e-8,atol=1e-6):
            raise ValueError('Hourly energy conservation mismatch')
        windows=result['windows'];area=result['summary']['window_area_m2']
        if not windows or len(windows)>128 or type(result['summary']['window_count']) is not int or not finite_number(area,True):
            raise ValueError('Window area missing')
        maximum_floor=1 if parameters.layout=='two' else 2
        for w in windows:
            if type(w['floor']) is not int or not 1<=w['floor']<=maximum_floor or not finite_number(w['area_m2'],True):
                raise ValueError('Window floor/area invalid')
            if len(w['monthly_arriving_direct_kwh'])!=12 or any(not finite_number(v) for v in w['monthly_arriving_direct_kwh']):
                raise ValueError('Window monthly energy invalid')
            if not close(sum(w['monthly_arriving_direct_kwh']),w['arriving_direct_kwh']):
                raise ValueError('Window monthly sum mismatch')
        for m in range(12):
            if not close(sum(w['monthly_arriving_direct_kwh'][m] for w in windows),result['monthly'][m]['arriving_direct_kwh']):
                raise ValueError('Window/month aggregate mismatch')
        floors=result['by_floor']
        if len({f['floor'] for f in floors})!=len(floors) or {f['floor'] for f in floors}!={w['floor'] for w in windows}:
            raise ValueError('Floor aggregate mismatch')
        for floor in floors:
            group=[w for w in windows if w['floor']==floor['floor']]
            if not close(sum(w['area_m2'] for w in group),floor['area_m2']):
                raise ValueError('Floor area mismatch')
            if any(not close(sum(w[k] for w in group),floor[k]) for k in KEYS):
                raise ValueError('Floor energy mismatch')
        return result,parameters
    except HTTPException as exc:
        raise HTTPException(exc.status_code,f'{str(ident)[:8]} · 원본 모델·일사 결과 불일치. 재계산 필요') from None
    except (OSError,ValueError,KeyError,TypeError,AttributeError,OverflowError):
        raise HTTPException(409,f'{str(ident)[:8]} · 비교용 계산 근거 누락 또는 결과 불일치. 현재 엔진으로 재계산 필요') from None


def comparison_signature(result, parameters):
    same={k:v for k,v in parameters.model_dump().items() if k not in GEOMETRY_FIELDS+NONPHYSICAL_FIELDS}
    # Station, timezone and solar-position convention affect interpretation even
    # when a corrupted record happens to reuse the same weather hash.
    return {'conditions':same,'weather':result['weather'],'grid_n':result['grid_n'],
            'method':result['method'],'engine_hashes':result['engine_hashes']}


def energy_row(rows, area):
    absolute={k:sum(float(r[k]) for r in rows) for k in KEYS}
    return {'absolute_kwh':absolute,'per_window_area_kwh_m2':{k:v/area for k,v in absolute.items()}}


def dominates(a,b):
    # Minimise summer arrival; maximise winter arrival. Tiny numerical ties only.
    eps=NUMERICAL_TOLERANCE
    return a[0]<=b[0]+eps and a[1]>=b[1]-eps and (a[0]<b[0]-eps or a[1]>b[1]+eps)


def rank_rows(rows, goal):
    pairs=[(r['periods']['summer']['per_window_area_kwh_m2']['arriving_direct_kwh'],r['periods']['winter']['per_window_area_kwh_m2']['arriving_direct_kwh']) for r in rows]
    remaining=set(range(len(rows)));level=1
    while remaining:
        front=[i for i in sorted(remaining) if not any(dominates(pairs[j],pairs[i]) for j in remaining if j!=i)]
        for i in front:rows[i]['pareto_front']=level
        remaining.difference_update(front);level+=1
    for i,row in enumerate(rows):
        row['dominated_by']=[other['job_id'] for j,other in enumerate(rows) if i!=j and dominates(pairs[j],pairs[i])]
        same=all(abs(pairs[i][k]-pairs[0][k])<=NUMERICAL_TOLERANCE for k in (0,1))
        row['relation_to_baseline']='baseline' if i==0 else 'equivalent' if same else 'dominates_baseline' if dominates(pairs[i],pairs[0]) else 'dominated_by_baseline' if dominates(pairs[0],pairs[i]) else 'tradeoff'
    if goal=='balanced':
        for row in rows:row['rank']=row['pareto_front']
    else:
        objective=[a if goal=='summer_shade' else -b for a,b in pairs]
        order=sorted(range(len(rows)),key=lambda i:objective[i]);rank=0;previous=None
        for i in order:
            if previous is None or abs(objective[i]-previous)>NUMERICAL_TOLERANCE:rank+=1;previous=objective[i]
            rows[i]['rank']=rank
    return [[r['job_id'] for r in rows if r['rank']==rank] for rank in sorted({r['rank'] for r in rows})]


@router.post('')
def compare(req: SolarComparisonInput):
    loaded=[checked_result(ident) for ident in req.job_ids]
    root=mesh_solar.REVISIONS.parent.parent
    context=load_context(req.site_evidence,loaded[0][1],root) if req.site_evidence else None
    site=checked_site_report(req.site_report_id,loaded[0][1],root,req.site_report_sha256)
    signature=comparison_signature(*loaded[0]);rows=[]
    for i,((result,p),ident) in enumerate(zip(loaded,req.job_ids)):
        candidate_signature=comparison_signature(result,p)
        mismatches=[k for k in signature if signature[k]!=candidate_signature[k]]
        if mismatches:
            labels={'conditions':'골조·부지·비형상 조건','weather':'기상 자료','grid_n':'창면 격자','method':'계산 방식','engine_hashes':'해석 엔진'}
            raise HTTPException(409,f'{str(ident)[:8]} · 비교 조건 불일치: '+', '.join(labels[k] for k in mismatches))
        area=result['summary']['window_area_m2']
        periods={name:energy_row([m for m in result['monthly'] if m['month'] in months],area) for name,months in PERIODS.items()}
        floors=[]
        for f in result['by_floor']:
            windows=[w for w in result['windows'] if w['floor']==f['floor']]
            seasonal={name:sum(w['monthly_arriving_direct_kwh'][m-1] for w in windows for m in months) for name,months in PERIODS.items()}
            floors.append({'floor':f['floor'],'window_count':len(windows),'window_area_m2':f['area_m2'],
                           'annual':energy_row([f],f['area_m2']),'arriving_kwh_by_period':seasonal})
        try:
            cost=estimate(CostInput(parameters=p,revision_id=result['revision_id'],rates=req.rates),artifact_root=mesh_solar.REVISIONS.parent.parent)
        except (OSError,ValueError,KeyError,TypeError,HTTPException):
            raise HTTPException(409,f'{str(ident)[:8]} · 모델 수량 기록 확인 불가. 모델 재생성 필요') from None
        partial=cost['estimate_scope']=='partial'
        rows.append({'job_id':str(ident),'revision_id':result['revision_id'],'label':'기준안' if i==0 else f'비교안 {i}',
                     'geometry':{k:getattr(p,k) for k in GEOMETRY_FIELDS},'input_fingerprint':result['input_fingerprint'],
                     'window_area_m2':area,'window_count':result['summary']['window_count'],'floors':floors,'periods':periods,
                     'cost':{'estimate_scope':cost['estimate_scope'],'measurement_status':cost['measurement_status'],
                             'total_krw':None if partial else cost['total_krw'],'priced_reference_krw':cost['priced_total_krw'],
                             'budget_status':'incomplete' if partial else cost['evaluation']['budget'],
                             'unpriced_items':[{'name':x['name'],'quantity':x.get('quantity'),'unit':x.get('unit'),'reason':x['reason']} for x in cost['unpriced_items']],
                             'source':cost['source'],'used_for_ranking':False}})
    baseline=rows[0]
    for row in rows:
        row['window_area_delta_m2']=row['window_area_m2']-baseline['window_area_m2']
        row['window_count_delta']=row['window_count']-baseline['window_count']
        row['delta_vs_baseline']={period:{unit:{key:values[key]-baseline['periods'][period][unit][key] for key in KEYS} for unit,values in data.items()} for period,data in row['periods'].items()}
    ranking=rank_rows(rows,req.goal)
    rates=req.rates.model_dump()
    rate_basis='default_assumptions' if req.rates==UnitRates() else 'provided_rates'
    rate_note='기본 가정 단가 적용' if rate_basis=='default_assumptions' else '비교 요청의 입력 단가 적용'
    return {'status':'succeeded','comparable':True,'goal':req.goal,'baseline_job_id':str(req.job_ids[0]),'rows':rows,'ranking_groups':ranking,
            'scope':'exterior_glazing_direct_solar','hvac_effect_calculated':False,'ai_model_used':False,'external_api_calls':0,
            'comparison_fingerprint':hashlib.sha256(json.dumps({'inputs':[r['input_fingerprint'] for r in rows],'goal':req.goal,'rates':rates,'site_evidence':req.site_evidence.model_dump(mode='json') if req.site_evidence else None,'site_report_sha256':site['evidence_sha256'] if site else None},sort_keys=True).encode()).hexdigest(),
            'site_context':context,'site_report':site,'site_evidence_used_for_ranking':False,
            'rates':rates,'rate_basis':rate_basis,
            'common_conditions':signature,'allowed_geometry_fields':list(GEOMETRY_FIELDS),'ignored_nonphysical_fields':list(NONPHYSICAL_FIELDS),
            'ranking_basis':{'quantity':'arriving_direct_kwh_per_window_area_m2','summer_months':[6,7,8],'winter_months':[12,1,2],
                             'method':'pareto_fronts_equal_rank' if req.goal=='balanced' else 'summer_arrival_ascending' if req.goal=='summer_shade' else 'winter_arrival_descending',
                             'weights':None,'numerical_tie_tolerance_kwh_m2':NUMERICAL_TOLERANCE,'global_optimum':False},
            'warnings':(['창면 면적 차이 존재 · 절대 도달량과 면적당 도달량 함께 검토'] if any(abs(r['window_area_delta_m2'])>1e-6 for r in rows) else [])+
                       ['완료된 선택 모델끼리의 계산 비교. AI 학습·자동 최적화·전역 최적 보장 아님.',
                        '여름 창면 도달량 최소·겨울 최대 기준. 균형 비교의 비지배 대안은 같은 순위이며 가중 종합 우열 없음.',
                        '외측 유리면 직달일사 기준. 유리 투과·산란·반사·주변 차폐·냉난방 효과 미산정.',
                        '숫자 동률 허용치는 반올림 오차용. 격자 수렴·물리적 불확실성 범위의 검증 아님.',
                        rate_note+'. 미입력 단가 제외 및 별도 공종 미포함. 비용 순위·예산 충족 판단에 사용하지 않음.']}


@router.post('/pdf')
def comparison_pdf(req: SolarComparisonInput):
    from .solar_comparison_report import render_pdf
    data=compare(req)
    raw=render_pdf(data)
    return Response(raw,media_type='application/pdf',headers={
        'Content-Disposition':'attachment; filename="modular-solar-comparison.pdf"',
        'X-Report-Calculations':'verified-solar-comparison','Cache-Control':'no-store'})
