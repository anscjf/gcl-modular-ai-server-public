import {renderSolarComparison,solarGeometryLabel} from './solar-comparison.js';

const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const ACTIVE=new Set(['queued','running','cancelling']);
const TERMINAL=new Set(['succeeded','partial','failed','cancelled','interrupted']);
const roofs={stepped:'단차 지붕',mono:'편경사 지붕',butterfly:'중앙 집수 지붕',sawtooth:'톱니 지붕'};
const facades={triangular:'삼각 외피',vertical_fins:'수직핀'};
const statuses={queued:'접수 대기',running:'진행 중',cancelling:'중단 요청 반영 중',succeeded:'완료',partial:'일부 완료',failed:'실패',cancelled:'중단 완료',interrupted:'작업 감시 중단'};
const stages={queued:'대기',model:'모델 생성',solar:'창면 일사 계산',render:'이미지 렌더링',compare:'완료 모델 비교',complete:'검토 종료'};
const rowStates={queued:'대기',model_running:'모델 생성 중',model_completed:'모델 생성 완료',solar_running:'창면 일사 계산 중',succeeded:'일사 계산 완료',failed:'실패'};
const copy=v=>JSON.parse(JSON.stringify(v));
const canonical=v=>JSON.stringify(normalize(v));
function normalize(v){return Array.isArray(v)?v.map(normalize):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,normalize(v[k])])):v;}
const shapeKey=p=>`${p.roof_profile}/${p.facade_pattern}`;
const formatted=n=>Number.isFinite(n)?n.toLocaleString('ko-KR',{maximumFractionDigits:1}):'—';
function recentLabel(item){
 let time='시각 미확인';
 if(Number.isFinite(item.created_at)){const date=new Date(item.created_at*1000);if(Number.isFinite(date.getTime())){const parts=Object.fromEntries(new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(date).map(x=>[x.type,x.value]));time=`${parts.month}.${parts.day} ${parts.hour}:${parts.minute}`;}}
 const layout=item.layout??item.request?.parameters?.layout;
 const total=item.counts?.total??item.rows?.length;
 return `${time} · ${layout==='two'?'2동':layout==='eight'?'4+4동':'구성 미확인'} · ${Number.isInteger(total)&&total>0?total+'안':'대안 수 미확인'} · ${item.integrity_error?'기록 확인 필요':statuses[item.status]||'상태 확인'}`;
}
function expectedParameters(record,index){const r=record.request;if(index===0)return r.parameters;const alt=r.alternatives[index-1];if(!alt)throw Error('작업에 포함되지 않은 대안');return {...r.parameters,...Object.fromEntries(Object.entries(alt).filter(([,v])=>v!==null))};}
function validateRecord(record,id){
 if(!record||!UUID.test(record.id)||id&&record.id!==id||!ACTIVE.has(record.status)&&!TERMINAL.has(record.status))throw Error('대안 검토 기록 확인 불가');
 if(!record.request?.parameters||!Array.isArray(record.request.alternatives)||!Array.isArray(record.rows)||record.rows.length!==record.request.alternatives.length+1||record.rows.length<2||record.rows.length>4)throw Error('대안 검토 입력 확인 불가');
 const indices=new Set();for(const row of record.rows){if(!Number.isInteger(row.index)||indices.has(row.index)||row.index<0||row.index>=record.rows.length||canonical(row.parameters)!==canonical(expectedParameters(record,row.index)))throw Error('후보 형상과 작업 입력 불일치');indices.add(row.index);}
 return record;
}
function ownedComparison(record){
 const c=record?.comparison;if(!c)return null;
 const success=record.rows.filter(r=>r.status==='succeeded'&&UUID.test(r.mesh_solar_result_id)&&UUID.test(r.revision_id));
 if(c.status!=='succeeded'||!c.comparable||!Array.isArray(c.rows)||c.rows.length<2||c.rows.length>4||c.goal!==record.request.goal)throw Error('비교 결과 확인 불가');
 const ids=new Set();for(const row of c.rows){const owner=success.find(r=>r.mesh_solar_result_id===row.job_id&&r.revision_id===row.revision_id);if(!owner||ids.has(row.job_id))throw Error('작업에 포함되지 않은 비교 결과');ids.add(row.job_id);}
 if(c.rows[0].job_id!==record.rows.find(r=>r.index===0)?.mesh_solar_result_id)throw Error('비교 기준안 불일치');
 return c;
}

export function mountModelStudies(ctx,parcelState=()=>null){
 const section=document.createElement('section');section.id='model-studies';section.className='model-studies';
 section.innerHTML=`<div class="model-study-heading"><h3>모델 대안 검토</h3></div><p id="model-study-baseline" class="model-study-baseline"></p><fieldset id="model-study-options" class="model-study-options"><legend>비교할 형식 · 1~3개</legend></fieldset><div class="model-study-actions"><label>비교 기준<select id="model-study-goal"><option value="balanced">계절 균형</option><option value="summer_shade">여름 차폐</option><option value="winter_sun">겨울 일사 유입</option></select></label><label class="model-study-render-label"><input id="model-study-render" type="checkbox" checked>후보 이미지 렌더링</label><button id="model-study-run" class="primary" disabled>모델 대안 검토 시작 →</button><button id="model-study-cancel" class="secondary" disabled>후속 작업 중단</button></div><details><summary>검토 범위</summary><p class="subtle">접수 조건의 형상·창면 일사 비교. 구조 안전·실내 냉난방 부하 판정 제외.</p></details><details class="model-study-resume"><summary>기존 작업 조회</summary><label>작업 ID<input id="model-study-record" type="text" autocomplete="off" placeholder="저장한 작업 ID"></label><button id="model-study-load" class="secondary">기록 조회</button></details>`;
 document.querySelector('#assistant').append(section);
 const results=document.createElement('section');results.id='model-study-results';results.className='model-study-results';results.hidden=true;
 results.innerHTML=`<div class="panel-heading"><h2>모델 대안 검토 결과</h2><span id="model-study-status" role="status" aria-live="polite"></span></div><div class="model-study-progress"><p id="model-study-stage"></p><progress id="model-study-progress" max="1" value="0" aria-label="창면 일사 계산 완료 모델 수"></progress><p id="model-study-counts" class="subtle"></p><p id="model-study-error" role="alert"></p></div><details><summary>고정 입력과 작업 기록</summary><p id="model-study-input"></p><p id="model-study-identity"></p></details><div id="model-study-candidates" class="model-study-candidates"></div><div id="model-study-comparison" class="model-study-comparison"></div><div class="model-study-downloads"><button id="model-study-json" class="secondary" disabled>작업 기록 JSON ↓</button><button id="model-study-pdf" class="secondary" disabled>비교 PDF ↓</button></div>`;
 const following=document.querySelector('.comparison-panel');if(following)following.before(results);else document.querySelector('.design-page').append(results);
 const $=name=>document.querySelector('#model-study-'+name),choices=[];
 const recentButton=document.createElement('button');recentButton.id='model-study-recent';recentButton.className='secondary';recentButton.textContent='최근 작업 목록';
 const recentRecords=document.createElement('div');recentRecords.id='model-study-records';recentRecords.className='model-study-records';recentRecords.setAttribute('aria-live','polite');$('load').parentNode.append(recentButton,recentRecords);
 let record=null,version=0,readSequence=0,listSequence=0,timer=null,pending=false,queryFailed=false,applying=false,pdfPending=false,disposed=false;
 const images=new Map();let comparison=null,renderedRowsKey='';
 const getParcel=()=>typeof parcelState==='function'?parcelState():parcelState?.getState?.()??null;
 const workspaceKey=()=>canonical({parameters:ctx.params(),rates:ctx.rates(),parcel:getParcel(),title:document.querySelector('#project-name')?.value,environment:ctx.getEnvironment?.()??null,site_evidence:ctx.getSiteEvidence?.()??null,observation:ctx.getObservation?.()??null});
 let editEpoch=0;const noteEdit=e=>{if(e.isTrusted)editEpoch++;};document.addEventListener?.('input',noteEdit);document.addEventListener?.('change',noteEdit);
 const current=ticket=>!disposed&&ticket===version;
 const isActive=()=>!!record&&ACTIVE.has(record.status);
 const reportError=e=>{ctx.error?.(e);};
 function bind(name,fn){$(name).addEventListener('click',()=>{if($(name).disabled)return;Promise.resolve().then(fn).catch(reportError);});}
 function cleanImages(){for(const item of images.values()){item.cancelled=true;if(item.url)URL.revokeObjectURL(item.url);}images.clear();}
 function stopPoll(){if(timer!==null)clearTimeout(timer);timer=null;}
 function refresh(){
  const locked=pending||applying||isActive();const baseline=shapeKey(locked?record?.request.parameters||ctx.params():ctx.params());
  for(const item of choices){const same=shapeKey(item.parameters)===baseline;if(same)item.input.checked=false;item.input.disabled=locked||same;item.label.classList[same?'add':'remove']('is-baseline');}
  const count=choices.filter(c=>c.input.checked).length;
  $('baseline').textContent=`기준안 · ${solarGeometryLabel(locked?record?.request.parameters||ctx.params():ctx.params())}`;
  $('run').disabled=locked||count<1||count>3;$('goal').disabled=locked;$('render').disabled=locked;
  $('cancel').disabled=pending||applying||!isActive()||record.cancel_requested||record.status==='cancelling';$('load').disabled=pending||applying;
  for(const b of recentRecords.querySelectorAll('button'))b.disabled=pending||applying;
  $('json').disabled=!record;$('pdf').disabled=!comparison||pdfPending;
  for(const b of $('candidates').querySelectorAll('button'))b.disabled=applying||pending||!TERMINAL.has(record?.status)||b.getAttribute('data-valid')!=='true';
 }
 for(const [roof,label] of Object.entries(roofs))for(const [facade,facadeLabel] of Object.entries(facades)){
  const row=document.createElement('label');row.className='model-study-option';const input=document.createElement('input');input.type='checkbox';input.value=roof+'/'+facade;input.setAttribute('aria-label',label+' · '+facadeLabel);const text=document.createElement('span');text.textContent=label+' · '+facadeLabel;row.append(input,text);$('options').append(row);
  choices.push({input,label:row,parameters:{roof_profile:roof,facade_pattern:facade}});
  input.addEventListener('change',()=>{if(choices.filter(x=>x.input.checked).length>3){input.checked=false;ctx.toast?.('비교 대안 최대 3개');}refresh();});
 }
 $('render').checked=true;
 function schedule(ticket){stopPoll();if(current(ticket)&&isActive()&&!queryFailed)timer=setTimeout(()=>poll(ticket).catch(reportError),2500);}
 function summary(){
  const r=record,c=r.counts||{},elapsed=Math.max(0,Math.floor(((r.finished_at||Date.now()/1000)-(r.started_at||r.created_at||Date.now()/1000))/60));
  $('status').textContent=queryFailed?'조회 중단 · 서버 작업 상태 확인 필요':statuses[r.status];
  $('stage').textContent=`${stages[r.stage]||'상태 확인'} · ${elapsed}분 경과`;
  $('progress').max=r.rows.length;$('progress').value=c.solar_completed||0;
  $('counts').textContent=`전체 ${r.rows.length}안 · 모델 ${c.models_completed||0}안 · 일사 ${c.solar_completed||0}안 · 렌더 ${c.renders_completed||0}안 완료 · 실패 ${c.failed||0}안`;
  $('error').textContent=r.error|| (r.status==='cancelling'?'실행 중인 개별 작업 종료 후 후속 접수 중단':'');
  $('identity').textContent='작업 ID · '+r.id;$('record').value=r.id;
  $('input').textContent=`${r.request.parameters.layout==='eight'?'4+4동':'2동'} · ${solarGeometryLabel(r.request.parameters)} · 방위 ${r.request.parameters.azimuth_deg}° · 차양 ${r.request.parameters.projection_m} m`;
 }
 async function candidateImage(row,img,label,ticket){
  if(!UUID.test(row.render_job_id)||row.image_url!==`/api/render/jobs/${row.render_job_id}/image.png`){label.textContent=row.render_error?'렌더 실패 · '+row.render_error:'렌더 미생성';return;}
  const key=row.render_job_id;let entry=images.get(key);
  if(entry?.url){img.src=entry.url;img.hidden=false;label.hidden=true;return;}
  if(entry){entry.img=img;entry.label=label;return;}
  entry={img,label,cancelled:false};images.set(key,entry);label.textContent='렌더 이미지 수신 중';
  try{const headers={},token=sessionStorage.getItem('gyeop-api-key');if(token)headers['X-API-Key']=token;
   const response=await fetch(row.image_url,{headers,cache:'no-store'});if(!response.ok||!response.headers.get('content-type')?.includes('image/png'))throw Error('렌더 이미지 수신 실패');const blob=await response.blob();
   if(!current(ticket)||entry.cancelled)return;entry.url=URL.createObjectURL(blob);entry.img.src=entry.url;entry.img.hidden=false;entry.label.hidden=true;
  }catch(error){if(current(ticket)&&!entry.cancelled)entry.label.textContent='렌더 이미지 조회 실패 · 기록 재조회 필요';}
 }
 function showRows(ticket){
  const key=canonical({rows:record.rows,comparison:record.comparison});if(key===renderedRowsKey)return;renderedRowsKey=key;$('candidates').innerHTML='';
  for(const row of [...record.rows].sort((a,b)=>a.index-b.index)){
   const card=document.createElement('article');card.className='model-study-candidate';
   const image=document.createElement('img');image.hidden=true;image.alt=(row.index===0?'기준안':'대안 '+row.index)+' 실제 생성 모델';image.loading='lazy';
   const placeholder=document.createElement('p');placeholder.className='model-study-image-state';placeholder.textContent='렌더 미생성';
   const heading=document.createElement('h3');heading.textContent=`${row.index===0?'기준안':'대안 '+row.index} · ${solarGeometryLabel(row.parameters)}`;
   const state=document.createElement('p');state.className='subtle';state.textContent=(row.render_status==='running'?'렌더링 중':rowStates[row.status]||'상태 확인')+(row.error?' · '+row.error:'');
   card.append(image,placeholder,heading,state);
   const metric=comparison?.rows.find(x=>x.job_id===row.mesh_solar_result_id);if(metric){const text=document.createElement('p');text.className='model-study-metrics';text.textContent=`여름 ${formatted(metric.periods.summer.absolute_kwh.arriving_direct_kwh)} kWh · 겨울 ${formatted(metric.periods.winter.absolute_kwh.arriving_direct_kwh)} kWh`;card.append(text);}
   const apply=document.createElement('button');apply.className='secondary';apply.textContent='현재 설계에 적용';apply.setAttribute('data-valid',String(row.status==='succeeded'&&UUID.test(row.revision_id)&&UUID.test(row.mesh_solar_result_id)));apply.addEventListener('click',()=>{if(!apply.disabled)applyCandidate(row.index).catch(reportError);});card.append(apply);$('candidates').append(card);void candidateImage(row,image,placeholder,ticket);
  }
 }
 function publish(data,ticket,id){
  if(!current(ticket))return false;validateRecord(data,id);const next=ownedComparison(data);record=copy(data);comparison=next?copy(next):null;queryFailed=false;results.hidden=false;summary();showRows(ticket);$('comparison').innerHTML=comparison?renderSolarComparison(comparison):'';refresh();schedule(ticket);return true;
 }
 function newObservation(){version++;stopPoll();cleanImages();renderedRowsKey='';comparison=null;record=null;queryFailed=false;$('candidates').innerHTML='';$('comparison').innerHTML='';$('error').textContent='';results.hidden=false;return version;}
 async function start(){
  refresh();if($('run').disabled)throw Error('기준안과 다른 대안 1~3개 선택 필요');
  const input=copy({parameters:ctx.params(),parcel_context:getParcel(),alternatives:choices.filter(x=>x.input.checked).map(x=>x.parameters),goal:$('goal').value,grid_n:6,rates:ctx.rates(),render_images:$('render').checked,environment_conditions:ctx.getEnvironment?.()??null,site_evidence:ctx.getSiteEvidence?.()??null,site_report_id:ctx.state?.site?.id||null,site_report_sha256:ctx.state?.site?.evidence_sha256||null,telemetry:ctx.getObservation?.()??null});
  const ticket=newObservation();pending=true;$('status').textContent='작업 접수 중';refresh();
  try{const data=await ctx.api('/api/studio/model-studies',input);if(!current(ticket))return false;publish(data,ticket);results.scrollIntoView?.({block:'start',behavior:window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});return true;
  }catch(error){if(!current(ticket))return false;$('status').textContent='작업 접수 확인 필요';$('error').textContent='중복 접수 전 기존 작업 기록 확인 필요 · '+error.message;throw error;
  }finally{if(current(ticket)){pending=false;refresh();}}
 }
 async function resume(id=$('record').value.trim()){
  if(applying)return false;
  if(!UUID.test(id))throw Error('올바른 작업 ID 입력 필요');const ticket=newObservation();pending=true;$('status').textContent='기존 작업 조회 중';refresh();
  try{const data=await ctx.api('/api/studio/model-studies/'+id);return publish(data,ticket,id);}
  catch(error){if(!current(ticket))return false;$('status').textContent='기록 조회 실패';$('error').textContent=error.message;throw error;}
  finally{if(current(ticket)){pending=false;refresh();}}
 }
 async function listRecent(){
  const sequence=++listSequence;recentButton.disabled=true;recentRecords.textContent='최근 기록 조회 중';
  try{const list=await ctx.api('/api/studio/model-studies?limit=20');if(disposed||sequence!==listSequence)return false;if(!Array.isArray(list))throw Error('작업 목록 형식 확인 필요');recentRecords.textContent='';recentRecords.innerHTML='';
   if(!list.length){recentRecords.textContent='저장된 작업 없음';return true;}
   for(const item of list){if(!UUID.test(item.id))continue;const button=document.createElement('button');button.className='text-link';button.textContent=recentLabel(item);button.setAttribute('title','작업 ID · '+item.id);button.setAttribute('aria-label',button.textContent+' 기록 조회');button.addEventListener('click',()=>{if(!pending&&!applying)resume(item.id).catch(reportError);});recentRecords.append(button);}refresh();return true;
  }catch(error){if(disposed||sequence!==listSequence)return false;recentRecords.textContent='목록 조회 실패 · 다시 조회 필요';throw error;}
  finally{if(!disposed&&sequence===listSequence)recentButton.disabled=false;}
 }
 async function poll(ticket=version){
  if(!current(ticket)||!record)return false;const id=record.id,read=++readSequence;
  try{const data=await ctx.api('/api/studio/model-studies/'+id);if(read!==readSequence)return false;return publish(data,ticket,id);}
  catch(error){if(!current(ticket)||read!==readSequence)return false;queryFailed=true;stopPoll();summary();$('error').textContent=error.message+' · 작업 ID로 재조회 필요';refresh();throw error;}
 }
 async function cancel(){
  if(!isActive()||pending)return false;const ticket=version,id=record.id,read=++readSequence;stopPoll();pending=true;refresh();
  try{const data=await ctx.api(`/api/studio/model-studies/${id}/cancel`,{});if(read!==readSequence)return false;return publish(data,ticket,id);}
  catch(error){if(!current(ticket)||read!==readSequence)return false;queryFailed=true;summary();$('error').textContent='중단 요청 확인 불가 · 작업 ID로 재조회 필요';throw error;}
  finally{if(current(ticket)){pending=false;refresh();}}
 }
 async function applyCandidate(index){
  if(applying||!record||!TERMINAL.has(record.status))return false;
  const row=record.rows.find(x=>x.index===index);if(!row||row.status!=='succeeded'||!UUID.test(row.revision_id)||!UUID.test(row.mesh_solar_result_id))throw Error('완료된 모델과 일사 결과 필요');
  const ticket=version,id=record.id,key=workspaceKey(),epoch=editEpoch,selection=canonical(row);applying=true;refresh();
  try{const fresh=validateRecord(await ctx.api('/api/studio/model-studies/'+id),id);
   if(!current(ticket)||epoch!==editEpoch||key!==workspaceKey())return false;const verified=fresh.rows.find(x=>x.index===index);if(!verified||canonical(verified)!==selection)throw Error('대안 기록 변경 · 재조회 후 적용 필요');
   const environment=fresh.request.environment_conditions??ctx.getEnvironment?.()??null;
   const sameSite=['layout','latitude','longitude'].every(k=>verified.parameters[k]===ctx.params()[k]);
   const observation=Object.prototype.hasOwnProperty.call(fresh.request,'telemetry')?fresh.request.telemetry:sameSite?ctx.getObservation?.()??null:null;
   const success=await ctx.restoreDesign({title:document.querySelector('#project-name')?.value,parameters:copy(verified.parameters),revision_id:verified.revision_id,mesh_solar_result_id:verified.mesh_solar_result_id,render_job_id:verified.render_status==='succeeded'?verified.render_job_id:null,rates:copy(fresh.request.rates),gis_state:copy(fresh.request.parcel_context??null),environment_conditions:copy(environment),site_evidence:copy(fresh.request.site_evidence??null),site_report_id:fresh.request.site_report_id??null,site_report_sha256:fresh.request.site_report_sha256??null,telemetry:copy(observation)},{isCurrent:()=>current(ticket)});
   if(success&&current(ticket))ctx.toast?.('선택 대안 적용 완료');return !!success;
  }finally{applying=false;refresh();}
 }
 function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}
 function saveJSON(){if(!record)throw Error('작업 기록 조회 필요');download(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}),'modular-model-study-'+record.id.slice(0,8)+'.json');}
 async function savePDF(){
  const c=ownedComparison(record);if(!c||pdfPending)throw Error('완료된 비교 결과 필요');const ticket=version,id=record.id;pdfPending=true;refresh();
  try{const headers={'Content-Type':'application/json'},token=sessionStorage.getItem('gyeop-api-key');if(token)headers['X-API-Key']=token;
   const response=await fetch('/api/simulation/solar-comparison/pdf',{method:'POST',headers,body:JSON.stringify({job_ids:c.rows.map(x=>x.job_id),goal:record.request.goal,rates:record.request.rates,site_evidence:record.request.site_evidence??null,site_report_id:record.request.site_report_id??null,site_report_sha256:record.request.site_report_sha256??null})});
   if(!response.ok)throw Error('비교 PDF 생성 실패');if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('PDF 응답 형식 확인 필요');const blob=await response.blob();if(!current(ticket)||record?.id!==id)return false;download(blob,'modular-model-study-comparison.pdf');return true;
  }finally{pdfPending=false;refresh();}
 }
 bind('run',start);bind('load',()=>resume());bind('recent',listRecent);bind('cancel',cancel);bind('json',saveJSON);bind('pdf',savePDF);window.addEventListener('design-values',refresh);refresh();
 return {start,resume,listRecent,poll,cancel,applyCandidate,saveJSON,savePDF,snapshot:()=>record?copy(record):null,dispose(){disposed=true;version++;listSequence++;stopPoll();cleanImages();window.removeEventListener?.('design-values',refresh);document.removeEventListener?.('input',noteEdit);document.removeEventListener?.('change',noteEdit);}};
}
