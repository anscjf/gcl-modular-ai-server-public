"""Bounded, explicitly low-Re 2-D D2Q9 TRT flow computation.

Reference runs use an explicitly reported *different viscosity*, never silently
pretend to solve full-scale atmospheric building aerodynamics. No paid service.
"""
import hashlib
import json
import math
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import Field, model_validator

from .design_ai import DesignInput, ROOT
from .schemas import StrictModel

router = APIRouter(prefix='/api/simulation', tags=['2D reference CFD'])
VERSION = 'd2q9-trt-reference-v1'
AIR_NU = 1.5e-5  # fixed near-room-temperature kinematic viscosity, m2/s
C = np.array([(0,0),(1,0),(0,1),(-1,0),(0,-1),(1,1),(-1,1),(-1,-1),(1,-1)])
W = np.array([4/9,1/9,1/9,1/9,1/9,1/36,1/36,1/36,1/36])
OPP = [0,3,4,1,2,7,8,5,6]
SLOT = threading.BoundedSemaphore(1)
RESULT_DIR = ROOT/'data'/'cfd'
SOURCES = [
    {'title':'Ginzburg et al. · Two-Relaxation-Time Lattice Boltzmann Scheme',
     'url':'https://www.global-sci.com/cicp/article/view/5523','supports':'대칭·반대칭 분포의 TRT 충돌 연산'},
    {'title':'Zou & He · Pressure / velocity and halfway bounce-back boundaries',
     'url':'https://arxiv.org/abs/comp-gas/9611001','supports':'D2Q9 입구 유속·벽면 반사 경계조건'},
    {'title':'Guo, Zheng & Shi · Discrete lattice effects on forcing',
     'url':'https://doi.org/10.1103/PhysRevE.65.046308','supports':'검증용 체적력 Poiseuille 유동'},
    {'title':'NASA Glenn · Reynolds number',
     'url':'https://www.grc.nasa.gov/www/k-12/airplane/reynolds.html','supports':'Re = UL/ν 및 상사 조건'},
]


class CFDInput(StrictModel):
    parameters: DesignInput = Field(default_factory=DesignInput)
    mode: Literal['reference_2d','physical_air'] = 'reference_2d'
    reynolds: float = Field(default=40, ge=20, le=100, strict=True)
    resolution: int = Field(default=12, ge=12, le=20, strict=True)
    max_steps: int = Field(default=6000, ge=1000, le=24000, strict=True)
    tolerance: float = Field(default=0.0001, ge=0.00001, le=0.001, strict=True)
    wind_speed_m_s: float | None = Field(default=None, gt=0, le=30, strict=True)
    wind_from_deg: float | None = Field(default=None, ge=0, lt=360, strict=True)

    @model_validator(mode='after')
    def applicable(self):
        if self.wind_speed_m_s is None:
            self.wind_speed_m_s = self.parameters.wind_speed_m_s
        if self.wind_from_deg is None:
            self.wind_from_deg = self.parameters.wind_from_deg
        if not 0 < self.wind_speed_m_s <= 30:
            raise ValueError('유속은 0 초과 30 m/s 이하 입력 필요')
        actual_re = self.wind_speed_m_s * 12 / AIR_NU
        if self.mode == 'physical_air' and not 20 <= actual_re <= 100:
            raise ValueError(f'실제 공기 Re {actual_re:,.0f}: 2D 층류 해석 범위 20~100 초과. reference_2d는 다른 점성의 별도 기준 해석')
        return self


def equilibrium(rho, ux, uy):
    directions=C.astype(ux.dtype,copy=False)
    weights=W.astype(rho.dtype,copy=False)
    cu = directions[:,0,None,None]*ux + directions[:,1,None,None]*uy
    return weights[:,None,None]*rho*(1 + 3*cu + 4.5*cu*cu - 1.5*(ux*ux+uy*uy))


def moments(f, solid):
    rho = f.sum(axis=0)
    safe = np.where(solid, 1, rho)
    ux = (f[1]+f[5]+f[8]-f[3]-f[6]-f[7])/safe
    uy = (f[2]+f[5]+f[6]-f[4]-f[7]-f[8])/safe
    ux[solid] = uy[solid] = 0
    return rho, ux, uy


def collide(f, rho, ux, uy, tau):
    delta=f-equilibrium(rho,ux,uy)
    opposite=delta[OPP]
    tau_odd=.5+(3/16)/(tau-.5)
    return f-(delta+opposite)*(.5/tau)-(delta-opposite)*(.5/tau_odd)


def wall_links(solid):
    return [(~solid) & np.roll(solid,(-int(cy),-int(cx)),axis=(0,1)) for cx,cy in C]


def stream_bounce(post, solid, links):
    streamed = np.empty_like(post)
    for i,(cx,cy) in enumerate(C):
        streamed[i] = np.roll(post[i],(int(cy),int(cx)),axis=(0,1))
    # Mid-link reflection; mass leaving a fluid node toward solid returns there.
    for i in range(1,9):
        streamed[OPP[i],links[i]] = post[i,links[i]]
    streamed[:,solid] = W[:,None]
    return streamed


def open_boundaries(f, inlet_u):
    # Zou/He velocity inlet (uy=0). First-order zero-gradient outlet for
    # incoming populations; avoids a pressure-reflecting closed acoustic cavity.
    rho=(f[0,:,0]+f[2,:,0]+f[4,:,0]+2*(f[3,:,0]+f[6,:,0]+f[7,:,0]))/(1-inlet_u)
    f[1,:,0]=f[3,:,0]+2*rho*inlet_u/3
    f[5,:,0]=f[7,:,0]+(f[4,:,0]-f[2,:,0])/2+rho*inlet_u/6
    f[8,:,0]=f[6,:,0]+(f[2,:,0]-f[4,:,0])/2+rho*inlet_u/6
    f[[3,6,7],:,-1]=f[[3,6,7],:,-2]
    # Transverse periodicity is supplied by streaming. This avoids artificial
    # inlet/slip-wall corner constraints; array pitch is explicitly 10 L.


def geometry(data):
    n=data.resolution; dx=12/n
    x=(np.arange(18*n)+.5)*dx-5*12
    y=(np.arange(10*n)+.5)*dx-5*12
    xx,yy=np.meshgrid(x,y)
    # Meteorological wind-from bearing: grid +x is downwind; +y is its left.
    bearing=math.radians(data.wind_from_deg)
    ex=np.array([-math.sin(bearing),-math.cos(bearing)])
    ey=np.array([-ex[1],ex[0]])
    east=xx*ex[0]+yy*ey[0];north=xx*ex[1]+yy*ey[1]
    az=math.radians(data.parameters.azimuth_deg)
    along=east*(-math.cos(az))+north*math.sin(az)
    depth=east*math.sin(az)+north*math.cos(az)
    halfdepth=3 if data.parameters.layout=='two' else 6
    solid=(np.abs(along)<6)&(np.abs(depth)<halfdepth)
    return x,y,solid,ex,ey


def solve(data: CFDInput, time_limit=55., checkpoint=None):
    started=time.monotonic()
    x,y,solid,ex,ey=geometry(data)
    actual_re=data.wind_speed_m_s*12/AIR_NU
    reynolds=actual_re if data.mode=='physical_air' else data.reynolds
    inlet_u=.04
    nu=inlet_u*data.resolution/reynolds
    tau=.5+3*nu
    shape=solid.shape;rho=np.ones(shape,dtype=np.float32);ux=np.full(shape,inlet_u,dtype=np.float32);uy=np.zeros(shape,dtype=np.float32)
    ux[solid]=0;f=equilibrium(rho,ux,uy);links=wall_links(solid)
    previous=np.stack([ux,uy]);history=[];reason='iteration_limit';stable=0
    residual=None;imbalance=None
    minimum_steps=math.ceil(shape[1]/inlet_u)
    # Internal server-owned state only. No serialized populations are accepted
    # from callers. Preserve the previous 100-step comparison and stable count
    # across slices; restarting these would change the convergence decision.
    step=0;elapsed_before=0.
    if checkpoint:
        f=checkpoint['f'];previous=checkpoint['previous'];history=list(checkpoint['history'])
        step=checkpoint['step'];stable=checkpoint['stable'];residual=checkpoint['residual']
        imbalance=checkpoint['imbalance'];elapsed_before=checkpoint['elapsed_seconds']
        reason=checkpoint['reason']
    final=reason=='converged' or step>=data.max_steps
    with np.errstate(over='raise',invalid='raise',divide='raise'):
        try:
            for step in range(step+1,data.max_steps+1) if not final else ():
                rho,ux,uy=moments(f,solid)
                post=collide(f,rho,ux,uy,tau)
                f=stream_bounce(post,solid,links)
                open_boundaries(f,inlet_u)
                if step%100:
                    continue
                rho,ux,uy=moments(f,solid)
                speed=np.hypot(ux,uy)
                if not np.isfinite(f).all() or rho[~solid].min()<.8 or rho[~solid].max()>1.2 or speed.max()>.18:
                    raise FloatingPointError(f'LBM step={step}, density={rho[~solid].min():.3f}..{rho[~solid].max():.3f}, speed={speed.max():.3f}')
                now=np.stack([ux,uy])
                residual=float(np.linalg.norm(now-previous)/max(np.linalg.norm(now),1e-12))
                previous=now.copy()
                incoming=float(np.sum(rho[:,0]*ux[:,0]));outgoing=float(np.sum(rho[:,-1]*ux[:,-1]))
                imbalance=abs(incoming-outgoing)/max(abs(incoming),1e-12)
                history.append({'step':step,'velocity_change_l2':residual,'mass_flux_imbalance':imbalance})
                stable=stable+1 if residual<data.tolerance and imbalance<.005 and step>=minimum_steps else 0
                if stable>=3:
                    reason='converged';break
                if time.monotonic()-started>time_limit:
                    reason='time_limit';break
        except FloatingPointError as exc:
            raise HTTPException(422,f'수치 불안정: 밀도·격자 마하수 허용 범위 초과. 해석 결과 미제공 ({exc})') from exc
    if reason!='converged' and step>=data.max_steps:reason='iteration_limit'
    elapsed=elapsed_before+time.monotonic()-started
    if checkpoint is not None:
        checkpoint.update(f=f,previous=previous,history=history,step=step,stable=stable,
                          residual=residual,imbalance=imbalance,elapsed_seconds=elapsed,reason=reason)
    rho,ux,uy=moments(f,solid);speed=np.hypot(ux,uy)
    reference_density=float(rho[:,-1].mean())
    cp=(rho-reference_density)/3/(.5*reference_density*inlet_u**2)
    # Solidity remains a separate mask. Nulls prevent plots implying fluid in walls.
    def field(a):
        a=np.round(a,6).astype(object);a[solid]=None;return a.tolist()
    canonical=json.dumps(data.model_dump(mode='json'),sort_keys=True,separators=(',',':'))
    effective_nu=data.wind_speed_m_s*12/reynolds
    return {
        'version':VERSION,'input':data.model_dump(mode='json'),
        'input_fingerprint':hashlib.sha256(canonical.encode()).hexdigest(),
        'status':reason,'converged':reason=='converged','elapsed_seconds':round(elapsed,3),
        'label':'2차원 저 Re 기준 유동' if data.mode=='reference_2d' else '2차원 저속 공기 유동',
        'scope':{'mode':data.mode,'actual_air_reynolds':actual_re,'solved_reynolds':reynolds,
                 'reference_length_m':12,'air_kinematic_viscosity_m2_s':AIR_NU,
                 'effective_kinematic_viscosity_m2_s':effective_nu,
                 'viscosity_multiplier':effective_nu/AIR_NU,'full_scale_wind_prediction':False,
                 'structural_pressure_usable':False,'turbulence_model':None},
        'grid':{'nx':shape[1],'ny':shape[0],'dx_m':12/data.resolution,'x_m':x.tolist(),'y_m':y.tolist(),
                'orientation':'x 하류 방향, y 좌측; 각 배열은 y행·x열',
                'east_unit':ex.tolist(),'north_crosswind_unit':ey.tolist(),
                'world_transform':'east=x*east_unit[0]+y*north_crosswind_unit[0]; north=x*east_unit[1]+y*north_crosswind_unit[1]'},
        'geometry':{'layout':data.parameters.layout,'azimuth_deg':data.parameters.azimuth_deg,
                    'footprint_m':[12,6 if data.parameters.layout=='two' else 12],
                    'solid_cells':int(solid.sum()),'staircase_boundary':True,
                    'omitted':['건물 높이·지붕·차양','외피 개구율·골조','지형·인접 건물','열·부력·난류·대기 경계층']},
        'fields':{'u_ratio':field(ux/inlet_u),'v_ratio':field(uy/inlet_u),'speed_ratio':field(speed/inlet_u),
                  'cp':field(cp),'solid':solid.tolist()},
        'diagnostics':{'steps':step,'residual':residual,'residual_definition':'100 time steps 간 유속장 상대 L2 변화',
                       'mass_flux_imbalance':imbalance,'mass_balance_limit':.005,'tolerance':data.tolerance,
                       'stable_checks_required':3,'minimum_convergence_steps':minimum_steps,
                       'max_lattice_mach':float(speed.max()*math.sqrt(3)),
                       'density_min':float(rho[~solid].min()),'density_max':float(rho[~solid].max()),
                       'outlet_reference_density':reference_density,
                       'precision':'float32','tau':tau,'tau_odd':.5+(3/16)/(tau-.5),'trt_magic_parameter':3/16,
                       'lattice_viscosity':nu,'lattice_inlet_velocity':inlet_u,
                       'advective_time_L_over_U':step*inlet_u/data.resolution,'history':history},
        'boundary_conditions':{'inlet':'균일 유속 · Zou/He ux=0.04, uy=0',
                               'outlet':'유입 분포 1차 영구배 유출 · 출구 평균 압력 기준',
                               'sides':'상하 주기 경계 · 반복 간격 120m (10L)',
                               'obstacle':'halfway bounce-back · 점착벽',
                               'initial':'장애물 외 균일 유속·밀도 1'},
        'formulas':['Re=U L/ν','ν_lattice=(τ−0.5)/3','p_lattice=ρ/3',
                    'Cp=(ρ−ρ_outlet)/(1.5 ρ_outlet U_lattice²)','TRT: f*=f−δf_even/τ_even−δf_odd/τ_odd',
                    '(τ_even−0.5)(τ_odd−0.5)=3/16'],
        'limitations':['현장 바람의 3차원 난류 해석·풍압 설계·구조 안전 판정 미지원',
                       'reference_2d는 명시된 등가 점성의 기준 문제. 실제 공기와 Re 불일치 시 풍압·유속 예측 전용 불가',
                       '격자 수렴 연구 이전의 계단형 평면 장애물 해석. 계산 종료와 정상 수렴 구분',
                       '횡방향 120m 주기 배열의 유한 영역. 고립 건물 무한 영역과 차이 존재',
                       '바람 세기 변경은 기준 Re 모드에서 유속비 형상 변화 없음. 풍향·평면 형상·해석 Re 변화 반영'],
        'sources':SOURCES,
    }


@router.post('/cfd')
def run_cfd(data: CFDInput):
    if not SLOT.acquire(blocking=False):
        raise HTTPException(429,'유동 계산 진행 중 · 완료 후 재요청',headers={'Retry-After':'15'})
    try:
        return store_result(solve(data))
    finally:
        SLOT.release()


def store_result(result):
    """Persist an already computed server result; never an API input shape."""
    identity=str(uuid.uuid4())
    result.update(id=identity,created_at=datetime.now(timezone.utc).isoformat(),
                  artifacts={'json':f'/api/simulation/cfd/{identity}/json',
                             'pdf':f'/api/simulation/cfd/{identity}/pdf'})
    RESULT_DIR.mkdir(parents=True,exist_ok=True)
    temp=RESULT_DIR/f'{identity}.tmp'
    try:
        temp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding='utf8')
        temp.replace(RESULT_DIR/f'{identity}.json')
    finally:
        temp.unlink(missing_ok=True)
    return result


def result_path(identity):
    try:
        canonical=str(uuid.UUID(identity))
    except (ValueError,AttributeError,TypeError):
        raise HTTPException(404,'유동 해석 결과 없음')
    path=RESULT_DIR/f'{canonical}.json'
    if not path.is_file():
        raise HTTPException(404,'유동 해석 결과 없음')
    return path


@router.get('/cfd/{identity}/json')
def download_json(identity: str):
    return FileResponse(result_path(identity),media_type='application/json',filename='modular-ai-cfd.json')


@router.get('/cfd/{identity}/pdf')
def download_pdf(identity: str):
    from .cfd_report import render_pdf
    result=json.loads(result_path(identity).read_text(encoding='utf8'))
    return Response(render_pdf(result),media_type='application/pdf',
                    headers={'Content-Disposition':'attachment; filename="modular-ai-cfd.pdf"',
                             'X-CFD-Status':result['status']})


def poiseuille_benchmark(height=16, steps=4000, tau=.8, acceleration=1e-5):
    """Periodic-x force-driven channel; same collision/stream/wall kernels.

    Guo forcing + half-force macroscopic velocity; analytical plane Poiseuille
    profile at halfway wall coordinates. Test-only function, no public endpoint.
    """
    shape=(height+2,8);solid=np.zeros(shape,dtype=bool);solid[[0,-1]]=True
    links=wall_links(solid);rho=np.ones(shape);ux=np.zeros(shape);uy=np.zeros(shape)
    f=equilibrium(rho,ux,uy)
    for _ in range(steps):
        rho,ux,uy=moments(f,solid);ux[~solid]+=acceleration/2
        cu=C[:,0,None,None]*ux+C[:,1,None,None]*uy
        raw=W[:,None,None]*(3*(C[:,0,None,None]-ux)+9*cu*C[:,0,None,None])*acceleration*rho
        tau_odd=.5+(3/16)/(tau-.5)
        forcing=(raw+raw[OPP])*.5*(1-.5/tau)+(raw-raw[OPP])*.5*(1-.5/tau_odd)
        post=collide(f,rho,ux,uy,tau)+forcing
        f=stream_bounce(post,solid,links)
    rho,ux,uy=moments(f,solid);computed=ux[1:-1].mean(axis=1)+acceleration/2
    coordinate=np.arange(height)+.5;nu=(tau-.5)/3
    analytical=acceleration*coordinate*(height-coordinate)/(2*nu)
    return {'relative_l2_error':float(np.linalg.norm(computed-analytical)/np.linalg.norm(analytical)),
            'computed':computed.tolist(),'analytical':analytical.tolist(),
            'mass_relative_error':float(abs(rho[~solid].mean()-1))}
