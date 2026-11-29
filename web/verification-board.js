/** Current results and their next action, without implying engineering approval. */
const items=[
 ['site','필지·배치','경계·이격거리 검토','부지 확인','site',null,'#site-map-host'],
 ['environment','환경 시나리오','입력 계절·습도·환기·강우·적설 검토','환경 조건','site',null,'.environment-inputs'],
 ['energy','기본형 연간 에너지','대전 표준기상년 · 선택 지붕·외피 형식 미반영','계산 보기','review','overview','.performance-panel'],
 ['model','모델·도면','현재 조건의 Blender·GLB·도면','파일 보기','review','overview','.review-delivery'],
 ['render','고화질 렌더','현재 모델·선택 시점·마감의 Cycles 이미지','렌더 보기','design',null,'.render-settings'],
 ['solar','창면 일사','실제 창면·외피 광선 검사 · 직달일사','일사 검토','review','solar','#mesh-solar-workspace'],
 ['fem','구조 해석','주 골조 선형 FEM · 내력 인증 미포함','구조 검토','review','fem','#fem-workspace'],
 ['cfd','유동 해석','2차원 저 Reynolds 수 기준 문제','유동 검토','review','cfd','#cfd-workspace'],
 ['cost','예상 비용','실제 부재 수량·입력 단가 기준','비용 확인','review','overview','#cost-result'],
];

export function verificationRows(state,{fem=null,cfd=null,solar=null,render=null}={}){
 const values={site:state.gisResult,environment:state.environment,energy:state.metrics,model:state.revision||state.spatialPlan,render,solar,fem,cfd,cost:state.cost};
 return items.map(([id,title,detail,action,stage,panel,target])=>{
  const value=values[id];let status='미실행',tone='pending';
  if(value){status=id==='model'?'생성 완료':id==='render'?'렌더 완료':'계산 완료';tone='ready';}
  if(id==='site'&&value){status=value.fits===true?'배치 수용':value.fits===false?'경계 충돌':'결과 확인';tone=value.fits===false?'fail':value.fits===true?'ready':'review';detail=value.source||detail;}
  if(id==='cfd'&&value){status=value.converged===true?'수렴 확인':'미수렴';tone=value.converged===true?'ready':'review';}
  if(id==='render'&&value?.engine==='browser-webgl'){status='기기 이미지';detail='현재 웹 편집 모델의 WebGL PNG · 서버 검증·PDF 연결 제외';}
  if(id==='cost'&&value){
   const partial=value.estimate_scope==='partial'||value.unpriced_items?.length;
   if(value.evaluation?.budget==='exceeded'){status=partial?'예산 초과 · 미산정 항목':'예산 초과';tone='review';}
   else if(partial){status='미산정 항목';tone='review';}
  }
  return{id,title,detail,action,stage,panel,target,status,tone,current:!!value};
 });
}

export function mountVerificationBoard(ctx,readResults){
 const host=document.querySelector('#verification-checks');if(!host)return null;
 const nodes=new Map(),seen=new Set();
 for(const item of verificationRows(ctx.state)){
  const row=document.createElement('div');row.className='verification-row';
  const description=document.createElement('div');description.className='verification-description';
  const title=document.createElement('strong');title.textContent=item.title;
  description.append(title);
  const state=document.createElement('span');state.className='verification-state';state.id='verification-state-'+item.id;
  const action=document.createElement('button');action.type='button';action.className='verification-action';action.textContent=item.action+' ↗';action.setAttribute('aria-describedby',state.id);
  action.addEventListener('click',()=>{
   if(document.body.dataset?.stage!==item.stage)ctx.stage(item.stage);
   if(item.panel)window.dispatchEvent(new CustomEvent('review-open',{detail:item.panel}));
   const target=document.querySelector(item.target);
   if(target){
    const disclosure=target.tagName==='DETAILS'?target:item.id==='environment'?target.querySelector('details'):null;
    if(disclosure)disclosure.open=true;
    const focusTarget=disclosure?.querySelector('summary')||target;
    if(focusTarget===target)target.setAttribute('tabindex','-1');focusTarget.focus({preventScroll:true});
    target.scrollIntoView?.({block:'start',behavior:window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});
   }
  });
  row.append(description,state,action);host.append(row);nodes.set(item.id,{row,state});
 }
 function refresh(){
  for(const item of verificationRows(ctx.state,readResults())){
   const node=nodes.get(item.id);if(item.current)seen.add(item.id);
   node.state.textContent=!item.current&&seen.has(item.id)?'재검토 필요':item.status;
   node.state.className='verification-state '+item.tone;
  }
 }
 const stage=e=>{if(e.detail==='review')refresh();},selected=e=>{if(e.detail==='overview')refresh();};
 window.addEventListener('workspace-stage',stage);window.addEventListener('review-selected',selected);
 for(const name of ['parcel-result','design-evaluated','design-invalidated','environment-analysed','render-completed'])window.addEventListener(name,refresh);
 refresh();return{refresh};
}
