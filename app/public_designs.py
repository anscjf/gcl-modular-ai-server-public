"""Bounded, stateless numerical alternatives for free visitors."""
import time
import numpy as np
from fastapi import APIRouter
from .design_ai import DesignInput, hourly, vector, fit, goal_from_text
from .costing import CostInput, estimate

router = APIRouter(prefix='/api/public/designs', tags=['Visitor design comparison'])


@router.post('/search')
def search(p: DesignInput):
    started=time.perf_counter();goal=goal_from_text(p);candidates=[];evaluations=0
    # Bounded explicit comparisons avoid loading a 100 MB learned model in the
    # 512 MB shared service. Every delivered value comes from hourly physics.
    for az in sorted(set([p.azimuth_deg, max(90,p.azimuth_deg-15), min(270,p.azimuth_deg+15)])):
        for projection in sorted(set([p.projection_m,.7,1.1,1.35])):
            for erv in sorted(set([p.erv_efficiency,.8])):
                q=DesignInput.model_validate({**p.model_dump(), 'azimuth_deg':az, 'projection_m':projection,'erv_efficiency':erv})
                evaluations+=1
                if fit(q,q.azimuth_deg,q.projection_m)>0:continue
                priced=estimate(CostInput(parameters=q));total=priced['total_krw']
                if p.budget_krw is not None and total>p.budget_krw:continue
                actual=hourly(vector(q),True)
                candidates.append({'parameters':q.model_dump(),'verified':actual,'prediction_kwh':actual['annual_hvac_kwh'],
                    'prediction_error_kwh':0,'priced_reference_krw':total,'budget_estimate_krw':None if priced['estimate_scope']=='partial' else total,
                    'estimate_scope':priced['estimate_scope'],'geometry_verified':False,'prediction_method':'hourly-recalculation',
                    'recommendation_basis':{'status':'basic_model_comparison','budget_constraint':'incomplete' if priced['estimate_scope']=='partial' else 'passed'}})
    baseline=hourly(vector(p),True)
    if not candidates:return {'status':'no_feasible_design','candidates':[],'baseline':baseline,'evaluations':evaluations,'message':'부지·예산 조건을 만족하는 대안 없음'}
    objective={'cooling':'peak_cooling_kw','winter':'winter_admission_pct','material':'shade_area_proxy_m2'}.get(goal,'annual_hvac_kwh')
    candidates.sort(key=lambda c:c['verified'][objective], reverse=goal=='winter')
    selected=[]
    for c in candidates:
        if selected and any(all(abs(c['parameters'][k]-s['parameters'][k])<t for k,t in [('azimuth_deg',5),('projection_m',.1),('erv_efficiency',.04)]) for s in selected):continue
        c['id']='option-'+str(len(selected)+1);c['delta_kwh']=c['verified']['annual_hvac_kwh']-baseline['annual_hvac_kwh'];selected.append(c)
        if len(selected)==3:break
    return {'status':'succeeded','goal':goal,'baseline':baseline,'candidates':selected,'evaluations':evaluations,'seconds':round(time.perf_counter()-started,2),
        'pareto':[{'annual_hvac_kwh':c['verified']['annual_hvac_kwh'],'winter_admission_pct':c['verified']['winter_admission_pct'],'shade_area_proxy_m2':c['verified']['shade_area_proxy_m2']} for c in candidates],
        'method':'bounded-hourly-physics-comparison','storage':'stateless','provider_calls':0,
        'model_card':{'method':'시간별 수치 비교'},'limitations':['기본형 열수지 비교. 외피 형식·경사·개구율의 효과는 창면 일사와 별도 검토.','제시 비용에 미산정 항목이 포함되면 전체 예산 충족 판단 보류.']}
