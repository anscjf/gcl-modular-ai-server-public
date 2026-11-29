import {drawCFD} from './cfd-field.js';
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let context,result=null,key=null,workspace=null,generation=0,busy=false;
const stable=v=>JSON.stringify(v,(_,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x);
const validId=id=>typeof id==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id);
const publicMode=()=>context?.state.capabilities?.public_demo===true;
const unsupported=()=>context?.state.spatialPlan||context?.state.directEdits?.length;
export async function restoreCFD(resultId,{isCurrent=()=>true}={}){if(!workspace||!isCurrent())return false;return workspace.restore(resultId,isCurrent);}

function payload(){if(unsupported())throw Error('현재 공간 배치·부재 편집의 유동 해석 미지원 · 기본 본체 평면만 지원');const p={parameters:context.params(),mode:'reference_2d'};for(const field of ['reynolds','resolution','max_steps','tolerance']){const el=$('#cfd-'+field);if(!el.checkValidity()||el.value==='')throw Error('유동 해석 입력 범위 확인 필요');p[field]=+el.value;}if(publicMode()&&(p.resolution!==12||p.max_steps>24000))throw Error('공개 유동 해석: 격자 12 · 최대 24,000회');return p;}
function currentKey(){try{return stable(payload())}catch{return null}}
export function cfdSnapshot(){return result&&key===currentKey()?{id:result.id,input:result.input,input_fingerprint:result.input_fingerprint,converged:result.converged,status:result.status}:null;}
export function mountCFDWorkspace(ctx){context=ctx;generation++;busy=false;result=null;key=null;const section=document.createElement('section');section.className='simulation-workspace';section.id='cfd-workspace';
 section.innerHTML=`<div class="panel-heading"><h2>유동 해석 <span class="method-tag">CFD</span></h2><span>2차원 기준 유동</span><span id="cfd-state" role="status">계산 전</span></div><div class="simulation-layout"><form class="simulation-inputs" id="cfd-form"><h3>평면·유동 조건</h3><p class="subtle" id="cfd-geometry"></p><label>해석 Reynolds 수<input id="cfd-reynolds" type="number" value="40" min="20" max="100" step="1" required></label><label>대표 길이당 격자<select id="cfd-resolution"><option value="12">12</option><option value="16">16</option><option value="20">20</option></select></label><label>최대 반복 수<select id="cfd-max_steps"><option value="24000">24,000</option><option value="6000">6,000</option><option value="10000">10,000</option><option value="12000">12,000</option></select></label><label>속도장 수렴 기준<select id="cfd-tolerance"><option value=".001">1 × 10⁻³</option><option value=".0001" selected>1 × 10⁻⁴</option><option value=".00001">1 × 10⁻⁵</option></select></label><button type="button" class="primary" id="cfd-run">유동 해석 실행 <span>→</span></button><button type="button" class="secondary" id="cfd-cancel" disabled>이어 계산 중단</button><details><summary>해석 범위</summary><p>본체 평면 주위의 저 Reynolds 수 기준 문제. 실제 대기와 다른 점성을 사용하며, 현장 풍압·환기량·외피 성능 예측에는 적용 불가.</p><p>건물 높이·차양·외피·열·지형·난류는 미포함.</p></details></form><div class="simulation-results"><div class="simulation-metrics" id="cfd-metrics"></div><div id="cfd-view" class="simulation-view"><div class="simulation-empty">유속·압력계수 분포<div>실제 격자 계산 후 결과 표시</div></div></div><div class="cfd-view-controls"><label>표시 값<select id="cfd-variable"><option value="speed_ratio">유속비 U/U₀</option><option value="cp">압력계수 Cp</option></select></label><label class="simulation-checkbox"><input id="cfd-vectors" type="checkbox" checked>유동 방향</label><span id="cfd-convergence"></span></div><div class="simulation-file-actions"><button id="cfd-json" class="secondary" disabled>해석 데이터 ↓</button><button id="cfd-png" class="secondary" disabled>결과 이미지 ↓</button><button id="cfd-pdf" class="secondary" disabled>유동 검토서 PDF ↓</button></div><div id="cfd-diagnostics"></div></div></div>`;
 $('#fem-workspace').insertAdjacentElement('afterend',section);
 function update(){if(busy){generation++;busy=false;$('#cfd-cancel').disabled=true;$('#cfd-state').textContent='조건 변경 · 이전 요청 결과 제외';}const p=ctx.params();$('#cfd-geometry').textContent=unsupported()?'현재 공간 배치·부재 편집 해석 미지원':`${p.layout==='two'?'12 × 6 m':'12 × 12 m'} · 방위 ${p.azimuth_deg}° · 풍향 ${p.wind_from_deg}° · 입력 풍속 ${p.wind_speed_m_s} m/s`;if(result&&key!==currentKey()){$('#cfd-state').textContent='조건 변경 · 재해석 필요';section.classList.add('simulation-stale');for(const id of ['json','png','pdf'])$('#cfd-'+id).disabled=true;}}
 section.querySelectorAll('.simulation-inputs input,.simulation-inputs select').forEach(el=>el.addEventListener('input',update));for(const event of ['design-values','design-invalidated','spatial-plan-changed','spatial-reset','model-direct-edit'])window.addEventListener(event,update);update();
 function draw(){if(!result)return;let canvas=$('#cfd-canvas');if(!canvas){$('#cfd-view').innerHTML='<canvas id="cfd-canvas" role="img" aria-label="2차원 수치해석 유속·압력계수 분포"></canvas>';canvas=$('#cfd-canvas');}drawCFD(canvas,result,$('#cfd-variable').value,$('#cfd-vectors').checked);}
 $('#cfd-variable').addEventListener('change',draw);$('#cfd-vectors').addEventListener('change',draw);
 function reset(message='계산 전',defaults=false){
  generation++;busy=false;result=null;key=null;ctx.state.cfd=null;$('#cfd-cancel').disabled=true;
  if(defaults){for(const [name,value]of Object.entries({reynolds:'40',resolution:'12',max_steps:'24000',tolerance:'.0001'}))$('#cfd-'+name).value=value;$('#cfd-reynolds').step='1';}
  section.classList.remove('simulation-stale');$('#cfd-state').textContent=message;for(const id of ['json','png','pdf'])$('#cfd-'+id).disabled=true;$('#cfd-metrics').innerHTML='';$('#cfd-diagnostics').innerHTML='';$('#cfd-convergence').textContent='';$('#cfd-view').innerHTML='<div class="simulation-empty">유동 해석 결과 없음</div>';window.dispatchEvent(new Event('design-evaluated'));
 }
 function present(response,captured){result=response;key=captured;ctx.state.cfd={id:response.id,input:response.input,input_fingerprint:response.input_fingerprint};section.classList.remove('simulation-stale');$('#cfd-state').textContent=response.converged?'수렴 확인':'미수렴 · 반복·격자 조건 검토 필요';const d=response.diagnostics,s=response.scope;$('#cfd-metrics').innerHTML=[['해석 / 실제 Re',`${s.solved_reynolds.toLocaleString()} / ${s.actual_air_reynolds.toLocaleString()}`],['속도장 상대 변화',d.residual.toExponential(2)],['입출구 질량 불균형',(d.mass_flux_imbalance*100).toFixed(3)+'%']].map(([label,value])=>`<div><span>${label}</span><strong>${value}</strong></div>`).join('');$('#cfd-convergence').textContent=`${d.steps.toLocaleString()}회 계산 · ${response.elapsed_seconds}초 · ${response.grid.nx} × ${response.grid.ny} 격자`;$('#cfd-diagnostics').innerHTML=`<details><summary>계산 근거·가정</summary><p>해석 점성 ${s.effective_kinematic_viscosity_m2_s.toPrecision(4)} m²/s · 실제 공기 점성 대비 ${s.viscosity_multiplier.toLocaleString()}배</p>${response.limitations.map(x=>`<p>${esc(x)}</p>`).join('')}</details>`;for(const id of ['json','png'])$('#cfd-'+id).disabled=false;$('#cfd-pdf').disabled=response.continuation?.can_continue===true||!(response.artifacts?.pdf||['stateless','bounded-continuation'].includes(response.storage));draw();window.dispatchEvent(new Event('design-evaluated'));return true;}
 async function execute(){
  const input=payload(),captured=stable(input),isPublic=publicMode();reset('격자 유동 계산 중');const token=generation;busy=true;
  const active=()=>token===generation&&captured===currentKey(),started=Date.now();let lastSteps=0;
  $('#cfd-cancel').disabled=false;
  const timer=setInterval(()=>{if(active())$('#cfd-state').textContent=`격자 유동 계산 중 · ${lastSteps.toLocaleString()} / ${input.max_steps.toLocaleString()}회 · ${Math.floor((Date.now()-started)/1000)}초`;},1000);
  try{
   for(let slice=0;slice<32;slice++){
    const response=await ctx.api(isPublic?'/api/public/cfd/analyse':'/api/simulation/cfd',input);
    if(!active()){if(token===generation)$('#cfd-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}
    if(isPublic&&(!['stateless','bounded-continuation'].includes(response.storage)||response.id!=null||stable(response.input)!==stable({...input,wind_speed_m_s:input.parameters.wind_speed_m_s,wind_from_deg:input.parameters.wind_from_deg})))throw Error('유동 해석의 입력 조건 불일치');
    if(isPublic&&response.continuation?.can_continue===true){
     const steps=response.diagnostics?.steps;
     if(response.status!=='time_limit'||!Number.isInteger(steps)||steps<=lastSteps||steps>=input.max_steps)throw Error('이어 계산 상태 만료 또는 진행 단계 불일치 · 다시 실행 필요');
     lastSteps=steps;present(response,captured);$('#cfd-pdf').disabled=true;
     $('#cfd-state').textContent=`이어 계산 중 · ${steps.toLocaleString()} / ${input.max_steps.toLocaleString()}회 · 미수렴`;
     if(Date.now()-started>=540000||slice===31){$('#cfd-state').textContent='이어 계산 대기 한도 · 미수렴 · 다시 실행 시 남은 단계 진행';return false;}
     continue;
    }
    return present(response,captured);
   }
  }catch(e){if(!active())return false;reset('계산 중단 · 다시 실행 가능');throw e;}finally{clearInterval(timer);if(token===generation){busy=false;$('#cfd-cancel').disabled=true;}}
 }
 $('#cfd-cancel').addEventListener('click',()=>{generation++;busy=false;$('#cfd-cancel').disabled=true;$('#cfd-state').textContent='이어 계산 중단 · 현재 요청 종료 후 서버 상태 임시 유지';});
 workspace={async restore(id,isCurrent){
  reset('계산 전',true);if(id==null)return true;if(publicMode())throw Error('공개 해석 기록은 서버에 영구 보관하지 않음 · 현재 조건으로 재실행 필요');const token=generation,captured=currentKey();busy=true;
  const active=()=>token===generation&&isCurrent()&&captured===currentKey();$('#cfd-state').textContent='저장된 유동 해석 확인 중';
  try{
   if(!validId(id))throw Error('저장된 유동 해석 ID 확인 필요');
   const response=await ctx.api(`/api/simulation/cfd/${id}/json`);if(!active()){if(token===generation)$('#cfd-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}
   const input=response?.input,p=ctx.params();
   if(response?.id!==id||!input||stable(input.parameters)!==stable(p))throw Error('저장된 유동 해석의 설계 조건 불일치');
   if(input.mode!=='reference_2d'||input.wind_speed_m_s!==p.wind_speed_m_s||input.wind_from_deg!==p.wind_from_deg)throw Error('저장된 유동 해석의 유동 조건 불일치 · 재해석 필요');
   for(const [name,min,max,integer]of [['reynolds',20,100,false],['resolution',12,20,true],['max_steps',1000,24000,true],['tolerance',.00001,.001,false]]){
    const value=input[name];if(typeof value!=='number'||!Number.isFinite(value)||value<min||value>max||(integer&&!Number.isInteger(value)))throw Error('저장된 유동 해석 입력 범위 확인 필요');
    const el=$('#cfd-'+name);if(name==='reynolds')el.step='any';if(el.options&&![...el.options].some(o=>Number(o.value)===value)){const option=document.createElement('option');option.value=String(value);option.textContent=String(value)+' · 저장값';el.append(option);}else if(el.options){el.value=[...el.options].find(o=>Number(o.value)===value).value;continue;}el.value=String(value);
   }
   if(!['converged','iteration_limit','time_limit'].includes(response.status)||typeof response.converged!=='boolean')throw Error('저장된 유동 해석 완료 상태 확인 필요');
   response.artifacts={...response.artifacts,pdf:`/api/simulation/cfd/${id}/pdf`};return present(response,currentKey());
  }catch(e){if(token!==generation||!isCurrent()){if(token===generation)$('#cfd-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}reset('유동 해석 복원 실패 · 재해석 필요');throw e;}finally{if(token===generation)busy=false;}
 }};
 ctx.bind('#cfd-run',async()=>{if(!$('#cfd-form').reportValidity())return false;return execute();});
 let lastPublic=publicMode();function configurePublic(){const next=publicMode();if(next!==lastPublic){reset('실행 모드 변경 · 재해석 필요',true);lastPublic=next;}for(const [field,max]of [['resolution',12],['max_steps',24000]]){const el=$('#cfd-'+field);for(const option of el.options||[])option.disabled=next&&+option.value>max;if(next&&+el.value>max)el.value=String(max);}update();}window.addEventListener('service-capabilities',configurePublic);configurePublic();

 function guard(){if(!cfdSnapshot())throw Error('조건 변경 · 재해석 후 저장 가능');}
 function save(blob,name){guard();const a=document.createElement('a'),url=URL.createObjectURL(blob);a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}
 ctx.bind('#cfd-json',()=>save(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}),'modular-cfd.json'),()=>!!cfdSnapshot());
 ctx.bind('#cfd-png',async()=>{guard();const blob=await new Promise(resolve=>$('#cfd-canvas').toBlob(resolve,'image/png'));if(!blob)throw Error('이미지 생성 실패');save(blob,'modular-cfd.png');},()=>!!cfdSnapshot());
 ctx.bind('#cfd-pdf',async()=>{guard();if(!['stateless','bounded-continuation'].includes(result.storage)){await ctx.download(result.artifacts.pdf,'modular-cfd.pdf');return;}const captured=currentKey(),token=generation,fingerprint=result.input_fingerprint,input=JSON.parse(JSON.stringify(result.input));const headers={'Content-Type':'application/json'},apiKey=sessionStorage.getItem('gyeop-api-key');if(apiKey)headers['X-API-Key']=apiKey;const response=await fetch('/api/public/cfd/report',{method:'POST',headers,body:JSON.stringify(input)});if(!response.ok)throw Error(response.status===409?'계산 상태 만료 · 같은 조건으로 해석 재실행 필요':'유동 검토서 생성 실패 · 잠시 후 재시도');if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('유동 검토서 응답 형식 오류');if(response.headers.get('x-analysis-fingerprint')!==fingerprint)throw Error('유동 검토서의 입력 조건 불일치');const blob=await response.blob();if(token!==generation||captured!==currentKey())throw Error('조건 변경 · 이전 검토서 다운로드 제외');save(blob,'modular-cfd.pdf');},()=>!!cfdSnapshot()&&result.continuation?.can_continue!==true&&!!(result.artifacts?.pdf||['stateless','bounded-continuation'].includes(result.storage)));
}


