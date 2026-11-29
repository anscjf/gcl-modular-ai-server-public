import {mountProjectLibrary} from './project-library.js';
import {connectAccessKey} from './access-key.js';
import {mountServiceConnection} from './service-connection.js';
import {GeometryLoader} from './geometry-workspace.js';
import {modelRatesMarkup,readRates,restoreRates,renderCost} from './cost-workspace.js';
import {environmentState,restoreEnvironment,analyseEnvironment,siteEvidenceSnapshot,restoreSiteEvidence} from './environment-workspace.js';
import {previewReport,currentObservation} from './report-downloads.js';
import {mountWorkspace,emptyMetrics,emptyCandidates,markChanged,renderCandidates,renderQuality,parcelState,restoreParcel,checkParcel,editorState,currentEditor,currentSpatialWorkspace} from './studio-workspace.js';
import {installSpatialGeometry} from './spatial-geometry.js';
import {sceneRequest,sceneDocument,parseSceneDocument,sceneRecords,storeScene,downloadScene} from './scene-contract.js';
import {loadFinishContract} from './finish-contract.js';
import {ModelViewer,layers} from './viewer.js';
import {femSnapshot,restoreFEM} from './fem-workspace.js';
import {cfdSnapshot,restoreCFD} from './cfd-workspace.js';
import {meshSolarSnapshot,restoreMeshSolar} from './mesh-solar-workspace.js';
import {renderSnapshot,restoreRender} from './render-export.js';
import {captureCurrentViewer} from './capture-current-viewer.js';
import {exportCurrentModel} from './browser-model-export.js';
import {mountPublicOperations} from './public-operations.js';
import {createPublicRequestQueue} from './public-request-queue.js';
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function researchText(text){return esc(text).replace(/^#{1,6} +(.+)$/gm,'<strong>$1</strong>').replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/^[-| :]{3,}$/gm,'').replace(/^&gt; ?/gm,'').replace(/[⚠️📌]/gu,'').replace(/\n/g,'<br>')}
const number=(n,d=0)=>Number(n).toLocaleString('ko-KR',{maximumFractionDigits:d});
window.addEventListener('site-context-ready',event=>{if(latestSaved&&JSON.stringify(latestSaved.site_evidence??null)!==JSON.stringify(event.detail?.evidence??null)){latestSaved=null;markChanged();}});
const state={layout:'two',roof_profile:'stepped',facade_pattern:'triangular',goal:'balanced',prompt:'',parameters:null,metrics:null,study:null,revision:null,site:null,cost:null,project:null,loading:false,rates:{},spatialPlan:null,directEdits:[],sceneSourceRevision:null,capabilities:window.gclServiceCapabilities??null};
const isVisitor=()=>state.capabilities?.public_demo===true&&!sessionStorage.getItem('gyeop-api-key');
let publicOperations;
const labels={site:'01 / 부지 분석',design:'02 / 설계 편집',review:'03 / 평가·비용',operate:'04 / 운영 기록',history:'05 / 저장한 설계'};
let viewer,catalog,geometryLoader,modelReady=Promise.resolve(),toastTimer,latestSaved,workspaceEditVersion=0;
function log(s){$('#latest-event').textContent=s;const li=document.createElement('li');li.innerHTML=`<time>${new Date().toLocaleTimeString('ko-KR',{hour12:false})}</time>${esc(s)}`;$('#trace-list').prepend(li)}
function toast(s){$('#toast').textContent=s;$('#toast').classList.remove('hidden');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.add('hidden'),4500)}
function error(e){$('#error').textContent=e.message||String(e);$('#error').classList.remove('hidden');log(`실패 · ${e.message||e}`);setTimeout(()=>$('#error').classList.add('hidden'),11000)}
const publicRequestQueue=createPublicRequestQueue();
async function api(path,body,options={}){if(isVisitor()&&body!==undefined&&!/\/(?:geocode|context)$/.test(path))return publicRequestQueue.run(()=>apiRequest(path,body,options));return apiRequest(path,body,options);}
async function apiRequest(path,body,options={}){({path,body}=sceneRequest(path,body,{plan:state.spatialPlan,patches:state.directEdits}));const started=performance.now();const headers={'X-Gyeop-Mode':options.mode||sessionStorage.getItem('gyeop-mode')||'demo'};if(body!==undefined)headers['Content-Type']='application/json';const key=sessionStorage.getItem('gyeop-api-key');if(key)headers['X-API-Key']=key;const r=await fetch(path,{method:body===undefined?'GET':'POST',headers,body:body===undefined?undefined:JSON.stringify(body)});if(!r.ok){if(r.status===401&&state.capabilities?.public_demo===true)throw Error('사용 권한 확인 필요');let d;try{d=await r.json()}catch{d={detail:r.statusText}}throw new Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail||d))}const d=await r.json();if(!path.match(/\/search\/|\/blender\//))log(`${r.status} · ${path.replace('/api/studio/','')} · ${number(performance.now()-started)} ms`);return d}
function bind(id,fn,enabled){
 let busy=false;const eligible=()=>{try{return enabled?!!enabled():true}catch{return false}};
 $(id).addEventListener('click',async e=>{const b=e.currentTarget;if(busy)return;if(!eligible()){b.disabled=true;return}busy=true;b.disabled=true;try{await fn(e)}catch(e){error(e)}finally{busy=false;b.disabled=!eligible()}});
}
function params(){const p={layout:state.layout,roof_profile:state.roof_profile,facade_pattern:state.facade_pattern,azimuth_deg:+$('#azimuth').value,projection_m:+$('#projection').value,roof_slope_deg:+$('#roof-slope').value,porosity_pct:+$('#porosity').value,drop_m:+$('#drop').value,erv_efficiency:+$('#erv').value,site_width_m:+$('#site-width').value,site_depth_m:+$('#site-depth').value,setback_m:+$('#setback').value,latitude:+$('#latitude').value,longitude:+$('#longitude').value,occupants_per_classroom:+$('#occupants').value,wall_u:+$('#wall-u').value,window_shgc:+$('#shgc').value,obstruction_altitude_deg:+$('#obstruction').value,budget_krw:$('#budget').value===''?null:+$('#budget').value*10000,wind_speed_m_s:+$('#wind-speed').value,wind_from_deg:+$('#wind-from').value,goal:state.goal,prompt:state.prompt||''};if(Object.values(p).some(v=>typeof v==='number'&&!Number.isFinite(v)))throw Error('입력값을 확인하세요.');return p}
function stage(key){document.body.dataset.stage=key;const titles={site:'부지 분석',design:'설계 편집',review:'검증·비용',operate:'운영 조건',history:'프로젝트'};document.querySelector('h1').textContent=titles[key];document.querySelectorAll('[data-workflow]').forEach(x=>x.classList.toggle('active',x.dataset.workflow===key));window.dispatchEvent(new CustomEvent('workspace-stage',{detail:key}));$$('.stage-nav [data-stage]').forEach(b=>{b.classList.toggle('active',b.dataset.stage===key);b.setAttribute('aria-current',b.dataset.stage===key?'step':'false')});$$('[data-panel]').forEach(p=>p.classList.toggle('hidden',p.dataset.panel!==key));$('#stage-label').textContent=labels[key];$('#dock-content').scrollTop=0;if(key==='history')history().catch(error);if(key==='review')cost().catch(error);if(key==='design')ensureViewer().catch(error);window.scrollTo({top:0,behavior:'instant'})}
function invalidate(){state.gisResult=null;state.metrics=null;state.cost=null;state.revision=null;state.study=null;state.copilot_id=null;latestSaved=null;$('#revision-output').innerHTML='';$('#blender-job').textContent='';emptyMetrics('재계산 필요');emptyCandidates();$('#phase-status').textContent='수정됨';$('#cost-result').innerHTML='';$('#search-progress').classList.add('hidden');markChanged();window.dispatchEvent(new Event('design-invalidated'))}
function values(){const p=params();$('#azimuth-value').textContent=`${number(p.azimuth_deg,1)}°`;$('#projection-value').textContent=`${p.projection_m.toFixed(2)} m`;$('#drop-value').textContent=`${p.drop_m.toFixed(2)} m`;$('#erv-value').textContent=`${number(p.erv_efficiency*100)}%`;$('#roof-slope-value').textContent=number(p.roof_slope_deg,2)+'°';$('#porosity-value').textContent=number(p.porosity_pct,1)+'%';if(viewer)syncGeometry().catch(error);window.dispatchEvent(new Event("design-values"))}
async function setLayout(key){state.layout=key;window.dispatchEvent(new Event('spatial-reset'));state.spatialPlan=null;state.directEdits=[];state.sceneSourceRevision=null;state.project=null;state.study=null;state.site=null;$('#site-result').innerHTML='';invalidate();$$('[data-layout]').forEach(b=>b.classList.toggle('active',b.dataset.layout===key));$('#model-number').textContent=key==='two'?'M—02':'M—08';$('#model-caption').textContent=key==='two'?'2동 결합 / 72 m²':'4동 + 4동 / 288 m²';$('#model-loading').classList.remove('hidden');$('#explode').classList.remove('active');$('#section').classList.remove('active');$$('#layer-list input').forEach(x=>x.checked=true);if(!viewer){$('#model-loading').textContent='설계 편집 단계에서 모델 로드';values();}if(viewer)await syncGeometry()}
function setParams(p,{restoreDraft=false}={}){state.prompt=p.prompt||'';state.roof_profile=p.roof_profile??'stepped';state.facade_pattern=p.facade_pattern??'triangular';$$('#parameters input[type=range]').forEach(x=>x.step='any');state.goal=p.goal||'balanced';for(const [id,key] of Object.entries({azimuth:'azimuth_deg',projection:'projection_m','roof-slope':'roof_slope_deg',porosity:'porosity_pct',drop:'drop_m',erv:'erv_efficiency','site-width':'site_width_m','site-depth':'site_depth_m',setback:'setback_m',latitude:'latitude',longitude:'longitude',occupants:'occupants_per_classroom','wall-u':'wall_u',shgc:'window_shgc',obstruction:'obstruction_altitude_deg','wind-speed':'wind_speed_m_s','wind-from':'wind_from_deg'}))if(p[key]!==undefined)$('#'+id).value=p[key];$('#budget').value=p.budget_krw==null?'':p.budget_krw/10000;if(restoreDraft)$('#design-prompt').value=state.prompt;values()}
function bars(data){const max=Math.max(...data,1);return `<svg class="spark-chart" viewBox="0 0 280 90" role="img" aria-label="월별 냉난방 전력 추정">${data.map((v,i)=>`<rect x="${i*23+2}" y="${70-v/max*57}" width="15" height="${v/max*57}" fill="${i<2||i>10?'#315ee8':'#9eafd1'}"/><text x="${i*23+9}" y="86" font-size="11" text-anchor="middle" fill="#67778d">${i+1}</text>`).join('')}</svg>`}
function metrics(m){state.metrics=m;$('#live-metrics').innerHTML=`<div class="metric-grid"><div class="metric-card"><label>연간 냉난방 전력</label><strong>${number(m.annual_hvac_kwh)}</strong><em>kWh</em><p>간이 열수지 추정</p></div><div class="metric-card"><label>여름 일사 차폐</label><strong>${number(m.summer_shade_pct,1)}</strong><em>%</em><p>직달일사 기준</p></div><div class="metric-card"><label>겨울 일사 유입</label><strong>${number(m.winter_admission_pct,1)}</strong><em>%</em><p>직달일사 기준</p></div></div><p class="scope-note">기본형 열수지 · 지붕 형식·경사 및 외피 방식·개구율의 차이 미반영</p><div class="mini-chart-row"><div>월별 전력<small>1월 — 12월</small></div>${bars(m.monthly_kwh)}</div>`;$('#phase-status').textContent='계산 완료';window.dispatchEvent(new Event('design-evaluated'))}
async function evaluate(){const p=params();const r=await api('/api/studio/evaluate',p);if(JSON.stringify(p)===JSON.stringify(params())){metrics(r.metrics);state.parameters=p}return r}
async function poll(path,limit=180000){const start=Date.now();while(Date.now()-start<limit){const d=await api(path);if(['succeeded','failed','interrupted','cancelled','no_feasible_design'].includes(d.status)){if(['failed','interrupted','cancelled'].includes(d.status))throw Error(d.error||({interrupted:'작업 중단 · 상태 확인 후 재실행 필요',cancelled:'작업 취소됨'}[d.status])||'작업 실패');return d}await new Promise(r=>setTimeout(r,900))}throw Error('아직 처리 중입니다. 기록에서 결과를 확인하거나 다시 연결하세요.')}
function pareto(points){const xs=points.map(p=>p.annual_hvac_kwh),ys=points.map(p=>p.winter_admission_pct),x0=Math.min(...xs),xr=Math.max(...xs)-x0||1,y0=Math.min(...ys),yr=Math.max(...ys)-y0||1;return `<svg viewBox="0 0 280 125" style="width:100%" role="img" aria-label="파레토 대안 분포. 오른쪽으로 전력 증가, 위로 겨울 일사 증가"><path d="M25 8V101H272" stroke="#d4dce8" fill="none"/>${points.map(p=>`<circle cx="${29+(p.annual_hvac_kwh-x0)/xr*231}" cy="${94-(p.winter_admission_pct-y0)/yr*77}" r="2.2" fill="#7896cc"/>`).join('')}<text x="270" y="119" text-anchor="end" font-size="11" fill="#67778d">냉난방 전력 →</text><text x="30" y="9" font-size="11" fill="#67778d">겨울 일사 ↑</text></svg>`}
async function search(){const baseline=JSON.stringify(params()),draft=$('#design-prompt').value,p={...params(),prompt:draft};$('#search-progress').classList.remove('hidden');$('#search-progress').innerHTML='<div class="search-stage">대안 탐색 중 · 완료 후 상위 후보의 시간별 성능 재계산</div>';try{if(state.spatialPlan||state.directEdits?.length)throw Error('현재 형상은 설계 편집에서 조건 조정 가능');const d=isVisitor()?{result:await api('/api/public/designs/search',p)}:await (async()=>{const job=await api('/api/studio/search',p);return poll(`/api/studio/search/${job.id}`)})();const r=d.result;if(!r.candidates.length)throw Error(r.message);if(baseline!==JSON.stringify(params())||draft!==$('#design-prompt').value){toast('이전 조건의 탐색 완료 · 현재 조건으로 재탐색 필요');return}state.study=d;metrics(r.baseline);await renderCandidates(r);log(`${r.evaluations}개 대안 비교 · ${r.candidates.length}안 선택`)}catch(e){$('#search-progress').innerHTML='<p class="comparison-method-note">탐색 중단 · 조건 및 실행 기록 확인</p>';throw e}}
async function blender(){if(state.capabilities===null)await connect();if(isVisitor()||state.spatialPlan||state.directEdits?.length){const binary=await exportCurrentModel({state,params,ensureViewer,getViewer:()=>viewer});const url=URL.createObjectURL(new Blob([binary],{type:'model/gltf-binary'})),link=document.createElement('a');link.href=url;link.download='gcl-modular-design.glb';link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);$('#blender-job').textContent='모델 파일 저장 완료';toast('모델 파일 저장 완료');return {storage:'browser',bytes:binary.byteLength};}await ensureViewer();const p=params(),parcelSnapshot=JSON.stringify(parcelState());const parcel=await checkParcel(p);if(parcel&&!parcel.fits)throw Error('경계·이격거리 충돌. 지도에서 배치 또는 조건 수정 필요');$('#blender-job').innerHTML='<div class="search-stage">Blender 별도 씬 생성 → 차양 재모델링 → 일사 광선 검사 → 파일 저장</div>';const job=await api('/api/studio/blender-with-parcel',{parameters:p,parcel_context:parcelState()||{}});sessionStorage.setItem('gyeop-last-blender',job.id);const d=await poll(`/api/studio/blender/${job.id}`,240000);if(JSON.stringify(p)!==JSON.stringify(params())||parcelSnapshot!==JSON.stringify(parcelState())){toast('이전 조건의 파일 생성 완료. 현재 수정안은 다시 생성하세요.');return}state.revision=d;renderRevision(d);await loadRevision(d);await cost();await connect();log(`Blender 완료 · ${d.edited_eaves}개 곡면 수정 · ${number(d.objects)}개 부재`)}
function renderRevision(d){$('#blender-job').innerHTML=`<p class="result-note">편집 가능한 설계 파일 생성 완료<br>${number(d.objects)}개 부재 · 차양 ${d.edited_eaves}개 재생성</p>`;$('#revision-output').innerHTML=`<a class="download-link" data-download href="${d.blend_url}">Blender 원본 <span>.blend ↓</span></a><a class="download-link" data-download href="${d.glb_url}">웹·다른 도구용 모델 <span>.glb ↓</span></a><button class="secondary" id="download-package">설계 패키지 저장 <span>↓</span></button>${d.solar_by_floor.map(f=>`<p class="subtle">${f.floor}층 실제 메시 차폐<br>하지 ${f.summer.blocked_pct??'—'}% · 동지 ${f.winter.blocked_pct??'—'}%<br>정면 주창 · 재질 투과 미반영<br>09–15시 태양시 · 창면 ${number(f.points_per_hour)}점/시각</p>`).join('')}`;renderQuality(d);bind('#download-package',async()=>{const saved=await saveDesign();await download(`/api/studio/designs/${saved.id}/package`,`gyeop-${saved.id.slice(0,8)}.zip`)});$$('[data-download]').forEach(a=>a.onclick=e=>{e.preventDefault();download(a.href,a.href.endsWith('.blend')?'design.blend':'model.glb').catch(error)})}
async function download(url,name){const headers={},key=sessionStorage.getItem('gyeop-api-key');if(key)headers['X-API-Key']=key;const r=await fetch(url,{headers});if(!r.ok)throw Error('파일 다운로드 실패');const blob=await r.blob(),a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)}
function rates(){return readRates($$('[data-rate]'))}
async function cost(){
 if(state.spatialPlan){const plan=state.spatialPlan,count=plan.modules.length;$('#cost-result').innerHTML=`<div class="spatial-review-summary"><h3>${esc(state.spatialTitle||'공간 설계')}</h3><div><strong>${count}</strong><span>모듈</span><strong>${count*36}</strong><span>m²</span></div><p class="subtle">비용 미산정</p></div>`;return null;}if(state.directEdits?.length){$('#cost-result').innerHTML='<p class="subtle">편집 형상 수량 산출 필요</p>';return null;}
 const input={parameters:params(),rates:rates(),revision_id:isVisitor()?null:state.revision?.id||null};
 const snapshot=JSON.stringify({...input,parcel:parcelState()});
 const r=await api('/api/studio/cost',input);
 if(snapshot!==JSON.stringify({parameters:params(),rates:rates(),revision_id:isVisitor()?null:state.revision?.id||null,parcel:parcelState()})){
  toast('이전 조건의 비용 계산 완료 · 현재 조건 재계산 필요');return r;
 }
 state.rates=input.rates;state.cost=r;window.dispatchEvent(new Event('design-evaluated'));
 $('#cost-result').innerHTML=renderCost(r);return r;
}
async function saveDesign(){
 if(state.capabilities===null)await connect();
 if(state.spatialPlan||state.directEdits?.length||state.capabilities?.public_demo===true&&!sessionStorage.getItem('gyeop-api-key')){const document=sceneDocument({title:$('#project-name').value,parameters:params(),plan:state.spatialPlan,patches:editorState(),gis:parcelState(),sourceRevisionId:state.sceneSourceRevision});const saved=storeScene(document);downloadScene(document);latestSaved=null;$('#save-state').textContent='저장 완료';$('#save-state').classList.remove('changed');toast('설계 파일 저장 완료');return saved;}
 const payload=()=>({title:$('#project-name').value,parameters:params(),rates:rates(),study_id:state.study?.id||null,revision_id:state.revision?.id||null,site_report_id:state.site?.id||null,site_report_sha256:state.site?.evidence_sha256||null,site_evidence:siteEvidenceSnapshot(),project_id:state.project?.id||null,research_id:state.research_id||null,copilot_id:state.copilot_id||null,gis_state:parcelState(),telemetry:currentObservation(),environment_conditions:environmentState(),fem_input:femSnapshot()?.input||null,cfd_result_id:cfdSnapshot()?.id||null,mesh_solar_result_id:meshSolarSnapshot()?.id||null,render_job_id:renderSnapshot()?.id||null});
 const request=payload(),snapshot=JSON.stringify(request),generation=(saveDesign.generation||0)+1;saveDesign.generation=generation;
 const d=await api('/api/studio/designs',request);
 if(generation!==saveDesign.generation)return d;
 if(snapshot!==JSON.stringify(payload())){latestSaved=null;markChanged();toast('요청 시점의 설계 저장 완료 · 이후 변경 사항 저장 필요');return d;}
 latestSaved=d;$('#save-state').textContent='저장 완료';$('#save-state').classList.remove('changed');toast('설계·해석·렌더 연결 저장 완료');return d;
}
async function history(){
 if(state.capabilities===null)await connect();
 const local=sceneRecords();
 if(state.capabilities?.public_demo===true&&!sessionStorage.getItem('gyeop-api-key')){mountProjectLibrary({host:$('#history-list'),rows:local,onOpen:restore,onFile:downloadScene,error});return;}
 const responses=await Promise.allSettled([api('/api/studio/designs'),api('/api/studio/history')]);
 const designs=[...local,...(responses[0].status==='fulfilled'?responses[0].value:[])],studies=responses[1].status==='fulfilled'?responses[1].value:[];
 mountProjectLibrary({host:$('#history-list'),rows:designs,onOpen:restore,onFile:downloadScene,error});
 $('#history-list').insertAdjacentHTML('beforeend',`<details><summary>AI 탐색 기록 · ${studies.length}개</summary>${studies.map((s,i)=>`<button class="text-link" data-study="${i}">${esc(s.status)} / ${s.evaluations||'—'}회 / ${s.parameters?.layout||''}</button>`).join('')}</details>`);
 $$('[data-study]').forEach(b=>b.onclick=()=>restoreStudy(studies[+b.dataset.study]).catch(error));
 if(responses[0].status==='rejected')$('#history-list').insertAdjacentHTML('beforeend','<p class="subtle">서버 저장 목록 연결 실패</p>');
}
async function restoreStudy(study){
 const generation=(restore.generation||0)+1;restore.generation=generation;const editVersion=workspaceEditVersion;
 const input=()=>JSON.stringify({parameters:params(),parcel:parcelState(),title:$('#project-name').value,rates:rates(),environment:environmentState(),telemetry:currentObservation()});
 const captured=input(),d=await api('/api/studio/search/'+study.id);
 if(restore.generation!==generation||editVersion!==workspaceEditVersion||captured!==input())return;
 if(!d.result?.candidates?.length)throw Error('사용할 대안이 없는 작업입니다.');
 await restore({title:$('#project-name').value,parameters:d.result.candidates[0].parameters,study_id:d.id,rates:rates(),gis_state:parcelState(),environment_conditions:environmentState(),telemetry:currentObservation()});
}
async function restore(d,{isCurrent=()=>true}={}){
 if(d?.kind==='editable-scene')return restoreScene(d,{isCurrent});
 const generation=(restore.generation||0)+1;restore.generation=generation;
 const editVersion=workspaceEditVersion,current=()=>isCurrent()&&restore.generation===generation&&editVersion===workspaceEditVersion;const notices=[];
 const workspace=()=>JSON.stringify({title:$('#project-name').value,rates:rates(),environment:environmentState(),observation:['op-temp','op-rh','op-surface'].map(id=>$('#'+id).value)});
 if(!d.parameters||!['two','eight'].includes(d.parameters.layout))throw Error('설계 JSON 형식이 아닙니다.');
 const openingState=()=>JSON.stringify({parameters:params(),parcel:parcelState(),workspace:workspace()}),opening=openingState();
 const validated=await api('/api/spatial/parameters',d.parameters);if(!current()||opening!==openingState())return;
 window.dispatchEvent(new Event('cancel-research'));
 const layoutWork=setLayout(validated.parameters.layout),layoutSnapshot=openingState();await layoutWork;if(!current()||layoutSnapshot!==openingState())return;
 setParams(validated.parameters,{restoreDraft:true});$('#project-name').value=d.title||'불러온 설계';
 state.last_telemetry=d.telemetry||null;state.telemetry_context=JSON.stringify({name:$('#project-name').value,layout:params().layout,latitude:params().latitude,longitude:params().longitude});restoreEnvironment(d.environment_conditions);
 if(d.telemetry){for(const [key,id] of [['indoor_c','op-temp'],['indoor_rh','op-rh'],['surface_c','op-surface']])$('#'+id).value=d.telemetry[key];}
 else $('#op-result').innerHTML='';
 state.research_id=d.research_id||null;
 restoreRates($$('[data-rate]'),d.rates||{});
 const snapshot=JSON.stringify(params());let parcelSnapshot=JSON.stringify(parcelState());
 const workspaceSnapshot=workspace();
 const unchanged=()=>current()&&snapshot===JSON.stringify(params())&&parcelSnapshot===JSON.stringify(parcelState())&&workspaceSnapshot===workspace();
 await Promise.all([restoreFEM(null),restoreCFD(null),restoreMeshSolar(null),restoreRender(null)]);if(!unchanged())return;
 $('#phase-status').textContent='저장 설계 불러오는 중';
 if(d.revision_id){
  await ensureViewer();
  let loadingRevision=false;
  try{
   const revision=await api('/api/studio/revisions/'+d.revision_id+'/result.json');if(!unchanged())return;
   if(revision.status!=='succeeded')throw Error('완료되지 않은 모델 기록');
   await api('/api/studio/cost',{parameters:validated.parameters,rates:rates(),revision_id:d.revision_id});if(!unchanged())return;
   state.revision=revision;renderRevision(revision);loadingRevision=true;await loadRevision(revision);if(!unchanged())return;
  }catch(e){
   if(!unchanged())return;
   if(loadingRevision){await setLayout(validated.parameters.layout);if(!unchanged())return;setParams(validated.parameters);}
   state.revision=null;$('#revision-output').innerHTML='';$('#blender-job').textContent='현재 조건과 모델 기록 불일치 또는 파일 없음 · 모델 재생성 필요';
   notices.push('모델 재생성 필요');log('저장 조건 복원 · 기존 모델 미연결: '+(e.message||e));
  }
 }
 const [site,study,project]=await Promise.all([
  d.site_report_id?api('/api/studio/site-reports/'+d.site_report_id).catch(()=>null):null,
  d.study_id?api('/api/studio/search/'+d.study_id).catch(()=>null):null,
  d.project_id?api('/api/projects/'+d.project_id).catch(()=>null):null]);
 if(!unchanged())return;
 state.site=site&&(!d.site_report_sha256||d.site_report_sha256===site.evidence_sha256)&&Math.abs(site.latitude-params().latitude)<1e-6&&Math.abs(site.longitude-params().longitude)<1e-6?site:null;if(d.site_report_id&&!state.site)notices.push('부지 보고서 미복원 · 대상지·원본 확인 필요');state.study=study;state.project=project;state.copilot_id=d.copilot_id||null;
 try{const restored=await restoreSiteEvidence(d.site_evidence||null,{isCurrent:unchanged});if(restored===false)notices.push('부지 통계 복원 취소 · 재확인 필요');}catch(e){notices.push('부지 통계 미복원');log(e.message);}if(!unchanged())return;
 const parcelWork=restoreParcel(d.gis_state);parcelSnapshot=JSON.stringify(parcelState());await parcelWork;if(!unchanged())return;
 window.dispatchEvent(new CustomEvent('restore-research',{detail:d.research_id||null}));await evaluate();if(!unchanged())return;
 const connections=[['구조 해석',d.fem_input,restoreFEM],['유동 해석',d.cfd_result_id,restoreCFD],['창면 일사',d.mesh_solar_result_id,restoreMeshSolar],['렌더',d.render_job_id,restoreRender]].filter(([,value])=>value);
 if(connections.length)$('#phase-status').textContent='연결 결과 불러오는 중';
 const restored=await Promise.allSettled(connections.map(([,value,run])=>run(value,{isCurrent:unchanged})));if(!unchanged())return;
 restored.forEach((item,i)=>{if(item.status==='rejected'||item.value===false){const label=connections[i][0];notices.push(label+' 미복원');log(label+' 복원 제외: '+(item.status==='rejected'?(item.reason.message||item.reason):'입력 변경'));}});
 $('#header-project').textContent=$('#project-name').value;stage('design');
 if(notices.length){latestSaved=null;markChanged();$('#phase-status').textContent='일부 결과 확인 필요';}
 else{latestSaved=d;$('#save-state').textContent=d.id?'저장 설계':'불러온 설계';$('#save-state').classList.remove('changed');$('#phase-status').textContent='불러오기 완료';}
 toast('설계 불러오기 완료'+(notices.length?' · '+notices.join(' · '):connections.length?' · 해석·렌더 연결':' · 편집 가능'));
 return notices.length===0;
}
async function geography(){const p=params(),snapshot=JSON.stringify(parcelState());const r=await api(isVisitor()?'/api/public/sites/report':'/api/studio/site-report',p);const parcel=await checkParcel(p);if(JSON.stringify(p)!==JSON.stringify(params())||snapshot!==JSON.stringify(parcelState()))throw Error('조건 변경 · 부지 분석 재실행 필요');state.site=r;$('#site-result').innerHTML=`<p class="result-note">${parcel?.fits?'외곽·이격거리 수용':'현재 경계에 외곽 수용 불가'}<br>${r.dem.status==='available'?`고도 ${r.dem.elevation_m} m · 주변 경사 ${r.dem.regional_slope_deg}°`:r.dem.status==='demo_not_requested'?'데모 · DEM 조회 생략':'DEM 자료 미수신'}<br>동지 남중고도 ${r.winter_noon_altitude}°</p><button class="text-link" id="site-report-open">부지 분석 보고서 열기 ↗</button>`;bind('#site-report-open',()=>showReport(true));return r}
async function operation(){
 const p=params(),projectName=$('#project-name').value;
 const context=()=>JSON.stringify({name:$('#project-name').value,layout:params().layout,latitude:params().latitude,longitude:params().longitude});
 const captured=context(),reading={sensor_id:'joint-manual',measured_at:new Date().toISOString(),indoor_c:+$('#op-temp').value,indoor_rh:+$('#op-rh').value,surface_c:+$('#op-surface').value,source:'manual'};
 if(state.capabilities===null)await connect();
 let project=state.project;
 if(project&&(!project.input||['layout','latitude','longitude'].some(k=>project.input[k]!==p[k])))project=null;
 if(!isVisitor()&&!project)project=await api('/api/projects',{name:projectName,layout:p.layout,latitude:p.latitude,longitude:p.longitude,source:'manual'});
 if(captured!==context()){toast('부지 변경 · 측정값 저장 중단');return;}
 state.project=project;
 const r=isVisitor()?await publicOperations.record(reading,captured):await api(`/api/projects/${project.id}/telemetry`,reading);
 if(captured!==context()){toast('이전 부지의 측정값 저장 완료 · 현재 부지에 미반영');return r;}
 if(!r.reading)throw Error('저장된 측정값 응답 누락 · 운영 기록 확인 필요');
 state.last_telemetry={indoor_c:r.reading.indoor_c,indoor_rh:r.reading.indoor_rh,surface_c:r.reading.surface_c};state.telemetry_context=captured;window.dispatchEvent(new CustomEvent('observation-recorded',{detail:{reading:r.reading,assessment:r.assessment,context:captured}}));
 const same=[['indoor_c','op-temp'],['indoor_rh','op-rh'],['surface_c','op-surface']].every(([key,id])=>state.last_telemetry[key]===+$('#'+id).value);
 const a=r.assessment,note=same?'측정값 저장 완료':'요청 시점 측정값 저장 완료 · 현재 입력 변경으로 재검토 필요';
 $('#op-result').innerHTML=`<div class="risk-number">${a.margin_c}<small> ℃</small></div><div class="op-status">표면온도 − 이슬점 ${a.dewpoint_c}℃</div><p class="body-copy">${a.advice.map(esc).join('<br>')}</p><p class="subtle">${note}</p>`;
 viewer?.highlight('joints');markChanged();log(note);if(!same)toast(note);return r;
}
async function showReport(siteOnly=false){return previewReport(siteOnly?'analysis':'combined')}

// The screen stays sparse; geography, costing and methods open when needed.
$('.weather-stamp').insertAdjacentHTML('beforebegin','<details class="site-details"><summary>위치·지리 정보</summary><div class="input-pair"><label>위도<input id="latitude" type="number" min="33" max="39" step=".00001" value="36.4"></label><label>경도<input id="longitude" type="number" min="124" max="132" step=".00001" value="127.4"></label></div><button class="secondary" id="site-analyze">부지 보고서 생성 <span>↗</span></button><div id="site-result"></div></details>');
$('#study-report').insertAdjacentHTML('beforebegin','<div class="section-caption" style="margin-top:30px">최종 평가 · 비용</div><div id="cost-result"></div><details><summary>예산 단가 조정</summary><p class="subtle">가정 단가 · 제조사 단가 입력 후 재계산 가능</p>'+Object.entries({module_m2:['본체 / 원·m²',1250000],exterior_frame_piece:['외곽 골조 / 원·개',140000],shade_m2:['곡면 차양 / 원·m²',240000],roof_m2:['상부 차양 / 원·m²',160000],erv_set:['열회수 설비 / 원·식',3200000],design_pct:['설계비 / %',5],contingency_pct:['예비비 / %',10]}).map(([k,[l,v]])=>`<label>${l}<input type="number" min="0" data-rate="${k}" value="${v}"></label>`).join('')+modelRatesMarkup()+'<button class="secondary" id="recalculate-cost">예산 다시 계산 ↗</button></details>');
$('#refresh-history').insertAdjacentHTML('afterend','<label class="text-link" style="margin-top:20px">설계 JSON 불러오기<input id="import-design" type="file" accept=".json" style="font-size:10px"></label><details><summary>서비스 연결</summary><label for="access-key">접근 키</label><input id="access-key" type="password" autocomplete="off"><button type="button" class="text-link" id="set-key">연결</button></details>');
initResearch();
$('#layer-list').innerHTML=Object.entries(layers).map(([k,v])=>`<label>${v}<input type="checkbox" data-layer="${k}" checked></label>`).join('');
async function nextDesignStage(button){
 const editVersion=workspaceEditVersion,originStage=document.body.dataset.stage;
 const current=()=>editVersion===workspaceEditVersion&&originStage===document.body.dataset.stage;
 const snapshot=()=>JSON.stringify({parameters:params(),parcel:parcelState(),environment:environmentState(),site_id:state.site?.id,site_sha256:state.site?.evidence_sha256});
 button.disabled=true;
 try{
  if(!state.site)await geography();
  if(!current()||!state.site)return false;
  const captured=snapshot(),result=await analyseEnvironment();
  if(!result||!current()||captured!==snapshot()||state.environment!==result){toast('조건 변경 · 현재 부지·환경 분석 재실행 필요');return false;}
  stage(button.dataset.next);toast('부지·환경 분석 완료 · 설계 조건 조정 가능');return true;
 }catch(e){error(e);return false;}finally{button.disabled=false;}
}
$$('.stage-nav [data-stage]').forEach(b=>b.onclick=()=>stage(b.dataset.stage));$$('[data-next]').forEach(b=>b.onclick=()=>nextDesignStage(b));$$('[data-layout]').forEach(b=>b.onclick=()=>setLayout(b.dataset.layout).catch(error));$$('[data-design-tab]').forEach(b=>b.onclick=()=>{$('#dock-content').classList.remove('results-ready');$$('[data-design-tab]').forEach(x=>x.classList.toggle('active',x===b));$('#parameters').classList.toggle('hidden',b.dataset.designTab!=='parameters');$('#assistant').classList.toggle('hidden',b.dataset.designTab!=='assistant');$('#knowledge').classList.toggle('hidden',b.dataset.designTab!=='knowledge');$('#spatial').classList.toggle('hidden',b.dataset.designTab!=='spatial')});
$$('[data-goal]').forEach(b=>b.onclick=()=>{invalidate();state.goal=b.dataset.goal;$('#design-prompt').value={cooling:'여름 과열 억제, 차양 돌출 1.1m',winter:'겨울 일사 확보, 차양 돌출 0.7m',material:'자재 절약, 차양 돌출 0.65m'}[b.dataset.goal];$$('[data-goal]').forEach(x=>x.classList.toggle('active',x===b))});
$$('#parameters input[type=range]').forEach(x=>x.oninput=()=>{invalidate();values()});$$('#site-width,#site-depth,#setback,#latitude,#longitude,#occupants,#wall-u,#shgc,#obstruction,#budget,#wind-speed,#wind-from').forEach(x=>x.onchange=()=>{invalidate();state.site=null;$('#site-result').innerHTML=''});
$$('[data-camera]').forEach(b=>b.onclick=()=>{viewer?.view(b.dataset.camera);$$('[data-camera]').forEach(x=>x.classList.toggle('active',x===b))});$$('[data-layer]').forEach(x=>x.onchange=()=>viewer?.toggleLayer(x.dataset.layer,x.checked));
$('#explode').onclick=()=>{if(viewer){viewer.exploded=!viewer.exploded;$('#explode').classList.toggle('active',viewer.exploded)}};$('#section').onclick=()=>{if(viewer){viewer.section(!viewer.clipped);$('#section').classList.toggle('active',viewer.clipped)}};$('#layers-toggle').onclick=()=>$('#layers').classList.toggle('hidden');
$('#trace-toggle').onclick=()=>$('#trace-panel').classList.toggle('hidden');$('#trace-close').onclick=()=>$('#trace-panel').classList.add('hidden');
bind('#evaluate',evaluate);bind('#search-ai',search);bind('#send-blender',blender);bind('#save-design',saveDesign);bind('#site-analyze',geography);bind('#recalculate-cost',cost);bind('#op-check',operation);bind('#refresh-history',history);bind('#study-report',()=>showReport());bind('#method-toggle',()=>showReport());
bind('#capture',async()=>{const image=await captureCurrentViewer({state,params,ensureViewer,getViewer:()=>viewer});const a=document.createElement('a');a.href=image;a.download=`gyeop-${state.layout}.png`;a.click()});
bind('#set-key',async()=>{await connectAccessKey($('#access-key').value);$('#access-key').value='';toast('연결 완료');return connect()});$('#import-design').onchange=async e=>{try{const f=e.target.files[0];if(f.size>1000000)throw Error('설계 JSON은 1 MB 이하만 가능합니다.');await restore(JSON.parse(await f.text()))}catch(e){error(e)}};
bind('#tour',async()=>{stage('design');$('[data-design-tab="spatial"]').click();$('#spatial-prompt').value='중정을 중심으로 교실과 통로 배치. 상층 일부를 테라스로 구성.';$('#spatial-prompt').focus();});
async function connect(){const r=await api('/api/studio/status');state.capabilities=r.capabilities||{public_demo:false};window.dispatchEvent(new CustomEvent('service-capabilities',{detail:state.capabilities}));$('#blender-status').textContent=r.capabilities?.render==='browser-webgl'?'웹 편집':r.blender.connected?'Blender 연결':'Blender 생성 대기';$('#blender-status').classList.toggle('connected',r.blender.connected);$('#model-card').innerHTML=r.model?`ExtraTrees · ${number(r.model.samples)}개 합성 설계<br>학습 ${number(r.model.train_samples)} / 검증 ${r.model.test_samples}<br>검증 MAE: 전력 ${number(r.model.mae[0],1)} kWh, 겨울 일사 ${number(r.model.mae[3],1)}%p<br>여름 차폐 검증 MAE ${number(r.model.mae[2],1)}%p<br>추천 후보별 물리 재계산<br>현장 보정 전 · EnergyPlus 미사용<br>자료 조사: Claude 연동 · 목적 입력: 키워드 구분`:'학습 모델 없음';return r}
let viewerInit=null;
async function ensureViewer(){if(viewer)return syncGeometry();if(viewerInit)return viewerInit;viewerInit=(async()=>{try{catalog=await (await fetch('/static/models/catalog.json')).json();viewer=new ModelViewer($('#viewport'),part=>{const el=$('#part-inspector');el.classList.toggle('hidden',!part);if(part){const source=part.source_name||part.name;const d=catalog.layouts[state.layout].parts.find(x=>x.name===source);el.innerHTML=`<b>${esc(layers[part.studio_layer]||'모델 부재')}</b><p>${esc(part.component_id?part.component_id.slice(0,8):source)}</p><small>${d?d.dimensions.map(v=>number(v,2)).join(' × ')+' m':(part.world_dimensions||[]).map(v=>number(v,3)).join(' × ')+' m / 외곽 치수'}</small>${part.assumed_specification?'<p>'+esc(part.assumed_specification)+'</p>':''}`}});viewer.finishContract=await loadFinishContract();geometryLoader=new GeometryLoader(viewer,params,geometryStatus);await syncGeometry();}catch(e){$('#model-loading').textContent='3D 로딩 실패: '+e.message;error(e);throw e;}})();try{return await viewerInit}finally{viewerInit=null}}
async function init(){mountServiceConnection({onReconnect:connect});try{await connect()}catch(e){error(e)}}

mountWorkspace({state,stage,params,generateModel:blender,restoreDesign:restore,restoreScene,getEnvironment:environmentState,getSiteEvidence:siteEvidenceSnapshot,getObservation:currentObservation,setLayout,ensureViewer,syncGeometry,loadRevision,getViewer:()=>viewer,setParams,metrics,pareto,evaluate,bind,api,rates,invalidate,log,toast,error,download,clearRevision:()=>{state.revision=null;state.cost=null;state.site=null;state.copilot_id=null;latestSaved=null;$("#revision-output").innerHTML="";$("#cost-result").innerHTML="";$("#blender-job").innerHTML="";}});
function linkedResultsChanged(){
 if(!latestSaved)return;
 const ordered=v=>Array.isArray(v)?v.map(ordered):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,ordered(v[k])])):v;
 const sameFEM=JSON.stringify(ordered(latestSaved.fem_input||null))===JSON.stringify(ordered(femSnapshot()?.input||null));
 if((latestSaved.cfd_result_id||null)!==(cfdSnapshot()?.id||null)||(latestSaved.mesh_solar_result_id||null)!==(meshSolarSnapshot()?.id||null)||(latestSaved.render_job_id||null)!==(renderSnapshot()?.id||null)||!sameFEM)markChanged();
}
for(const event of ['design-evaluated','render-completed'])window.addEventListener(event,linkedResultsChanged);
for(const event of ['input','change'])document.addEventListener(event,e=>{if(e.isTrusted!==false)workspaceEditVersion++;if(latestSaved&&e.target.closest?.('#fem-form,#cfd-form,#mesh-solar-grid,.render-settings'))markChanged();});
document.addEventListener('click',e=>{if(e.isTrusted!==false&&e.target.closest?.('.simulation-inputs button,#env-load-apply,#render-use-view,#render-export-run,#research-run,#apply-evidence'))workspaceEditVersion++;});
publicOperations=mountPublicOperations({api,getContext:()=>JSON.stringify({name:$('#project-name').value,layout:params().layout,latitude:params().latitude,longitude:params().longitude}),isPublic:isVisitor,error});
init().then(()=>{if(!state.metrics&&!latestSaved&&!$('#save-state').classList.contains('changed')){emptyMetrics();$('#phase-status').textContent='입력 대기';$('#save-state').textContent='새 설계';$('#save-state').classList.remove('changed')}});

function initResearch(){
 $('.weather-stamp').insertAdjacentHTML('beforebegin',`<details><summary>인원·모듈 성능·예산</summary><label>교실당 재실 인원<input id="occupants" type="number" min="10" max="60" value="30"></label><div class="input-pair"><label>외벽 U / W·m⁻²K⁻¹<input id="wall-u" type="number" min=".15" max="1.2" step=".01" value=".4"></label><label>창 SHGC<input id="shgc" type="number" min=".2" max=".7" step=".01" value=".45"></label></div><label>주변 차폐 고도각 / °<input id="obstruction" type="number" min="0" max="45" value="0"></label><label>예산 상한 / 만원<input id="budget" type="number" min="0" placeholder="미입력 시 제한 없음"></label><div class="input-pair"><label>참고 풍속 / m·s⁻¹<input id="wind-speed" type="number" min="0" max="60" value="3"></label><label>불어오는 방향 / °<input id="wind-from" type="number" min="0" max="359" value="180"></label></div><p class="subtle">차폐는 균일 수평선 근사, 바람은 입력 참고값입니다. 예산 제약은 기본 단가를 사용합니다.</p></details>`);
 $('.tab-line').insertAdjacentHTML('beforeend','<button data-design-tab="knowledge">자료 조사</button>');
 $('#assistant').insertAdjacentHTML('afterend',`<div id="knowledge" class="hidden"><div class="small-label" id="claude-state">CLAUDE / 연결 확인</div><textarea id="research-query" rows="4" placeholder="예: 교실 결로 사례·차양 사양·재실 인원 조사"></textarea><label class="research-check"><span>웹 근거 검색</span><input id="research-web" type="checkbox" checked></label><details><summary>문서 추가 · PDF / DOCX / TXT</summary><input id="research-upload" type="file" accept=".pdf,.docx,.txt,.md"><p class="subtle">파일당 600 KB · 최대 3개<br>선택 문서는 조사 실행 시 Anthropic에 전송됩니다.</p><div id="research-docs"></div></details><button class="primary" id="research-run">자료 조사 시작 <span>↗</span></button><div id="research-progress"></div><div id="research-output"></div></div>`);
 let selectedDocs=[],job,researchGeneration=0;
 const researchInputs=()=>JSON.stringify({query:$('#research-query').value,document_ids:selectedDocs,search_web:$('#research-web').checked,parameters:params()});
 window.addEventListener('cancel-research',()=>{researchGeneration++;job=null;$('#research-output').innerHTML='';$('#research-progress').innerHTML='';});
 const names={occupants_per_classroom:'교실당 인원',wall_u:'외벽 U값',window_shgc:'창 SHGC',obstruction_altitude_deg:'주변 차폐 고도각',budget_krw:'예산 상한 / 원',wind_speed_m_s:'풍속',wind_from_deg:'풍향',erv_efficiency:'열회수 효율',azimuth_deg:'방위각',projection_m:'차양 돌출',drop_m:'차양 낙차',site_width_m:'부지 가로',site_depth_m:'부지 세로',setback_m:'이격거리'};
 const refresh=async()=>{const docs=await api('/api/knowledge/documents',undefined,{mode:state.capabilities?.public_demo===true&&!sessionStorage.getItem('gyeop-api-key')?'demo':sessionStorage.getItem('gyeop-mode')||'demo'});$('#research-docs').innerHTML=docs.map(d=>`<label class="research-check"><span>${esc(d.title)}</span><input type="checkbox" data-document="${d.id}" ${selectedDocs.includes(d.id)?'checked':''}></label>`).join('');$$('[data-document]').forEach(x=>x.onchange=()=>{selectedDocs=$$('[data-document]:checked').map(x=>x.dataset.document);if(selectedDocs.length>3){x.checked=false;selectedDocs=selectedDocs.filter(id=>id!==x.dataset.document);toast('문서는 최대 3개까지 선택할 수 있습니다.')}})};
 $('#research-upload').onchange=async e=>{try{const file=e.target.files[0];if(!file)return;if(file.size>600000)throw Error('600 KB 이하의 문서를 선택하세요.');const base64=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file)});const d=await api('/api/knowledge/documents',{filename:file.name,data_base64:base64});if(selectedDocs.length<3)selectedDocs.push(d.id);await refresh();toast('문서 추가 완료 · 자료 조사 실행 가능')}catch(e){error(e)}};
 const renderResearch=data=>{job=data;const r=job.result;$('#research-progress').innerHTML=`<p class="result-note">${esc(r.model)} · 출처 ${r.sources.length}개<br>검토할 조건 ${r.proposals.length}개</p>`;$('#research-output').innerHTML='<details><summary>조사 내용과 출처</summary>'+r.blocks.map(b=>`<div class="research-answer">${researchText(b.text)}${b.citations.map(c=>c.url?` <a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">[${esc(c.title)}]</a>`:` <span class="subtle">[${esc(c.title)}${c.page?' p.'+c.page:''}]</span>`).join('')}</div>`).join('')+'</details>'+`<details open><summary>반영 대상 조건</summary>${r.proposals.map((c,i)=>`<label class="condition-proposal"><input type="checkbox" data-proposal="${i}"><span><b>${esc(names[c.field]||c.field)} → ${number(c.value,3)}</b><small>“${esc(c.quote)}”</small><small>${esc(c.reason)}</small></span></label>`).join('')||'<p class="subtle">명시적 수치 없음 · 자료 검토 후 직접 조정</p>'}${r.proposals.length?'<button class="secondary" id="apply-evidence">선택한 조건 반영 →</button>':''}</details>`;if(r.proposals.length)bind('#apply-evidence',async()=>{const selected=$$('[data-proposal]:checked').map(x=>+x.dataset.proposal);if(!selected.length)throw Error('반영할 조건을 선택하세요.');const researchId=job.id,parameters=params(),snapshot=JSON.stringify({parameters,parcel:parcelState()});const applied=await api('/api/knowledge/research/'+researchId+'/apply',{parameters,selected});if(job.id!==researchId||snapshot!==JSON.stringify({parameters:params(),parcel:parcelState()})){toast('조건 변경 · 근거 반영 재확인 필요');return;}invalidate();setParams(applied.parameters);state.research_id=researchId;toast('선택 조건 반영 완료 · 대안 재탐색 필요');log('근거 확인 조건 '+selected.length+'개 반영 · 이전 평가 무효화')});$('#claude-state').textContent=r.demo?'데모 · 샘플 자료':'Claude · 실제 응답';};
 window.addEventListener('restore-research',async e=>{
  const generation=++researchGeneration,captured=researchInputs();job=null;$('#research-output').innerHTML='';$('#research-progress').innerHTML='';
  if(!e.detail){selectedDocs=[];$('#research-query').value='';$$('[data-document]').forEach(x=>x.checked=false);return;}
  try{const saved=await api('/api/knowledge/research/'+e.detail);
   if(generation!==researchGeneration||e.detail!==state.research_id||captured!==researchInputs())return;
   $('#research-query').value=saved.result.query;selectedDocs=saved.result.document_ids||[];$('#research-web').checked=saved.result.search_web??Boolean(saved.result.web_results?.length);
   renderResearch(saved);await refresh();
  }catch(err){if(generation===researchGeneration&&e.detail===state.research_id&&captured===researchInputs())error(err);}
 });
 bind('#research-run',async()=>{
  const p=params(),query=$('#research-query').value;if(!query.trim())throw Error('찾을 자료나 분석할 내용을 입력하세요.');
  const generation=++researchGeneration,captured=researchInputs();job=null;$('#research-progress').innerHTML='<div class="search-stage">자료 조사 중 · 출처 확인 및 설계 조건 추출</div>';$('#research-output').innerHTML='';
  try{const queued=await api('/api/knowledge/research',{query,parameters:p,document_ids:[...selectedDocs],search_web:$('#research-web').checked});const completed=await poll('/api/knowledge/research/'+queued.id,300000);
   if(generation!==researchGeneration)return;if(captured!==researchInputs()){$('#research-progress').textContent='이전 조건의 조사 완료 · 현재 요청으로 재실행 필요';return;}
   state.research_id=completed.id;renderResearch(completed);markChanged();
  }catch(err){if(generation!==researchGeneration)return;$('#research-progress').innerHTML='';if(captured===researchInputs())throw err;}
 });
 api('/api/knowledge/status',undefined,{mode:state.capabilities?.public_demo===true&&!sessionStorage.getItem('gyeop-api-key')?'demo':sessionStorage.getItem('gyeop-mode')||'demo'}).then(r=>{$('#claude-state').textContent=(sessionStorage.getItem('gyeop-mode')||'demo')==='demo'?'데모 · 샘플 자료':r.configured?`CLAUDE / ${r.verified_at?'연결 확인':'키 설정됨'}`:'CLAUDE / API 키 필요';return refresh()}).catch(error);
}

$('#design-prompt').addEventListener('input',()=>window.dispatchEvent(new Event('design-draft-changed')));

function geometryStatus(d){
 const overlay=$('#model-loading');overlay.classList.toggle('hidden',d.status==='ready');
 if(d.status==='loading')overlay.textContent='형식 모델 불러오는 중';
 if(d.status==='failed')overlay.textContent='모델 로딩 실패 · 다시 불러오기 필요';
 if(d.status==='ready'){$('#model-source').textContent=`BLENDER / ${number(d.count)}개 부재${d.revision?' · 생성 모델':''}`;if(!d.reused){$('#explode').classList.remove('active');$('#section').classList.remove('active');$$('#layer-list input').forEach(x=>x.checked=true);}}
 window.dispatchEvent(new CustomEvent('geometry-status',{detail:d}));
}
function syncGeometry(force=false){if(state.spatialPlan&&viewer){if(geometryLoader?.pending)geometryLoader.cancel();if(viewer.root?.userData.geometry_mode!=='spatial')installSpatialGeometry(viewer,state.spatialPlan,params(),parcelState()||{});const placement=parcelState()||{};viewer.root.position.set(placement.east_m??0,0,-(placement.north_m??0));viewer.root.userData.gcl_parcel_context=placement;viewer.apply(params());return Promise.resolve(viewer.parts.length);}if(!geometryLoader)return Promise.resolve();modelReady=geometryLoader.sync(null,force);return modelReady;}
async function loadRevision(d){if(!viewer)await ensureViewer();modelReady=geometryLoader.sync(d);return modelReady;}

async function restoreScene(value,{isCurrent=()=>true}={}){
 const row=parseSceneDocument(value),generation=(restore.generation||0)+1;restore.generation=generation;
 let captured=workspaceEditVersion;const current=()=>isCurrent()&&generation===restore.generation&&captured===workspaceEditVersion;
 // Validate legacy numeric inputs without transmitting the new geometry to a solver.
 const {parameters:response}=await api('/api/spatial/parameters',row.parameters);if(!current())return false;
 let source=null;if(row.source_revision_id){source=await api('/api/studio/blender/'+row.source_revision_id);if(!current())return false;if(source.status!=='succeeded')throw Error('원본 모델 복원 실패');}
 if(row.plan){const applied=await currentSpatialWorkspace().apply(row.plan,row.title,{parameters:response,isCurrent:current});if(!applied)return false;captured=workspaceEditVersion;}
 else{await setLayout(response.layout);if(!current())return false;setParams(response);await ensureViewer();if(!current())return false;if(source){await loadRevision(source);if(!current())return false;}}
 if(!current())return false;
 if(row.direct_edits.length){currentEditor().restore(row.direct_edits);captured=workspaceEditVersion;}
 state.sceneSourceRevision=row.source_revision_id;$('#project-name').value=row.title;$('#header-project').textContent=row.title;
 await restoreParcel(row.gis_state);if(!current())return false;
 stage('design');if(row.plan)$('[data-design-tab="spatial"]').click();$('#save-state').textContent='저장 설계';$('#save-state').classList.remove('changed');toast('설계 불러오기 완료');return true;
}
window.addEventListener('model-direct-edit',event=>{
 const had=state.directEdits?.length;state.directEdits=event.detail?.patches??[];
 if(!had&&state.directEdits?.length)state.sceneSourceRevision=state.revision?.id??null;
 if(event.detail?.reason==='root-reset')return;workspaceEditVersion++;invalidate();
});
window.addEventListener('spatial-plan-changed',()=>{state.directEdits=[];state.sceneSourceRevision=null;workspaceEditVersion++;});
