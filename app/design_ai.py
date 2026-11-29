"""Learned surrogate + NSGA-II, trained against an explicit hourly screening model."""
from functools import lru_cache
from pathlib import Path
import hashlib,json,time,math
import numpy as np
from pydantic import Field
from typing import Literal
from .schemas import StrictModel

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'resources'/'ai';ART.mkdir(parents=True,exist_ok=True)
EPW=ROOT/'resources'/'weather'/'daejeon.epw'
VERSION='hourly-screening-v3'
SOURCE='https://climate.onebuilding.org/WMO_Region_2_Asia/KOR_South_Korea/TJ_Daejeon/KOR_TJ_Daejeon.WS.471330_TMYx.2009-2023.zip'

class DesignInput(StrictModel):
    layout:Literal['two','eight']='two'
    roof_profile:Literal['stepped','mono','butterfly','sawtooth']='stepped'
    facade_pattern:Literal['triangular','vertical_fins']='triangular'
    azimuth_deg:float=Field(default=180,ge=90,le=270)
    projection_m:float=Field(default=.85,ge=.65,le=1.4)
    drop_m:float=Field(default=.1,ge=.05,le=.4)
    roof_slope_deg:float=Field(default=9.62,ge=6,le=16)
    porosity_pct:float=Field(default=43.6,ge=25,le=65)
    erv_efficiency:float=Field(default=.7,ge=.45,le=.85)
    site_width_m:float=Field(default=34,ge=8,le=200)
    site_depth_m:float=Field(default=26,ge=8,le=200)
    setback_m:float=Field(default=3,ge=0,le=20)
    goal:Literal['balanced','cooling','winter','material']='balanced'
    prompt:str=Field(default='',max_length=1000)
    latitude:float=Field(default=36.4,ge=33,le=39)
    longitude:float=Field(default=127.4,ge=124,le=132)
    occupants_per_classroom:int=Field(default=30,ge=10,le=60)
    wall_u:float=Field(default=.4,ge=.15,le=1.2)
    window_shgc:float=Field(default=.45,ge=.2,le=.7)
    obstruction_altitude_deg:float=Field(default=0,ge=0,le=45)
    budget_krw:float|None=Field(default=None,ge=0,le=100000000000)
    wind_speed_m_s:float=Field(default=3,ge=0,le=60)
    wind_from_deg:float=Field(default=180,ge=0,lt=360)

def vector(p):return [int(p.layout=='eight'),p.azimuth_deg,p.projection_m,p.drop_m,p.erv_efficiency,p.occupants_per_classroom,p.wall_u,p.window_shgc,p.obstruction_altitude_deg]

def planning_cost(p,projection,drop,erv):
    """Same default unit-rate budget as costing.py, vectorizable for search."""
    two=p.layout=='two';floors=1 if two else 2;area=72 if two else 288;roof=72 if two else 144;frame=63 if two else 119;sets=1 if two else 4
    shade=np.round(24*floors*projection*np.sqrt(1+(drop/(projection-.48))**2),1)
    subtotal=area*1250000+frame*140000+shade*240000+roof*160000+sets*3200000*(1+np.maximum(0,erv-.7)*2)
    return subtotal*1.05*1.1*1.1

@lru_cache(maxsize=1)
def weather():
    import pandas as pd
    import pvlib
    df,meta=pvlib.iotools.read_epw(EPW,coerce_year=2025)
    if len(df)!=8760:raise ValueError('Expected 8760 weather hours')
    for col in ['temp_air','relative_humidity','dni','dhi','ghi']:
        if not np.isfinite(df[col]).all():raise ValueError('Weather contains missing values')
    if df[['dni','dhi','ghi']].max().max()>=9999:raise ValueError('EPW missing irradiance sentinel')
    times=df.index+pd.Timedelta(minutes=30)
    pos=pvlib.solarposition.get_solarposition(times,meta['latitude'],meta['longitude'])
    alt=np.radians(pos.apparent_elevation.to_numpy());az=np.radians(pos.azimuth.to_numpy())
    occ=((times.hour>=8)&(times.hour<18)&(times.dayofweek<5)).astype(float)
    return {'df':df,'meta':meta,'alt':alt,'az':az,'occ':occ,'months':times.month.to_numpy(),'hash':hashlib.sha256(EPW.read_bytes()).hexdigest()}

def hourly(x,series=False):
    """No EnergyPlus claim: single-zone occupied-hour steady-state heat balance."""
    w=weather();df=w['df'];two=int(round(x[0]))==0;floors=1 if two else 2;depth=6 if two else 12;area=12*depth*floors
    azimuth,projection,drop,erv=map(float,x[1:5]);people_per_class,wall_u,shgc,horizon=map(float,x[5:9]);occ=w['occ'];t=df.temp_air.to_numpy()
    dni=df.dni.to_numpy();diff=df.dhi.to_numpy();ghi=df.ghi.to_numpy();alt=w['alt'];az=w['az']
    solar=np.zeros(8760);unshaded=np.zeros(8760);front_block=np.zeros(8760);front_inc=np.zeros(8760)
    glass_total=0
    for delta,width,ratio in [(0,12,.35),(180,12,.15),(90,depth,.10),(270,depth,.10)]:
        incidence=np.maximum(0,np.cos(alt)*np.cos(az-math.radians(azimuth+delta)))
        incidence=np.where(alt>0,incidence,0)
        blocked=np.clip((2.95-(3.4-drop-projection*np.maximum(0,np.sin(alt))/np.maximum(incidence,1e-6)))/1.75,0,1) if delta in (0,180) else np.zeros(8760)
        beam=np.where(np.degrees(alt)>=horizon,dni*incidence,0);glass=width*3.3*floors*ratio;glass_total+=glass
        solar+=(beam*(1-blocked)+diff*.5+ghi*.1)*glass*shgc
        unshaded+=(beam+diff*.5+ghi*.1)*glass*shgc
        if delta==0:front_block=blocked;front_inc=beam
    wall=2*(12+depth)*3.3*floors;roof=12*depth
    ua=(wall-glass_total)*wall_u+glass_total*1.8+roof*(.25+.4)
    persons=people_per_class*(4 if not two else 1);flow=persons*21.6
    h=ua+.33*flow*(1-erv);internal=(persons*70+area*8)*occ
    heating=np.maximum(0,h*(20-t)-solar-internal)*occ
    sensible=np.maximum(0,h*(t-26)+solar+internal)*occ
    saturation=lambda temp:610.94*np.exp(17.625*temp/(temp+243.04))
    pws=saturation(t)*df.relative_humidity.to_numpy()/100
    humidity=.622*pws/(101325-pws);inside=.622*saturation(26)*.5/(101325-saturation(26)*.5)
    latent=(np.maximum(0,humidity-inside)*(1-.55)*flow/3600*1.2*2501000+persons*45)*occ
    cooling=sensible+latent
    elec=(heating/3+cooling/3.2)/1000
    summer=np.isin(w['months'],[6,7,8])&(occ>0);winter=np.isin(w['months'],[12,1,2])&(occ>0)
    summer_shade=float(np.sum(front_block[summer]*front_inc[summer])/max(1,np.sum(front_inc[summer])))
    winter_admit=float(np.sum((1-front_block[winter])*front_inc[winter])/max(1,np.sum(front_inc[winter])))
    # Objectives: annual HVAC electricity estimate; winter blocked direct solar; material proxy.
    material=2*12*floors*projection*np.sqrt(1+(drop/(projection-.48))**2)
    out=np.array([elec.sum(),cooling.max()/1000,100*summer_shade,100*winter_admit,material])
    if not series:return out
    return {'annual_hvac_kwh':round(out[0]),'peak_cooling_kw':round(out[1],2),'summer_shade_pct':round(out[2],1),'winter_admission_pct':round(out[3],1),'shade_area_proxy_m2':round(out[4],1),'heating_kwh':round(heating.sum()/3000),'cooling_kwh':round(cooling.sum()/3200),'monthly_kwh':[round(float(elec[w['months']==m].sum())) for m in range(1,13)],'hours':8760,'occupants':persons,'heating_cop':3,'cooling_cop':3.2,'latent_erv_efficiency':.55,'method':VERSION,'weather':'대전 TMYx 2009–2023','source':SOURCE}

def train(n=3200):
    import joblib
    from sklearn.ensemble import ExtraTreesRegressor
    from sklearn.multioutput import MultiOutputRegressor
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import mean_absolute_error,r2_score
    start=time.perf_counter();rng=np.random.default_rng(42)
    X=np.column_stack([rng.integers(0,2,n),rng.uniform(90,270,n),rng.uniform(.65,1.4,n),rng.uniform(.05,.4,n),rng.uniform(.45,.85,n),rng.integers(10,61,n),rng.uniform(.15,1.2,n),rng.uniform(.2,.7,n),rng.uniform(0,45,n)])
    Y=np.array([hourly(x) for x in X]);a,b,c,d=train_test_split(X,Y,test_size=.2,random_state=42)
    model=MultiOutputRegressor(ExtraTreesRegressor(n_estimators=128,min_samples_leaf=2,random_state=42,n_jobs=1),n_jobs=2).fit(a,c)
    pred=model.predict(b);mae=np.mean(np.abs(pred-d),axis=0)
    meta={'version':VERSION,'algorithm':'ExtraTreesRegressor','seed':42,'samples':n,'train_samples':len(a),'test_samples':len(b),'features':['layout','azimuth_deg','projection_m','drop_m','erv_efficiency','occupants_per_classroom','wall_u','window_shgc','obstruction_altitude_deg'],'targets':['annual_hvac_kwh','peak_cooling_kw','summer_shade_pct','winter_admission_pct','shade_area_proxy_m2'],'mae':mae.tolist(),'r2':r2_score(d,pred,multioutput='raw_values').tolist(),'data_origin':'대전 TMY 8760시간 + 단일존 정상상태 열수지 합성 데이터','energyplus':False,'field_calibrated':False,'weather_sha256':weather()['hash'],'weather_source':SOURCE,'seconds':round(time.perf_counter()-start,2)}
    joblib.dump(model,ART/'surrogate.joblib');(ART/'model-card.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8');np.savez_compressed(ART/'training-data.npz',X=X,Y=Y)
    return meta

@lru_cache(maxsize=1)
def surrogate():
    import joblib
    if not (ART/'surrogate.joblib').exists():raise RuntimeError('학습 모델이 없습니다. python -m app.design_ai train 실행 필요')
    meta=json.loads((ART/'model-card.json').read_text(encoding='utf8'))
    if meta['weather_sha256']!=weather()['hash'] or meta['version']!=VERSION:raise RuntimeError('모델과 기상/계산 버전이 다릅니다. 재학습이 필요합니다.')
    model=joblib.load(ART/'surrogate.joblib')
    # Inference shares a bounded web instance; extra joblib processes duplicate
    # the forest and numerical runtime without improving the service contract.
    model.n_jobs=1
    for estimator in model.estimators_:
        estimator.n_jobs=1
    return model,meta

def fit(p,az,projection):
    a=math.radians(az-180);d=6 if p.layout=='two' else 12;margin=2*max(1.15,projection)+2*p.setback_m
    return max(12*abs(math.cos(a))+d*abs(math.sin(a))+margin-p.site_width_m,12*abs(math.sin(a))+d*abs(math.cos(a))+margin-p.site_depth_m)

def goal_from_text(p):
    # Explicit keyword intake. No claim that this is a language model.
    text=p.prompt
    winter=any(s in text for s in ['겨울','난방','햇빛','채광'])
    summer=any(s in text for s in ['여름','과열','냉방'])
    if winter and summer:return 'balanced'
    if winter:return 'winter'
    if summer:return 'cooling'
    if any(s in text for s in ['자재','비용','저렴','경제']):return 'material'
    return p.goal

def search(p):
    from pymoo.core.problem import Problem
    from pymoo.algorithms.moo.nsga2 import NSGA2
    from pymoo.optimize import minimize
    model,meta=surrogate();goal=goal_from_text(p);start=time.perf_counter();trace=[]
    class DesignProblem(Problem):
        def __init__(self):super().__init__(n_var=4,n_obj=3,n_ieq_constr=2,xl=np.array([90,.65,.05,.45]),xu=np.array([270,1.4,.4,.85]))
        def _evaluate(self,X,out,*args,**kwargs):
            features=np.column_stack([np.full(len(X),int(p.layout=='eight')),X,np.tile(vector(p)[5:],(len(X),1))]);pred=model.predict(features)
            out['F']=np.column_stack([pred[:,1] if goal=='cooling' else pred[:,0],100-pred[:,3],pred[:,4]])
            budget=(planning_cost(p,X[:,1],X[:,2],X[:,3])-p.budget_krw)/1e8 if p.budget_krw is not None else np.full(len(X),-1)
            out['G']=np.column_stack([[fit(p,row[0],row[1]) for row in X],budget])
    res=minimize(DesignProblem(),NSGA2(pop_size=64),('n_gen',24),seed=42,verbose=False)
    if res.X is None:return {'status':'no_feasible_design','candidates':[],'message':'이격거리·외곽 치수·입력 예산을 함께 만족하는 설계가 없습니다.','evaluations':res.algorithm.evaluator.n_eval}
    X=np.atleast_2d(res.X);F=np.atleast_2d(res.F)
    weights={'balanced':[.55,.25,.2],'cooling':[.85,.05,.1],'winter':[.2,.7,.1],'material':[.2,.05,.75]}[goal]
    norm=(F-F.min(axis=0))/np.maximum(np.ptp(F,axis=0),1e-6);order=np.argsort(norm@weights)
    # Candidate delivery uses a planning grid, not continuous optimizer precision.
    # Recheck the rounded geometry and the same itemized default rates as costing.py.
    # Imports stay local because costing uses the physical helpers in this module.
    from .costing import estimate,CostInput
    fields=['azimuth_deg','projection_m','drop_m','erv_efficiency']
    steps=np.array([1,.005,.005,.01]);rounded=np.round(np.round(X/steps)*steps,3)
    rounded=np.clip(rounded,[90,.65,.05,.45],[270,1.4,.4,.85])
    unique=[];seen=set();budgets={};cost_scopes={}
    for i in order:
        i=int(i);key=tuple(rounded[i])
        if key in seen:continue
        seen.add(key)
        params=DesignInput.model_validate({**p.model_dump(),**dict(zip(fields,map(float,rounded[i])))})
        if fit(params,params.azimuth_deg,params.projection_m)>0:continue
        priced=estimate(CostInput(parameters=params));total=priced['total_krw']
        if p.budget_krw is not None and total>p.budget_krw:continue
        budgets[i]=total;cost_scopes[i]=priced['estimate_scope'];unique.append(i)
    if not unique:return {'status':'no_feasible_design','candidates':[],'message':'설계 입력 단위 적용 후 이격거리·예산을 만족하는 후보가 없습니다.','evaluations':res.algorithm.evaluator.n_eval}
    picked=[]
    for i in unique:
        if not picked or all(np.linalg.norm((rounded[i]-rounded[k])/np.array([180,.75,.35,.4]))>.12 for k in picked):picked.append(i)
        if len(picked)==3:break
    if len(picked)<3:picked=list(dict.fromkeys(picked+unique))[:3]
    baseline=hourly(vector(p),True);candidates=[]
    for rank,i in enumerate(picked):
        vals=[int(p.layout=='eight'),*rounded[i],*vector(p)[5:]];actual=hourly(vals,True);pred=model.predict([vals])[0]
        params=p.model_dump();params.update(dict(zip(fields,map(float,rounded[i]))))
        incomplete=cost_scopes[i]=='partial'
        candidates.append({'id':f'option-{rank+1}','parameters':params,'prediction_kwh':round(float(pred[0])),'verified':actual,'prediction_error_kwh':round(float(pred[0])-actual['annual_hvac_kwh']),'delta_kwh':actual['annual_hvac_kwh']-baseline['annual_hvac_kwh'],'geometry_verified':False,'budget_estimate_krw':None if incomplete else budgets[i],'priced_reference_krw':budgets[i],'estimate_scope':cost_scopes[i],'parameter_steps':dict(zip(fields,map(float,steps))),'recommendation_basis':{'goal':goal,'site_constraint':'passed','budget_constraint':'incomplete' if incomplete else 'not_set' if p.budget_krw is None else 'passed','status':'budget_review_required' if incomplete and p.budget_krw is not None else 'basic_model_comparison','performance_scope':'basic_model_roof_and_facade_unmodelled','wind':'manual_reference_only','obstruction':'uniform_horizon_approximation'}})
    candidates.sort(key=lambda c: c['verified']['annual_hvac_kwh'] if goal=='balanced' else c['verified']['peak_cooling_kw'] if goal=='cooling' else -c['verified']['winter_admission_pct'] if goal=='winter' else c['verified']['shade_area_proxy_m2'])
    predictions=model.predict(np.column_stack([np.full(len(X),int(p.layout=='eight')),X,np.tile(vector(p)[5:],(len(X),1))]))
    return {'status':'succeeded','goal':goal,'intent_method':'keyword_rules','baseline':baseline,'candidates':candidates,'pareto':[{'annual_hvac_kwh':round(float(row[0])),'winter_admission_pct':round(float(row[3]),1),'shade_area_proxy_m2':round(float(row[4]),1)} for row in predictions],'evaluations':res.algorithm.evaluator.n_eval,'seconds':round(time.perf_counter()-start,2),'model_card':meta,'method':'ExtraTrees surrogate → NSGA-II → top 3 hourly physics recheck','limitations':['연간 결과는 표준기상년·가정 스케줄의 간이 예측입니다. 실제 사용량 또는 EnergyPlus 결과가 아닙니다.','겨울 직달일사 유입은 조도·채광률과 다릅니다.','비용은 기본 단가의 부분 산정액입니다. 형상 수량·단가 미산정 시 예산 충족 판단 보류이며 최종 비용에서 재검토합니다.','바람은 입력 참고값이며 CFD·풍압·자연환기 성능 검증에 사용하지 않습니다.','지붕 형태·경사 및 외피 방식·개구율은 연간 학습 모델·탐색 목적에 미반영입니다. 실제 메시 일사 결과는 별도 계산이며 냉난방 개선량과 동일하지 않습니다.']}

if __name__=='__main__':
    import sys
    print(json.dumps(train() if 'train' in sys.argv else search(DesignInput()),ensure_ascii=False,indent=2))
