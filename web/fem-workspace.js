import {mountEnvironmentLoads,scenarioProvenanceMatches} from './environment-loads.js';
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=(v,d=2)=>Number.isFinite(v)?v.toLocaleString('ko-KR',{maximumFractionDigits:d}):'—';
const inputs=[
 ['section_width_mm','강관 폭','mm',150,50,500,1],['section_depth_mm','강관 높이','mm',150,50,500,1],['thickness_mm','두께','mm',6,2,30,.5],
 ['roof_dead_kpa','지붕 고정하중','kPa',.75,0,20,.05],['roof_live_kpa','지붕 변동하중','kPa',.5,0,20,.05],['roof_snow_kpa','지붕 적설하중','kPa',0,0,20,.0001],['floor_live_kpa','바닥 활하중','kPa',3,0,20,.1],
 ['lateral_pressure_kpa','등가 횡압','kPa',.5,0,10,.05],['lateral_direction_deg','횡압 방향','°',0,0,359.999999999,1]
];
let result=null,requestKey=null,context=null,workspace=null,generation=0,busy=false,extraInput={};
const stable=v=>JSON.stringify(v,(_,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x);
const spatialLoadDefaults={elastic_modulus_gpa:200,poisson_ratio:.3,section_width_mm:150,section_depth_mm:150,thickness_mm:6,yield_strength_mpa:235,density_kg_m3:7850,roof_dead_kpa:.75,roof_live_kpa:.5,roof_snow_kpa:0,floor_dead_kpa:1.5,floor_live_kpa:3,lateral_pressure_kpa:.5,lateral_direction_deg:0,include_self_weight:true,support:'fixed'};
export async function restoreFEM(input,{isCurrent=()=>true}={}){if(!workspace||!isCurrent())return false;return workspace.restore(input,isCurrent);}

export function femSnapshot(){if(result?.solver.status!=='succeeded'||requestKey!==currentKey())return null;if(extraInput.scenario_provenance&&!scenarioProvenanceMatches(extraInput.scenario_provenance,loadInput(),context.getEnvironment()))return null;return{input:result.input,input_fingerprint:result.input_fingerprint,...(result.geometry?.mode==='spatial'?{plan_fingerprint:result.plan_fingerprint,geometry_mode:'spatial',pdf_supported:true}:{})};}
function loadInput(){const p={...extraInput,parameters:context.params(),support:$('#fem-support').value};for(const [key]of inputs){const el=$('#fem-'+key);if(!el.checkValidity()||el.value==='')throw Error('구조 해석 입력 범위 확인 필요');p[key]=+el.value;}return p;}
function payload(){
 if(context.state.directEdits?.length)throw Error('부재 변형 해석 미지원 · 편집 초기화 후 실행 가능');
 const input=loadInput(),plan=context.state.spatialPlan;if(!plan)return input;
 const parcel=context.getParcel?.()||{};
 return{plan:JSON.parse(JSON.stringify(plan)),azimuth_deg:context.params().azimuth_deg,east_m:parcel.east_m??0,north_m:parcel.north_m??0,loads:Object.fromEntries(Object.entries(spatialLoadDefaults).map(([key,value])=>[key,input[key]??value])),direct_edits:[]};
}
function currentKey(){try{const input=payload();return stable(input.plan?{input,latitude:context.params().latitude,longitude:context.params().longitude}:input)}catch{return null}}
export function projectedPoint(point,azimuth=38,elevation=25){const a=azimuth*Math.PI/180,e=elevation*Math.PI/180;const x=point[0]*Math.cos(a)-point[1]*Math.sin(a),y=point[0]*Math.sin(a)+point[1]*Math.cos(a);return[x,y*Math.sin(e)-point[2]*Math.cos(e)];}
export function stressColor(ratio){const t=Math.max(0,Math.min(1,ratio));return `rgb(${Math.round(49+181*t)},${Math.round(94-31*t)},${Math.round(232-173*t)})`;}
export function frameSvg(data,{azimuth=38,elevation=25,scale=1,stress=true}={}){
 const all=data.nodes.map(n=>projectedPoint(n.position_m,azimuth,elevation));
 for(const m of data.members)for(const s of m.samples||[])all.push(projectedPoint(s.position_m.map((v,i)=>v+scale*s.displacement_m[i]),azimuth,elevation));
 const xs=all.map(p=>p[0]),ys=all.map(p=>p[1]),x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys),zoom=Math.min(660/Math.max(x1-x0,1),345/Math.max(y1-y0,1));
 const xy=p=>{const [x,y]=projectedPoint(p,azimuth,elevation);return [380+(x-(x0+x1)/2)*zoom,218+(y-(y0+y1)/2)*zoom]};
 const points=ps=>ps.map(p=>xy(p).map(v=>v.toFixed(2)).join(',')).join(' '),nodes=Object.fromEntries(data.nodes.map(n=>[n.id,n]));
 let drawing='';
 for(const m of data.members){drawing+=`<polyline points="${points([nodes[m.i].position_m,nodes[m.j].position_m])}" stroke="#c6cfd9" stroke-width="1" fill="none"/>`;}
 const peak=Math.max(.000001,data.summary?.max_normal_stress_upper_mpa||0);
 for(const m of data.members){const ps=(m.samples||[]).map(s=>s.position_m.map((v,i)=>v+scale*s.displacement_m[i]));if(!ps.length)continue;drawing+=`<polyline tabindex="0" class="fem-member" data-member="${esc(m.id)}" points="${points(ps)}" stroke="${stress?stressColor(m.normal_stress_upper_mpa/peak):'#315ee8'}" stroke-width="3" fill="none"><title>${esc(m.id)} · ${number(m.normal_stress_upper_mpa)} MPa · ${number(m.length_m)} m</title></polyline>`;}
 for(const node of data.nodes.filter(n=>n.support_dofs.some(Boolean))){const [x,y]=xy(node.position_m);drawing+=`<path d="M${x-4} ${y+7}L${x} ${y}L${x+4} ${y+7}Z" fill="#75818e"/>`;}
 return `<svg viewBox="0 0 760 450" role="img" aria-label="3차원 골조 해석 결과. 변형 배율 ${scale}배. 회색 선은 원형, 색상 선은 변형 형상.">${drawing}<text x="24" y="426" fill="#637181" font-size="12">변형 ${number(scale,0)}배 · 회색: 원형 · Z축 상향</text></svg>`;
}
export function mountFEMWorkspace(ctx){
 context=ctx;generation++;busy=false;result=null;requestKey=null;extraInput={};const section=document.createElement('section');section.className='simulation-workspace';section.id='fem-workspace';
 section.innerHTML=`<div class="panel-heading"><h2>구조 해석 <span class="method-tag">FEM</span></h2><span>3차원 선형탄성 골조</span><span id="fem-state" role="status">계산 전</span></div><div class="simulation-layout"><form id="fem-form" class="simulation-inputs"><h3>단면·하중</h3><div class="simulation-fields">${inputs.map(([key,title,unit,value,min,max,step])=>`<label>${title}<span>${unit}</span><input id="fem-${key}" type="number" value="${value}" min="${min}" max="${max}" step="${step}" required></label>`).join('')}</div><label>기초 지점<select id="fem-support"><option value="fixed">고정</option><option value="pinned">힌지</option></select></label><button type="button" class="primary" id="fem-run">구조 해석 실행 <span>→</span></button><details><summary>해석 범위</summary><p>외피·외곽 리브·접합부의 상세 내력, 좌굴, 비선형 거동은 미포함. 입력 하중에 따른 골조 변형과 응력의 예비 검토.</p><p>지붕·설비 등 추가 중량은 고정하중에 포함 필요.</p></details></form><div class="simulation-results"><div id="fem-metrics" class="simulation-metrics"></div><div class="simulation-view" id="fem-view"><div class="simulation-empty">골조 해석 결과<div>단면·하중 설정 후 변형·응력 분포 표시</div></div></div><div class="simulation-view-controls"><label>시점<input id="fem-angle" type="range" min="0" max="360" value="38"></label><label>높이<input id="fem-elevation" type="range" min="5" max="85" value="25"></label><label>변형 배율<output id="fem-scale-value">100배</output><input id="fem-scale" type="range" min="0" max="500" step="1" value="100"></label><label class="simulation-checkbox"><input id="fem-stress" type="checkbox" checked>응력 색상</label></div><div id="fem-legend" class="simulation-legend hidden"><span>0 MPa</span><i></i><span id="fem-peak"></span></div><div id="fem-selected" class="simulation-selection" aria-live="polite">부재 선택 시 상세 결과 표시</div><div class="simulation-file-actions"><button id="fem-json" class="secondary" disabled>해석 데이터 ↓</button><button id="fem-svg" class="secondary" disabled>결과 도면 ↓</button></div><div id="fem-diagnostics"></div></div></div>`;
 $('.review-layout').insertAdjacentElement('beforebegin',section);
 function draw(){if(!result?.summary)return;const scale=+$('#fem-scale').value;$('#fem-scale-value').textContent=scale+'배';$('#fem-view').innerHTML=frameSvg(result,{azimuth:+$('#fem-angle').value,elevation:+$('#fem-elevation').value,scale,stress:$('#fem-stress').checked});$('#fem-view').querySelectorAll('[data-member]').forEach(el=>{const select=()=>{const m=result.members.find(m=>m.id===el.dataset.member);$('#fem-selected').textContent=`${m.id} · 길이 ${number(m.length_m)} m · 정상응력 상한 ${number(m.normal_stress_upper_mpa)} MPa · 축력 최대 ${number(m.axial_abs_max_n/1000)} kN`;};el.addEventListener('click',select);el.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select();}});});}
 function invalidate(){
  if(extraInput.scenario_provenance){try{if(!scenarioProvenanceMatches(extraInput.scenario_provenance,loadInput(),ctx.getEnvironment()))delete extraInput.scenario_provenance;}catch{delete extraInput.scenario_provenance;}}
  if(busy){generation++;busy=false;$('#fem-state').textContent='조건 변경 · 이전 요청 결과 제외';}
  if(result&&requestKey!==currentKey()){ctx.state.fem=null;$('#fem-state').textContent='조건 변경 · 재해석 필요';section.classList.add('simulation-stale');$('#fem-json').disabled=true;$('#fem-svg').disabled=true;}
  window.dispatchEvent(new Event('fem-input-changed'));
 }
 section.querySelectorAll('.simulation-inputs input,.simulation-inputs select').forEach(el=>el.addEventListener('input',invalidate));for(const name of ['design-invalidated','design-values','spatial-plan-changed','spatial-reset','model-direct-edit','parcel-result'])window.addEventListener(name,invalidate);
 mountEnvironmentLoads(ctx,{host:section,getInput:loadInput,apply:(patch,provenance)=>{
  for(const [name,value]of Object.entries(patch)){const el=$('#fem-'+name);el.value=String(value);el.step='any';}
  extraInput.scenario_provenance=provenance;invalidate();
  $('#fem-form').dispatchEvent(new Event('change',{bubbles:true}));
 }});
 for(const id of ['angle','elevation','scale','stress'])$('#fem-'+id).addEventListener('input',draw);
 function reset(message='계산 전',defaults=false){
  generation++;busy=false;result=null;requestKey=null;ctx.state.fem=null;
  if(defaults){extraInput={};for(const [name,,,value,,,step]of inputs){$('#fem-'+name).value=String(value);$('#fem-'+name).step=String(step);}$('#fem-support').value='fixed';}
  section.classList.remove('simulation-stale');$('#fem-state').textContent=message;$('#fem-metrics').innerHTML='';$('#fem-diagnostics').innerHTML='';$('#fem-legend').classList.add('hidden');$('#fem-selected').textContent='부재 선택 시 상세 결과 표시';$('#fem-view').innerHTML='<div class="simulation-empty">골조 해석 결과 없음</div>';$('#fem-json').disabled=true;$('#fem-svg').disabled=true;
  window.dispatchEvent(new Event('design-evaluated'));
 }
 function present(response,captured){
  if(response?.solver?.status!=='succeeded'){$('#fem-state').textContent='해석 실패 · 조건 확인 필요';$('#fem-selected').textContent='해석 실패 · 부재 결과 없음';$('#fem-view').innerHTML='<div class="simulation-empty">해석 실패</div>';return false;}
  result=response;requestKey=captured;ctx.state.fem=femSnapshot();section.classList.remove('simulation-stale');$('#fem-state').textContent='계산 완료';
const s=result.summary;$('#fem-metrics').innerHTML=[['최대 변위',number(s.max_sampled_displacement_mm),'mm'],['정상응력 상한',number(s.max_normal_stress_upper_mpa),'MPa'],['절점 / 부재',s.node_count+' / '+s.member_count,'개']].map(([title,value,unit])=>`<div><span>${title}</span><strong>${value}<small>${unit}</small></strong></div>`).join('');$('#fem-scale').value=Math.min(500,Math.max(1,Math.round(400/Math.max(s.max_sampled_displacement_mm,.01))));$('#fem-peak').textContent=number(s.max_normal_stress_upper_mpa)+' MPa';$('#fem-legend').classList.remove('hidden');$('#fem-diagnostics').innerHTML=`<details><summary>계산 근거·가정</summary><p>PyNite ${esc(result.solver.version)} · 자유도 ${s.dof_count} · 평형 상대오차 ${result.equilibrium.relative_error.toExponential(2)}</p>${result.assumptions.map(a=>`<p>${esc(a)}</p>`).join('')}${result.warnings.map(a=>`<p>${esc(a)}</p>`).join('')}</details>`;$('#fem-json').disabled=false;$('#fem-svg').disabled=false;draw();window.dispatchEvent(new Event('design-evaluated'));return true;
 }
 async function execute(isCurrent=()=>true,restoring=false){
  let input;try{input=payload();}catch(error){reset(error.message);throw error;}
  const captured=currentKey();reset('강성 행렬·변위·반력 계산 중');const token=generation;busy=true;
  const active=()=>token===generation&&isCurrent()&&captured===currentKey();
  try{
   const response=await ctx.api(input.plan?'/api/spatial/fem':'/api/simulation/fem',input);
   if(!active()){if(token===generation)$('#fem-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}
   if(input.plan&&response?.solver?.status==='succeeded'){
    if(response.geometry?.mode!=='spatial'||stable(response.input)!==stable(input)||!(/^[a-f0-9]{64}$/.test(response.plan_fingerprint||''))||!(/^[a-f0-9]{64}$/.test(response.input_fingerprint||'')))throw Error('공간 골조 해석의 설계 조건 불일치 · 재해석 필요');
   }else if(restoring&&stable(response?.input?.parameters)!==stable(input.parameters))throw Error('구조 해석의 설계 조건 불일치 · 재해석 필요');
   return present(response,captured);
  }catch(e){if(!active()){if(token===generation)$('#fem-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}reset(restoring?'구조 해석 복원 실패 · 재해석 필요':'계산 중단 · 다시 실행 가능');throw e;}finally{if(token===generation)busy=false;}
 }
 workspace={async restore(input,isCurrent){
  reset('계산 전',true);if(input==null)return true;
  try{
   if(!input||typeof input!=='object'||Boolean(input.plan)!==Boolean(ctx.state.spatialPlan))throw Error('저장된 구조 해석의 설계 조건 불일치');
   if(input.plan){
    const current=payload();
    if(stable(input.plan)!==stable(current.plan)||['azimuth_deg','east_m','north_m'].some(key=>input[key]!==current[key])||input.direct_edits?.length||!input.loads||typeof input.loads!=='object')throw Error('저장된 공간 골조의 설계 조건 불일치');
    input=input.loads;
   }else if(stable(input.parameters)!==stable(ctx.params()))throw Error('저장된 구조 해석의 설계 조건 불일치');
   if(input.scenario_provenance&&!scenarioProvenanceMatches(input.scenario_provenance,input,ctx.getEnvironment()))throw Error('저장된 구조 하중의 환경 조건 불일치 · 하중 재확인 필요');
   const allowed=['layout','elastic_modulus_gpa','poisson_ratio','yield_strength_mpa','density_kg_m3','floor_dead_kpa','include_self_weight','scenario_provenance'];
   extraInput=Object.fromEntries(allowed.filter(k=>Object.hasOwn(input,k)).map(k=>[k,input[k]]));
   if(input.layout!=null&&input.layout!==ctx.params().layout)throw Error('구조 해석 배치 조건 불일치');
   for(const [name,,,value,min,max]of inputs){const v=input[name]??value;if(typeof v!=='number'||!Number.isFinite(v)||v<min||v>max)throw Error('저장된 구조 해석 입력 범위 확인 필요');$('#fem-'+name).value=String(v);$('#fem-'+name).step='any';}
   if(input.support!=null&&!['fixed','pinned'].includes(input.support))throw Error('기초 지점 조건 확인 필요');$('#fem-support').value=input.support||'fixed';
   return await execute(isCurrent,true);
  }catch(e){if(isCurrent()&&!busy&&result==null)$('#fem-state').textContent='구조 해석 복원 실패 · 재해석 필요';throw e;}
 }};
 ctx.bind('#fem-run',async()=>{if(!$('#fem-form').reportValidity())return false;return execute();});

 function save(content,type,name){if(!femSnapshot())throw Error('조건 변경 · 재해석 후 저장 가능');const a=document.createElement('a'),url=URL.createObjectURL(new Blob([content],{type}));a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}
 ctx.bind('#fem-json',()=>save(JSON.stringify(result,null,2),'application/json','modular-fem.json'),()=>!!femSnapshot());
 ctx.bind('#fem-svg',()=>save($('#fem-view svg').outerHTML.replace('<svg ','<svg xmlns="http://www.w3.org/2000/svg" '),'image/svg+xml','modular-fem.svg'),()=>!!femSnapshot());
}
