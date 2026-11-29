"""Real linear-elastic 3D frame FE analysis using PyNite, with explicit idealization.

This model represents module core centre-lines. It does not certify the rendered
facade, inclined ribs, connections, foundations, buckling or local plate strength.
All solver quantities use N, m, Pa, rad. Public result fields state their units.
"""
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import time
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import Field, model_validator

from .schemas import StrictModel
from .design_ai import DesignInput
from .environment_loads import ScenarioProvenance, verify_fem_provenance
from .analysis_resource import FEM_GATE as GATE

router=APIRouter(prefix='/api/simulation',tags=['Frame finite elements'])
SOLVER_VERSION=importlib.metadata.version('PyNiteFEA')
MODEL_VERSION='module-core-frame-v2'
COMBO='service'
GRAVITY=9.80665
ROOT=Path(__file__).resolve().parents[1]


@lru_cache(maxsize=2)
def _source_hash(layout):
    path=ROOT/'web/models'/f'{layout}.glb'
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


class FEMInput(StrictModel):
    parameters:DesignInput|None=None
    layout:Literal['two','eight']='two'
    elastic_modulus_gpa:float=Field(default=200,ge=1,le=400)
    poisson_ratio:float=Field(default=.3,ge=0,le=.45)
    section_width_mm:float=Field(default=150,ge=50,le=500)
    section_depth_mm:float=Field(default=150,ge=50,le=500)
    thickness_mm:float=Field(default=6,ge=2,le=30)
    yield_strength_mpa:float=Field(default=235,ge=50,le=1000)
    density_kg_m3:float=Field(default=7850,ge=100,le=25000)
    roof_dead_kpa:float=Field(default=.75,ge=0,le=20)
    roof_live_kpa:float=Field(default=.5,ge=0,le=20)
    roof_snow_kpa:float=Field(default=0,ge=0,le=20)
    scenario_provenance:ScenarioProvenance|None=None
    floor_dead_kpa:float=Field(default=1.5,ge=0,le=20)
    floor_live_kpa:float=Field(default=3,ge=0,le=20)
    lateral_pressure_kpa:float=Field(default=.5,ge=0,le=10)
    lateral_direction_deg:float=Field(default=0,ge=0,lt=360)
    include_self_weight:bool=True
    support:Literal['fixed','pinned']='fixed'

    @model_validator(mode='after')
    def consistent(self):
        if self.parameters is not None:self.layout=self.parameters.layout
        verify_fem_provenance(self)
        if 2*self.thickness_mm>=min(self.section_width_mm,self.section_depth_mm):
            raise ValueError('각형강관 두께는 짧은 변 절반 미만 필요')
        if self.thickness_mm/min(self.section_width_mm,self.section_depth_mm)>.15:
            raise ValueError('박벽 비틀림 근사 범위: 두께/짧은 변 0.15 이하 필요')
        return self


def section_properties(p):
    b=p.section_width_mm/1000;h=p.section_depth_mm/1000;t=p.thickness_mm/1000
    area=b*h-(b-2*t)*(h-2*t)
    iy=(b*h**3-(b-2*t)*(h-2*t)**3)/12
    iz=(h*b**3-(h-2*t)*(b-2*t)**3)/12
    # Bredt-Batho closed thin-wall torsion. Sharp-corner RHS, no fillets.
    enclosed=(b-t)*(h-t);j=4*enclosed**2/(2*(b+h-2*t)/t)
    return {'area_m2':area,'iy_m4':iy,'iz_m4':iz,'j_m4':j,'width_m':b,'depth_m':h,'thickness_m':t,
            'elastic_modulus_pa':p.elastic_modulus_gpa*1e9,'shear_modulus_pa':p.elastic_modulus_gpa*1e9/(2*(1+p.poisson_ratio)),
            'section_type':'RHS sharp corners','torsion_method':'Bredt-Batho thin-walled closed section'}


def _model(section,density=7850):
    from Pynite import FEModel3D
    model=FEModel3D()
    e=section['elastic_modulus_pa'];g=section['shear_modulus_pa'];nu=e/(2*g)-1
    model.add_material('steel',e,g,nu,density*GRAVITY)
    model.add_section('RHS',section['area_m2'],section['iy_m4'],section['iz_m4'],section['j_m4'])
    model.add_load_combo(COMBO,{'service':1.0})
    return model


def __getattr__(name):
    if name=='FEModel3D':
        from Pynite import FEModel3D
        return FEModel3D
    raise AttributeError(name)


def _trib(values,i):
    return ((values[i]-values[i-1])/2 if i else 0)+((values[i+1]-values[i])/2 if i+1<len(values) else 0)


def generate_frame(p):
    section=section_properties(p);model=_model(section,p.density_kg_m3)
    xs=[-5.92,-2.,2.,5.92]
    ys=[-2.95,0.,2.95] if p.layout=='two' else [-5.95,-3.,0.,3.,5.95]
    zs=[.46,3.34] if p.layout=='two' else [.46,3.34,3.76,6.64]
    angle=math.radians(180-(p.parameters.azimuth_deg if p.parameters else 180))
    def coord(x,y,z):return [x*math.cos(angle)-y*math.sin(angle),x*math.sin(angle)+y*math.cos(angle),z]
    nodes=[];members=[];loads=[];mapping={}
    for k,z in enumerate(zs):
        for j,y in enumerate(ys):
            for i,x in enumerate(xs):
                ident=f'N{k}_{j}_{i}';position=coord(x,y,z);mapping[i,j,k]=ident
                model.add_node(ident,*position)
                fixed=[True,True,True,p.support=='fixed',p.support=='fixed',p.support=='fixed'] if k==0 else [False]*6
                model.def_support(ident,*fixed)
                nodes.append({'id':ident,'position_m':position,'support_dofs':fixed})
    def add(i,j,kind,level):
        ident=f'M{len(members)+1}';model.add_member(ident,i,j,'steel','RHS')
        members.append({'id':ident,'i':i,'j':j,'kind':kind,'level':level})
        return ident
    for k in range(len(zs)):
        for j in range(len(ys)):
            for i in range(len(xs)-1):add(mapping[i,j,k],mapping[i+1,j,k],'beam_x',k)
        for j in range(len(ys)-1):
            for i in range(len(xs)):add(mapping[i,j,k],mapping[i,j+1,k],'beam_y',k)
    for k in range(len(zs)-1):
        for j in range(len(ys)):
            for i in range(len(xs)):add(mapping[i,j,k],mapping[i,j,k+1],'stack_link' if len(zs)==4 and k==1 else 'column',k)
    positions={n['id']:np.array(n['position_m']) for n in nodes}
    def distributed(ident,direction,w,source):
        model.add_member_dist_load(ident,direction,w,w,case='service')
        member=model.members[ident];a=positions[member.i_node.name];b=positions[member.j_node.name]
        vector=np.zeros(3);vector[['FX','FY','FZ'].index(direction)]=w*member.L()
        loads.append({'kind':'member_uniform','member_id':ident,'direction':direction,'intensity_n_m':w,'force_n':vector.tolist(),'application_m':((a+b)/2).tolist(),'source':source})
    if p.include_self_weight:
        for m in members:distributed(m['id'],'FZ',-section['area_m2']*p.density_kg_m3*GRAVITY,'member_self_weight')
    nominal_depth=6 if p.layout=='two' else 12
    # Slab/roof load travels to X beams with Y tributary widths. Scaling preserves
    # the nominal 12 x 6/12 footprint despite centre-line edge offsets.
    for m in members:
        if m['kind']!='beam_x':continue
        k=m['level'];j=int(m['i'].split('_')[1])
        q=(p.roof_dead_kpa+p.roof_live_kpa+p.roof_snow_kpa) if k==len(zs)-1 else (p.floor_dead_kpa+p.floor_live_kpa) if k==0 or (len(zs)==4 and k==2) else 0
        if q:
            w=q*1000*_trib(ys,j)*nominal_depth/(ys[-1]-ys[0])*12/(xs[-1]-xs[0])
            distributed(m['id'],'FZ',-w,'roof_area_load' if k==len(zs)-1 else 'floor_area_load')
    # Equivalent uniform facade pressure, not CFD pressure transfer. Direction
    # sets global force; both floor tops receive their own 3.3 m tributary height.
    direction=np.array([math.cos(math.radians(p.lateral_direction_deg)),math.sin(math.radians(p.lateral_direction_deg)),0.])
    local_direction=np.array([math.cos(math.radians(p.lateral_direction_deg)-angle),math.sin(math.radians(p.lateral_direction_deg)-angle)])
    projected_width=nominal_depth*abs(local_direction[0])+12*abs(local_direction[1])
    for k in ([1] if p.layout=='two' else [1,3]):
        total=p.lateral_pressure_kpa*1000*projected_width*3.3
        for j in range(len(ys)):
            for i in range(len(xs)):
                ident=mapping[i,j,k];weight=_trib(xs,i)*_trib(ys,j)/((xs[-1]-xs[0])*(ys[-1]-ys[0]));force=direction*total*weight
                for label,value in zip(['FX','FY','FZ'],force):
                    if value:model.add_node_load(ident,label,float(value),case='service')
                if total:loads.append({'kind':'node','node_id':ident,'force_n':force.tolist(),'application_m':positions[ident].tolist(),'source':'equivalent_facade_pressure'})
    return model,section,nodes,members,loads


def _safe(value):
    value=float(value)
    if not math.isfinite(value):raise ValueError('Non-finite solver result')
    return value


def solve_frame(p):
    started=time.perf_counter();model,section,nodes,members,loads=generate_frame(p)
    assumptions=[
        'GLB 주 모듈 골조 중심선 기반 이상화. 모듈 접합선 양쪽 50mm 간격을 공유 절점 하나로 통합.',
        '모든 부재는 동일한 사용자 지정 각형강관. 렌더 메시의 실제 단면·중복 기둥을 자동 추출한 구조 모델 아님.',
        '절점 강접, 층간 0.42m 연결 구간은 동일 강관 연속 부재 가정. 볼트·용접·회전 스프링·기초 유연성 미포함.',
        '바닥·지붕 등분포 면하중을 X방향 보의 지배폭으로 전달. 외곽 12×6/12m 면적 보존. 지붕은 고정+활하중+적설 합산.',
        '횡하중은 입력 등가 면압의 층별 절점 하중. 법정 풍하중 조합·CFD 압력 자동 전달 아님.',
        '외피·경사 외부 리브·차양·설비·태양광·접합부는 해석 요소 미포함. 추가 중량은 면하중에 수동 반영.',
        '소변형 선형탄성 Euler-Bernoulli 3D 프레임. P-Delta·좌굴·국부좌굴·소성·전단변형·진동 미검토.',
        '단면 강도 비교는 보수적 정상응력 상한/입력 항복강도. 전단·비틀림 복합 항복 및 구조기준 적합 판정 아님.',
        '모든 하중을 계수 1.0으로 단순 동시 합산한 입력 시나리오. 법정 사용성·강도 하중조합 아님.',
    ]
    payload=p.model_dump(mode='json');fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    result={'input':payload,'input_fingerprint':fingerprint,'model_version':MODEL_VERSION,'solver':{'name':'PyNiteFEA','version':SOLVER_VERSION,'analysis':'linear_elastic_3d_frame','status':'running'},
            'units':{'position':'m','displacement':'m','rotation':'rad','stress':'MPa','force':'N','moment':'N m'},
            'nodes':nodes,'members':members,'loads':loads,'section':section,'assumptions':assumptions,'warnings':[],
            'geometry':{'axis':'X east / Y north; Z up','nominal_width_m':12,'nominal_depth_m':6 if p.layout=='two' else 12,'floors':1 if p.layout=='two' else 2,'source':f'web/models/{p.layout}.glb module aligned_post / edge_beam centre-lines','source_sha256':_source_hash(p.layout),'azimuth_deg':p.parameters.azimuth_deg if p.parameters else 180},
            'sources':[{'title':'PyNite FEModel3D official API','url':'https://pynite.readthedocs.io/en/latest/FEModel3D.html'},{'title':'PyNite beam and 3D frame examples','url':'https://pynite.readthedocs.io/en/latest/quickstart.html'}],
            'summary':None,'equilibrium':None,'structural_approval':False,'external_api_calls':0,'created_at':datetime.now(timezone.utc).isoformat()}
    return solve_assembly(p,model,section,nodes,members,loads,result,started)


def solve_assembly(p,model,section,nodes,members,loads,result,started=None):
    """Solve an explicit graph; geometry and provenance belong to its adapter."""
    started=time.perf_counter() if started is None else started
    try:
        model.analyze_linear(log=False,check_stability=True,sparse=True)
        reaction_force=np.zeros(3);reaction_moment=np.zeros(3);max_node=0.
        for item in nodes:
            node=model.nodes[item['id']]
            displacement=[_safe(getattr(node,name)[COMBO]) for name in ['DX','DY','DZ']]
            rotation=[_safe(getattr(node,name)[COMBO]) for name in ['RX','RY','RZ']]
            force=np.array([_safe(getattr(node,name)[COMBO]) for name in ['RxnFX','RxnFY','RxnFZ']])
            moment=np.array([_safe(getattr(node,name)[COMBO]) for name in ['RxnMX','RxnMY','RxnMZ']])
            reaction_force+=force;reaction_moment+=moment+np.cross(item['position_m'],force)
            item.update(displacement_m=displacement,rotation_rad=rotation,reaction_force_n=force.tolist(),reaction_moment_nm=moment.tolist())
            max_node=max(max_node,float(np.linalg.norm(displacement)))
        max_stress=0.;max_curve=0.
        for item in members:
            member=model.members[item['id']];length=member.L();rotation=member.T()[:3,:3]
            start=np.array([member.i_node.X,member.i_node.Y,member.i_node.Z]);axis=rotation[0]
            samples=[]
            for x in np.linspace(0,length,13):
                disp=rotation.T@np.array([member.deflection(d,float(x),COMBO) for d in ['dx','dy','dz']])
                axial=member.axial(float(x),COMBO);my=member.moment('My',float(x),COMBO);mz=member.moment('Mz',float(x),COMBO)
                stress=(abs(axial)/section['area_m2']+abs(my)*section['depth_m']/2/section['iy_m4']+abs(mz)*section['width_m']/2/section['iz_m4'])/1e6
                samples.append({'x_m':float(x),'position_m':(start+axis*x).tolist(),'displacement_m':[_safe(v) for v in disp],'normal_stress_mpa':_safe(stress)})
                max_curve=max(max_curve,float(np.linalg.norm(disp)))
            axial=max(abs(member.max_axial(COMBO)),abs(member.min_axial(COMBO)))
            my=max(abs(member.max_moment('My',COMBO)),abs(member.min_moment('My',COMBO)))
            mz=max(abs(member.max_moment('Mz',COMBO)),abs(member.min_moment('Mz',COMBO)))
            upper=(axial/section['area_m2']+my*section['depth_m']/2/section['iy_m4']+mz*section['width_m']/2/section['iz_m4'])/1e6
            max_stress=max(max_stress,upper)
            item.update(length_m=length,local_axes=rotation.tolist(),samples=samples,normal_stress_upper_mpa=_safe(upper),normal_stress_yield_ratio=_safe(upper/p.yield_strength_mpa),axial_abs_max_n=_safe(axial),moment_y_abs_max_nm=_safe(my),moment_z_abs_max_nm=_safe(mz))
        applied_force=sum((np.array(v['force_n']) for v in loads),np.zeros(3))
        applied_moment=sum((np.cross(v['application_m'],v['force_n']) for v in loads),np.zeros(3))
        f_error=applied_force+reaction_force;m_error=applied_moment+reaction_moment
        force_scale=max(1.,sum(np.linalg.norm(v['force_n']) for v in loads));moment_scale=max(1.,sum(np.linalg.norm(np.cross(v['application_m'],v['force_n'])) for v in loads))
        error=max(float(np.linalg.norm(f_error)/force_scale),float(np.linalg.norm(m_error)/moment_scale))
        result['equilibrium']={'applied_force_n':applied_force.tolist(),'reaction_force_n':reaction_force.tolist(),'force_residual_n':f_error.tolist(),'applied_moment_nm':applied_moment.tolist(),'reaction_moment_nm':reaction_moment.tolist(),'moment_residual_nm':m_error.tolist(),'relative_error':error,'passed':error<1e-6}
        result['summary']={'node_count':len(nodes),'member_count':len(members),'dof_count':len(nodes)*6,'max_nodal_displacement_mm':max_node*1000,'max_sampled_displacement_mm':max_curve*1000,'max_normal_stress_upper_mpa':max_stress,'max_normal_stress_yield_ratio':max_stress/p.yield_strength_mpa,'steel_volume_m3':sum(m['length_m']*section['area_m2'] for m in members)}
        result['solver']['status']='succeeded' if error<1e-6 else 'equilibrium_failed'
        if error>=1e-6:result['warnings'].append('전체 힘·모멘트 평형 오차 초과 · 결과 사용 전 모델 검토 필요')
        if max_stress>p.yield_strength_mpa:result['warnings'].append('정상응력 상한이 입력 항복강도 초과 · 탄성 해석 범위 및 단면 재검토 필요')
        if max_curve>.0288:result['warnings'].append('변위가 층고의 약 1% 초과 · 소변형 가정과 2차 효과 검토 필요')
        if p.support=='pinned':result['warnings'].append('기초 회전 자유 가정 · 실제 앵커·접합 강성 확인 필요')
    except Exception as exc:
        result['solver'].update(status='failed',error_type=type(exc).__name__)
        result['warnings'].append('선형 프레임 해석 실패 · 구속·부재 강성·불안정 검토 필요')
        result['summary']=None;result['equilibrium']=None
        # Do not present partial member stresses as a completed solve.
        for item in nodes:
            for key in ['displacement_m','rotation_rad','reaction_force_n','reaction_moment_nm']:item.pop(key,None)
        for item in members:
            for key in ['samples','normal_stress_upper_mpa','normal_stress_yield_ratio']:item.pop(key,None)
    result['solver']['elapsed_seconds']=round(time.perf_counter()-started,4)
    return result


@router.post('/fem')
def fem_endpoint(p:FEMInput):
    if not GATE.acquire(blocking=False):raise HTTPException(503,'해석 실행 중 · 잠시 후 재시도',headers={'Retry-After':'3'})
    try:return solve_frame(p)
    finally:GATE.release()


@lru_cache(maxsize=1)
def benchmarks():
    """Execute independent closed-form checks, not stored success labels."""
    s=section_properties(FEMInput());e=s['elastic_modulus_pa'];g=s['shear_modulus_pa'];a=s['area_m2'];iy=s['iy_m4'];iz=s['iz_m4'];j=s['j_m4']
    cases=[]
    def check(name,actual,expected,formula):
        error=abs(actual-expected)/max(abs(expected),1e-15)
        cases.append({'name':name,'computed':float(actual),'analytical':float(expected),'relative_error':float(error),'tolerance':1e-7,'passed':bool(error<1e-7),'formula':formula})
    length=3.;force=1000.;axial=1500.;torque=200.
    m=_model(s);m.add_node('fixed',0,0,0);m.add_node('tip',length,0,0);m.add_member('beam','fixed','tip','steel','RHS');m.def_support('fixed',True,True,True,True,True,True)
    for direction,load in [('FZ',-force),('FX',axial),('MX',torque)]:m.add_node_load('tip',direction,load,case='service')
    m.analyze_linear(log=False,check_stability=True)
    check('cantilever_tip_deflection_m',m.nodes['tip'].DZ[COMBO],-force*length**3/(3*e*iy),'u_z = -P L^3 / (3 E I_y)')
    check('cantilever_axial_extension_m',m.nodes['tip'].DX[COMBO],axial*length/(e*a),'u_x = N L / (E A)')
    check('cantilever_torsional_rotation_rad',m.nodes['tip'].RX[COMBO],torque*length/(g*j),'theta_x = T L / (G J)')
    check('cantilever_vertical_reaction_n',m.nodes['fixed'].RxnFZ[COMBO],force,'R_z = P')
    check('cantilever_fixed_moment_nm',m.nodes['fixed'].RxnMY[COMBO],-force*length,'M_y = -P L')
    # Simply supported distributed load checks fixed-end force and interior
    # deflection recovery, which nodal-only point-load checks do not exercise.
    length=6.;w=2000.;m=_model(s);m.add_node('a',0,0,0);m.add_node('b',length,0,0);m.add_member('beam','a','b','steel','RHS')
    m.def_support('a',True,True,True,True,False,False);m.def_support('b',False,True,True,False,False,False)
    m.add_member_dist_load('beam','FY',-w,-w,case='service');m.analyze_linear(log=False,check_stability=True)
    check('simple_beam_midspan_deflection_m',m.members['beam'].deflection('dy',length/2,COMBO),-5*w*length**4/(384*e*iz),'u_y(L/2) = -5 w L^4 / (384 E I_z)')
    check('simple_beam_support_reaction_n',m.nodes['a'].RxnFY[COMBO],w*length/2,'R_y = w L / 2')
    # Portal closed form retains column axial deformation. The effective beam
    # joint rotational stiffness is condensed from its vertical displacement.
    h=3.;length=6.;force=10000.;m=_model(s)
    for name,pos in [('a',(0,0,0)),('b',(length,0,0)),('c',(0,h,0)),('d',(length,h,0))]:m.add_node(name,*pos)
    for name in ['a','b']:m.def_support(name,True,True,True,True,True,True)
    for name,n1,n2 in [('left','a','c'),('right','b','d'),('beam','c','d')]:m.add_member(name,n1,n2,'steel','RHS')
    for name in ['c','d']:m.add_node_load(name,'FX',force/2,case='service')
    m.analyze_linear(log=False,check_stability=True)
    ei=e*iz;kb=6*ei/length-144*ei**2/length**4/(e*a/h+24*ei/length**3)
    delta=force/(24*ei/h**3-72*ei**2/h**4/(4*ei/h+kb))
    check('rigid_joint_portal_sway_m',m.nodes['c'].DX[COMBO],delta,'Kb=6EI/L-144(EI)^2/L^4/(EA/H+24EI/L^3); delta=P/[24EI/H^3-72(EI)^2/H^4/(4EI/H+Kb)]')
    return {'solver':'PyNiteFEA','version':SOLVER_VERSION,'status':'passed' if all(c['passed'] for c in cases) else 'failed','cases':cases,
            'scope':'선형 프레임 해석·단위·하중 전달의 수학적 검증. 실제 접합·내력 검증과 별개.',
            'source':'Euler-Bernoulli beam equations; symmetric rigid-joint portal stiffness condensation', 'external_api_calls':0}


@router.get('/fem/benchmarks')
def benchmark_endpoint():
    if not GATE.acquire(blocking=False):raise HTTPException(503,'해석 실행 중 · 잠시 후 재시도',headers={'Retry-After':'3'})
    try:return benchmarks()
    finally:GATE.release()
