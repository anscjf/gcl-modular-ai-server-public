"""Canonical SpatialPlan core frame, never substituted with two/eight templates."""
from datetime import datetime,timezone
import hashlib,math,time
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,HTTPException
from pydantic import Field,model_validator
from .schemas import StrictModel
from .spatial_design import SpatialPlan,bounds,same_footprint,fingerprint
from .analysis_resource import FEM_GATE as GATE

router=APIRouter(prefix='/api/spatial',tags=['Spatial core frame'])
VERSION='spatial-canonical-core-frame-v1'
ROOT=Path(__file__).resolve().parents[1]
XS=(-6.,-2.,2.,6.);YS=(-1.5,1.5)


class FrameLoads(StrictModel):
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
    floor_dead_kpa:float=Field(default=1.5,ge=0,le=20)
    floor_live_kpa:float=Field(default=3,ge=0,le=20)
    lateral_pressure_kpa:float=Field(default=.5,ge=0,le=10)
    lateral_direction_deg:float=Field(default=0,ge=0,lt=360)
    include_self_weight:bool=True
    support:Literal['fixed','pinned']='fixed'

    @model_validator(mode='after')
    def valid_section(self):
        if self.thickness_mm/min(self.section_width_mm,self.section_depth_mm)>.15:
            raise ValueError('박벽 강관 근사 범위: 두께/짧은 변 0.15 이하 필요')
        return self


class SpatialFEMInput(StrictModel):
    plan:SpatialPlan
    azimuth_deg:float=Field(default=180,ge=0,lt=360,strict=True)
    east_m:float=Field(default=0,ge=-500,le=500,strict=True)
    north_m:float=Field(default=0,ge=-500,le=500,strict=True)
    loads:FrameLoads=Field(default_factory=FrameLoads)
    # The canonical roof/facade graph has no arbitrary transformed mesh loads.
    direct_edits:list[dict]|None=Field(default=None,max_length=0)


def exterior_segments(plan):
    """Subtract same-floor shared intervals, including partial and rotated joins."""
    for m in plan.modules:
        x0,y0,x1,y1=bounds(m)
        for side,line,interval,normal in [('south',y0,(x0,x1),(0,-1)),('north',y1,(x0,x1),(0,1)),('west',x0,(y0,y1),(-1,0)),('east',x1,(y0,y1),(1,0))]:
            horizontal=side in ('south','north');segments=[interval]
            for other in plan.modules:
                if other.id==m.id or other.floor!=m.floor:continue
                a,b,c,d=bounds(other);edge={'south':d,'north':b,'west':c,'east':a}[side]
                if abs(edge-line)>1e-7:continue
                lo,hi=(a,c) if horizontal else (b,d)
                segments=[part for left,right in segments for part in ([(left,right)] if hi<=left+1e-7 or lo>=right-1e-7 else [(left,min(right,lo)),(max(left,hi),right)]) if part[1]-part[0]>1e-7]
            for left,right in segments:
                yield m,side,right-left,(((left+right)/2,line) if horizontal else (line,(left+right)/2)),normal


def generate_spatial_frame(req):
    # Import the heavy solver only for an actual submitted analysis.
    from . import fem
    p=req.loads;section=fem.section_properties(p);model=fem._model(section,p.density_kg_m3)
    nodes=[];members=[];loads=[];by_position={};mapping={};positions={}
    angle=math.radians(180-req.azimuth_deg);ca,sa=math.cos(angle),math.sin(angle)
    def global_xy(x,y):return x*ca-y*sa+req.east_m,x*sa+y*ca+req.north_m
    def position(module,x,y,z):
        r=math.radians(module.rotation_deg);cr,sr=math.cos(r),math.sin(r)
        # THREE module rotation about +Y then its root -Z reflection.
        gx,gy=global_xy(module.x_m+x*cr+y*sr,module.z_m-x*sr+y*cr)
        return [gx,gy,z]
    for m in sorted(req.plan.modules,key=lambda x:x.id):
        for level,height in enumerate((.51+m.floor*3.2,3.43+m.floor*3.2)):
            for j,y in enumerate(YS):
                for i,x in enumerate(XS):
                    pos=position(m,x,y,height);key=tuple(round(v,7) for v in pos)
                    ident=by_position.get(key)
                    if ident is None:
                        ident=f'N{len(nodes)+1}';by_position[key]=ident;positions[ident]=pos
                        fixed=[True,True,True,p.support=='fixed',p.support=='fixed',p.support=='fixed'] if m.floor==0 and level==0 else [False]*6
                        model.add_node(ident,*pos);model.def_support(ident,*fixed)
                        nodes.append({'id':ident,'position_m':pos,'support_dofs':fixed,'module_ids':[]})
                    nodes[int(ident[1:])-1]['module_ids'].append(m.id)
                    mapping[m.id,i,j,level]=ident
    def add(start,end,kind,module,level,source):
        ident=f'M{len(members)+1}';model.add_member(ident,start,end,'steel','RHS')
        members.append({'id':ident,'i':start,'j':end,'kind':kind,'module_id':module,'level':level,'source_component':source})
        return ident
    def distributed(ident,direction,w,source):
        model.add_member_dist_load(ident,direction,w,w,case=fem.COMBO)
        mem=model.members[ident];a=positions[mem.i_node.name];b=positions[mem.j_node.name];force=[0.,0.,0.];force[['FX','FY','FZ'].index(direction)]=w*mem.L()
        loads.append({'kind':'member_uniform','member_id':ident,'direction':direction,'intensity_n_m':w,'force_n':force,'application_m':[(a[i]+b[i])/2 for i in range(3)],'source':source})
    roof_count=0
    for m in sorted(req.plan.modules,key=lambda x:x.id):
        exposed=not any(n.floor==m.floor+1 and same_footprint(m,n) for n in req.plan.modules)
        roof_count+=exposed
        for level in (0,1):
            for j,y in enumerate(YS):
                for i in range(3):
                    ident=add(mapping[m.id,i,j,level],mapping[m.id,i+1,j,level],'beam_x',m.id,m.floor,f'{m.id}/edge/{.16 if level==0 else 3.08}/{y:g}')
                    q=p.floor_dead_kpa+p.floor_live_kpa if level==0 else p.roof_dead_kpa+p.roof_live_kpa+p.roof_snow_kpa if exposed else 0
                    if q:distributed(ident,'FZ',-q*1000*1.5,'floor_area_load' if level==0 else 'roof_area_load')
            for i,x in enumerate(XS):add(mapping[m.id,i,0,level],mapping[m.id,i,1,level],'beam_y',m.id,m.floor,f'{m.id}/cross/{x:g}/{.16 if level==0 else 3.08}')
        for i,x in enumerate(XS):
            for j,y in enumerate(YS):add(mapping[m.id,i,j,0],mapping[m.id,i,j,1],'column',m.id,m.floor,f'{m.id}/post/{x:g}/{y:g}')
        if m.floor==1:
            lower=next(n for n in req.plan.modules if n.floor==0 and same_footprint(m,n))
            for i in range(4):
                for j in range(2):add(mapping[lower.id,i,j,1],mapping[m.id,i,j,0],'stack_link',m.id,1,f'{lower.id}→{m.id}/assumed_stack_link/{i}/{j}')
    if p.include_self_weight:
        for member in members:distributed(member['id'],'FZ',-section['area_m2']*p.density_kg_m3*fem.GRAVITY,'member_self_weight')
    direction=(math.cos(math.radians(p.lateral_direction_deg)),math.sin(math.radians(p.lateral_direction_deg)))
    projected_length=0.
    for m,side,length,center,normal in exterior_segments(req.plan):
        global_normal=(normal[0]*ca-normal[1]*sa,normal[0]*sa+normal[1]*ca)
        incidence=max(0.,-sum(a*b for a,b in zip(global_normal,direction)))
        total=p.lateral_pressure_kpa*1000*length*3.2*incidence;projected_length+=length*incidence
        if not total:continue
        # Interpolate to the two real beam joints on this module edge. This
        # preserves force and plan eccentricity rather than loading its centre.
        r=math.radians(m.rotation_deg);dx=center[0]-m.x_m;dy=center[1]-m.z_m
        x=dx*math.cos(r)-dy*math.sin(r);y=dx*math.sin(r)+dy*math.cos(r)
        if abs(abs(y)-1.5)<1e-6:
            j=0 if y<0 else 1;i=min(2,max(0,int((x+6)/4)));t=max(0.,min(1.,(x-XS[i])/4));targets=[(mapping[m.id,i,j,1],1-t),(mapping[m.id,i+1,j,1],t)]
        else:
            i=0 if x<0 else 3;t=max(0.,min(1.,(y+1.5)/3));targets=[(mapping[m.id,i,0,1],1-t),(mapping[m.id,i,1,1],t)]
        for ident,weight in targets:
            if not weight:continue
            force=[total*weight*direction[0],total*weight*direction[1],0.]
            for axis,value in zip(('FX','FY','FZ'),force):
                if value:model.add_node_load(ident,axis,value,case=fem.COMBO)
            loads.append({'kind':'node','node_id':ident,'force_n':force,'application_m':positions[ident],'source':'equivalent_exterior_pressure','module_id':m.id,'side':side})
    return model,section,nodes,members,loads,{'roof_horizontal_area_m2':roof_count*36.,'loaded_floor_area_m2':len(req.plan.modules)*36.,'wind_projected_exterior_length_m':projected_length,'wind_tributary_height_m':3.2}


def solve_spatial_frame(req):
    from . import fem
    started=time.perf_counter();model,section,nodes,members,loads,areas=generate_spatial_frame(req)
    source_sha=hashlib.sha256((ROOT/'web/spatial-geometry.js').read_bytes()).hexdigest()
    payload=req.model_dump(mode='json')
    result={'input':payload,'input_fingerprint':fingerprint({'input':payload,'source_sha256':source_sha,'model_version':VERSION}),'plan_fingerprint':fingerprint(req.plan.model_dump(mode='json')),'model_version':VERSION,
        'solver':{'name':'PyNiteFEA','version':fem.SOLVER_VERSION,'analysis':'linear_elastic_3d_frame','status':'running'},
        'units':{'position':'m','displacement':'m','rotation':'rad','stress':'MPa','force':'N','moment':'N m'},'nodes':nodes,'members':members,'loads':loads,'section':section,
        'geometry':{'mode':'spatial','axis':'X east / Y north; Z up','source':'web/spatial-geometry.js canonical fixed core beam centre-lines','source_sha256':source_sha,'module_count':len(req.plan.modules),'floors':max(m.floor for m in req.plan.modules)+1,'azimuth_deg':req.azimuth_deg,'east_m':req.east_m,'north_m':req.north_m,**areas},
        'assumptions':[
            '현재 SpatialPlan의 모듈 위치·회전·층별 실제 고정 주골조 중심선 사용. 기존 2동·8동 템플릿 대입 없음.',
            '길이12m·폭3m 모듈의 4m 보 구간·양측8기둥. 하부보 높이0.51m, 상부보3.43m, 층간3.2m.',
            '완전히 일치하는 절점 강접 통합, 중복 보·기둥은 별도 부재로 보존. 맞닿아도 절점이 다른 위치의 추가 접합은 생성하지 않음.',
            '상하 모듈의0.28m 연결 간격은 동일 각형강관 강접 부재 가정. 볼트·용접·기초 접합강성 검증 제외.',
            '모든 부재에 사용자 지정 단일RHS 가정. 화면의 사각 솔리드 외곽치수에서 강관 두께나 실제 제작단면을 추정하지 않음.',
            '모듈당 바닥36m², 위에 모듈이 없는 지붕36m²의 수평투영 면하중을 양측 장변보로 전달. 지붕 형식·경사로 추가중량 자동산정 없음.',
            '지붕·외피·설비·태양광 중량은 입력 등가면하중에 포함 필요. 비정형 부재 직접 편집은 해석 거절.',
            '노출 외곽의 바람을 받는 면에 입력 등가면압 적용, 층별 상부보 절점에 전달. 부분접합·회전 반영, 내부 공유면 제외. 차폐·CFD·법정풍하중 산정 아님.',
            '소변형 선형탄성3D프레임·강접·하중계수1.0. 좌굴·P-Delta·소성·전단변형·진동·접합내력·법규 검토 제외.',
            '결과는 입력 시나리오의 변위·정상응력·평형 검토. 구조 안전 인증이나 시공 승인 아님.'
        ],'warnings':[],'sources':[{'title':'PyNite FEModel3D official API','url':'https://pynite.readthedocs.io/en/latest/FEModel3D.html'}],
        'summary':None,'equilibrium':None,'structural_approval':False,'external_api_calls':0,'created_at':datetime.now(timezone.utc).isoformat()}
    return fem.solve_assembly(req.loads,model,section,nodes,members,loads,result,started)


@router.post('/fem')
def spatial_fem_endpoint(req:SpatialFEMInput):
    if not GATE.acquire(blocking=False):raise HTTPException(503,'공간 골조 해석 실행 중 · 잠시 후 재시도',headers={'Retry-After':'3'})
    try:return solve_spatial_frame(req)
    finally:GATE.release()
