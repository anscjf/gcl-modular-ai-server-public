"""Transparent editable budget, not a supplier quotation."""
import json,math,csv,uuid
from collections import defaultdict
from fastapi import HTTPException
from pydantic import Field
from .schemas import StrictModel
from .design_ai import DesignInput,ROOT,fit,hourly,vector

class UnitRates(StrictModel):
    module_m2:float=Field(default=1250000,ge=0,le=10000000)
    exterior_frame_piece:float=Field(default=140000,ge=0,le=10000000)
    shade_m2:float=Field(default=240000,ge=0,le=10000000)
    roof_m2:float=Field(default=160000,ge=0,le=10000000)
    erv_set:float=Field(default=3200000,ge=0,le=100000000)
    design_pct:float=Field(default=5,ge=0,le=30)
    contingency_pct:float=Field(default=10,ge=0,le=50)

    roof_panel_m2:float|None=Field(default=None,ge=0,le=10000000)
    roof_rim_m:float|None=Field(default=None,ge=0,le=10000000)
    roof_purlin_m:float|None=Field(default=None,ge=0,le=10000000)
    roof_support_m:float|None=Field(default=None,ge=0,le=10000000)
    vertical_fin_m2:float|None=Field(default=None,ge=0,le=10000000)
    fin_rail_m:float|None=Field(default=None,ge=0,le=10000000)
    gutter_m:float|None=Field(default=None,ge=0,le=10000000)
    clerestory_m2:float|None=Field(default=None,ge=0,le=10000000)
    clerestory_frame_m:float|None=Field(default=None,ge=0,le=10000000)
    pv_panel_m2:float|None=Field(default=None,ge=0,le=10000000)
    perforated_screen_m2:float|None=Field(default=None,ge=0,le=10000000)
    screen_trim_piece:float|None=Field(default=None,ge=0,le=10000000)

class CostInput(StrictModel):
    parameters:DesignInput
    rates:UnitRates=Field(default_factory=UnitRates)
    revision_id:str|None=None

MODEL_RATES={
 'roof_panel':('상부 지붕 판재','roof_panel_m2','m²'),
 'roof_rim':('지붕 테두리 보','roof_rim_m','m'),
 'roof_purlin':('지붕 중도리','roof_purlin_m','m'),
 'roof_support':('지붕 지지 기둥','roof_support_m','m'),
 'vertical_fin':('수직핀 판재','vertical_fin_m2','m²'),
 'fin_rail':('수직핀 고정 레일','fin_rail_m','m'),
 'gutter':('홈통 조립체','gutter_m','m'),
 'clerestory':('상부 채광 스크린','clerestory_m2','m²'),
 'clerestory_frame':('채광 스크린 지지부','clerestory_frame_m','m'),
 'pv_panel':('태양광 패널','pv_panel_m2','m²'),
 'perforated_screen':('다공성 외피 순면적','perforated_screen_m2','m²'),
 'screen_trim':('외피 테두리 부재','screen_trim_piece','개'),
 'curved_shade':('곡면 차양','shade_m2','m²'),
}

def model_quantities(req,artifact_root=None):
    """Read explicit recipes, never infer procurement area from a mesh envelope."""
    if not req.revision_id:return [],'missing_revision',[]
    try:ident=str(uuid.UUID(req.revision_id))
    except (ValueError,TypeError,AttributeError):raise HTTPException(422,'잘못된 모델 ID')
    base=((artifact_root or ROOT)/'data/revisions').resolve();folder=base/ident
    if folder.resolve().parent!=base:raise HTTPException(404,'모델 경로 없음')
    manifest=folder/'result.json';path=folder/'components.csv'
    if not manifest.is_file():raise HTTPException(404,'모델 기록 없음')
    revision=json.loads(manifest.read_text(encoding='utf8'))
    if revision.get('status')!='succeeded':raise HTTPException(409,'완료된 모델의 수량 필요')
    if DesignInput.model_validate(revision['parameters']).model_dump()!=req.parameters.model_dump():raise HTTPException(409,'수량 모델과 현재 조건 불일치')
    if not path.is_file():return [],'legacy_revision',[]
    if path.resolve().parent!=folder.resolve():raise HTTPException(404,'수량 경로 없음')
    with path.open(encoding='utf-8-sig',newline='') as stream:components=list(csv.DictReader(stream))
    if not components or 'pricing_quantity' not in components[0]:return [],'legacy_revision',components
    grouped={}
    for c in components:
        if c.get('quantity_included_in'):continue
        family=c.get('pricing_family')
        if not family:
            if c.get('layer') not in ('roof','skin'):continue
            # Weather covers are covered by the base module allowance; all other
            # unmeasured exterior objects stay visible as pending quantities.
            if c['name'].startswith('Weather_cover_over_continuous_insulation'):continue
            family='unmeasured_'+c.get('class','exterior')
        known=family in MODEL_RATES
        key=(family,c.get('pricing_unit') or '개')
        if key not in grouped:grouped[key]={'family':family,'name':MODEL_RATES[family][0] if known else '계측 미정 외피·상부 부재','rate_key':MODEL_RATES[family][1] if known else None,'unit':key[1],'quantity':0.,'count':0,'mesh_area_m2':0.,'component_ids':[],'measurement_status':'measured' if known else 'unmeasured','basis':'원본 중간면 면적 / 지정 단부 중심선 길이 / 개수. 절단 손실·가공 여유 별도.'}
        row=grouped[key];row['count']+=1;row['component_ids'].append(c['component_id']);row['mesh_area_m2']+=float(c.get('mesh_area_m2') or 0)
        if known:
            try:value=float(c['pricing_quantity'])
            except (ValueError,TypeError,KeyError):raise HTTPException(409,'모델 계측 수량 누락 · 재생성 필요')
            if not math.isfinite(value) or value<=0 or c['pricing_unit']!=MODEL_RATES[family][2]:raise HTTPException(409,'모델 계측 수량 또는 단위 오류')
            row['quantity']+=value
        else:row['quantity']+=1
    rows=list(grouped.values())
    for row in rows:
        row['quantity']=round(row['quantity'],8);row['mesh_area_m2']=round(row['mesh_area_m2'],5)
        if row['family']=='perforated_screen':row['basis']='천공을 제외한 모델 판면 순면적. 원장 발주 면적·절단 손실과 구분하며 이 순면적 기준 단가 필요.'
        elif row['family']=='gutter':row['basis']='홈통 조립체 중심선 길이. 바닥·양측판 포함 단가 기준, 양측판 중복 산정 제외. 배수관 별도.'
        elif row['family']=='screen_trim':row['basis']='기존 외피 테두리 형상 객체 개수. 부재별 길이·가공 차이 미반영으로 개당 가정 단가 적용.'
    return rows,'measured_revision',components

def estimate(req,artifact_root=None):
    p=req.parameters;r=req.rates;cat=json.loads((ROOT/'web/models/catalog.json').read_text(encoding='utf8'))['layouts'][p.layout]
    quantities,measurement,components=model_quantities(req,artifact_root)
    frame=sum(1 for part in components if part.get('layer')=='frame') if components else sum(1 for part in cat['parts'] if part['layer']=='frame')
    sets=1 if p.layout=='two' else 4;rows=[];unpriced=[]
    def priced(name,quantity,unit,rate,basis,**extra):
        rows.append({'name':name,'quantity':round(quantity,8),'unit':unit,'rate_krw':rate,'amount_krw':round(quantity*rate),'basis':basis,**extra})
    priced('모듈 본체',cat['area_m2'],'m²',r.module_m2,'계획 연면적. 본체 골조·외벽·창호·기본 마감 포함 가정')
    priced('외곽 경사 골조',frame,'개',r.exterior_frame_piece,'frame 레이어 객체 수. 접합·조립 부속 포함 가정')
    priced('전열교환 설비',sets,'식',r.erv_set*(1+max(0,p.erv_efficiency-.7)*2),'교실당 1식. 효율 70% 초과분 단가 보정은 가정')
    if measurement=='measured_revision':
        for item in quantities:
            rate=getattr(r,item['rate_key']) if item['rate_key'] else None
            item['rate_krw']=rate;item['pricing_status']='unpriced' if rate is None else 'priced';item['amount_krw']=None if rate is None else round(item['quantity']*rate)
            if rate is None:unpriced.append({**item,'reason':'단가 미입력' if item['rate_key'] else '계측 기준·단가 미정'})
            else:priced(item['name'],item['quantity'],item['unit'],rate,item['basis'],family=item['family'],rate_key=item['rate_key'],component_ids=item['component_ids'])
    else:
        # Keep the previous planning allowance explicitly separate from measured
        # components. It cannot prove that a new roof/skin fits the budget.
        shade=hourly(vector(p),True)['shade_area_proxy_m2']
        priced('곡면 차양 참고액',shade,'m²',r.shade_m2,'돌출·낙차 기반 환산 면적. 실제 외피 수량 미반영')
        priced('상부 차양 참고액',12*(6 if p.layout=='two' else 12),'m²',r.roof_m2,'본체 수평 투영면적 기준 가정. 실제 지붕 형식·경사·지지부 미반영')
        unpriced.append({'family':'model_quantities_pending','name':'형상별 판재·지지부·외피·홈통','quantity':None,'unit':None,'rate_key':None,'rate_krw':None,'amount_krw':None,'pricing_status':'unpriced','reason':'현재 조건으로 모델 생성 필요' if measurement=='missing_revision' else '계측 정보가 없는 이전 모델 · 재생성 필요','component_ids':[]})
    subtotal=sum(x['amount_krw'] for x in rows);design=round(subtotal*r.design_pct/100);contingency=round((subtotal+design)*r.contingency_pct/100);pre=subtotal+design+contingency;vat=round(pre*.1);partial=bool(unpriced)
    return {'parameters':p.model_dump(),'rates':r.model_dump(),'items':rows,'subtotal_krw':subtotal,'design_krw':design,'contingency_krw':contingency,'vat_krw':vat,'total_krw':pre+vat,'priced_total_krw':pre+vat,'revision_id':req.revision_id,'model_quantity_items':quantities,'unpriced_items':unpriced,'measurement_status':measurement,'estimate_scope':'partial' if partial else 'priced_model_scope','source':'사용자 입력 또는 시연용 가정 단가 / 제조사 견적 미수신','exclusions':['토목·지반·기초 보강','운송·크레인·현장 설치 조건','전력 인입·급배수','냉난방기','인허가·검사·특수 방화 보강','절단 손실·가공 여유·포장·하자보수'],'evaluation':{'site_clearance':'screened' if fit(p,p.azimuth_deg,p.projection_m)<=0 else 'fail','structural_capacity':'not_verified','hygrothermal':'not_verified','procurement':'partial_budget' if partial else 'budget_only','budget':'exceeded' if p.budget_krw is not None and pre+vat>p.budget_krw else 'incomplete' if partial else 'not_set' if p.budget_krw is None else 'within'},'method':'일치 모델의 명시 계측 수량 × 입력 단가. 미산정 품목은 합계에서 제외하며 0원으로 간주하지 않음. 모델 수량 없을 때 기존 환산 참고액 별도 표시. 조달 견적·확정 공사비 아님.'}
