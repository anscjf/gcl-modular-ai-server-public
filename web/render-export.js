const $=s=>document.querySelector(s);
let context,result=null,key=null,previewUrl=null,savedView=null,generation=0,restoreKey=null,settingRestore=false;
let jobControls=null,actionBusy=false;
let browserRenderer=null,browserBusy=false;
const browserMode=()=>context?.state.capabilities?.render==='browser-webgl';
const jobUUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
function settings(){const camera=$('#render-camera').value;return{camera,lighting:$('#render-lighting').value==='daylight'?'day':$('#render-lighting').value,skin_finish:$('#render-finish').value,resolution:+$('#render-resolution').value,...(camera==='current'?{view:savedView}: {})};}
function currentKey(){if(!context)return null;return JSON.stringify({parameters:context.params(),revision_id:context.state.revision?.id||null,...settings()});}
export function currentRenderImageSnapshot(){
 if(!result||currentKey()!==key)return null;
 if(result.engine==='browser-webgl'){
  try{if(!browserRenderer||result.browser_key!==browserRenderer.browserRenderKey(context,settings().resolution))return null;}catch{return null;}
  return {engine:'browser-webgl',source_fingerprint:result.source_fingerprint,width_px:result.width_px,height_px:result.height_px,server_verified:false};
 }
 return {engine:'blender-cycles',id:result.id,revision_id:result.revision_id,input_fingerprint:result.input_fingerprint};
}
export function renderSnapshot(){const snapshot=currentRenderImageSnapshot();if(snapshot?.engine!=='blender-cycles')return null;const {engine,...server}=snapshot;return server;}
const ordered=v=>Array.isArray(v)?v.map(ordered):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,ordered(v[k])])):v;
function clearPreview(){result=null;key=null;if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=null;$('#render-export-save').disabled=true;$('#render-export-figure').hidden=true;$('#render-export-image').src='';$('#render-export-info').textContent='';$('.render-export').classList.remove('render-export-stale');}
function restoreOptions(options,view=null){
 settingRestore=true;
 try{savedView=view?JSON.parse(JSON.stringify(view)):null;$('#render-camera').value=options.camera;$('#render-resolution').value=String(options.resolution);$('#render-lighting').value=options.lighting==='day'?'daylight':options.lighting;$('#render-finish').value=options.skin_finish;
  $('#render-view-state').textContent=savedView?`저장 시점 복원 · ${savedView.aspect.toFixed(2)}:1 · 현재 시점 사용 시 변경`:'웹에서 조정한 시점·화면 비율 저장';
  // Existing render-workspace listeners apply finish and lighting to the viewer.
  for(const id of ['render-lighting','render-finish'])$('#'+id).dispatchEvent(new Event('change'));
 }finally{settingRestore=false;}
}
function publish(value,captured,blob,message){result=value;key=captured;previewUrl=URL.createObjectURL(blob);$('#render-export-image').src=previewUrl;$('#render-export-figure').hidden=false;$('#render-export-save').disabled=false;$('#render-export-state').textContent=message;$('#render-export-info').textContent=value.engine==='browser-webgl'?`${value.width_px} × ${value.height_px} px · WebGL`:`${settings().resolution.toLocaleString()} px · 모델 ${result.revision_id.slice(0,8)} · Cycles`;$('#render-export-image').alt=value.engine==='browser-webgl'?'현재 웹 편집 모델의 기기 WebGL 렌더':'현재 설계 리비전의 Blender 렌더';window.dispatchEvent(new Event('render-completed'));}
async function imageBlob(value){const token=sessionStorage.getItem('gyeop-api-key'),response=await fetch(value.image_url,{headers:token?{'X-API-Key':token}:{},cache:'no-store'});if(!response.ok||!response.headers.get('content-type')?.includes('image/png'))throw Error('렌더 이미지 수신 실패');return response.blob();}
export function renderJobSnapshot(){return jobControls?.snapshot()??null;}
function mountJobControls(ctx,host){
 const panel=document.createElement('section');panel.className='render-job-panel';
 panel.innerHTML='<div class="render-job-heading"><strong>렌더 작업</strong><span id="render-job-state" role="status">접수 전</span></div><p id="render-job-description" class="subtle" hidden></p><div class="render-job-actions"><button id="render-job-refresh" class="secondary" disabled>상태 재조회</button><button id="render-job-cancel" class="secondary" disabled>렌더 중단</button><button id="render-job-use" class="secondary" disabled>완료 렌더 불러오기</button></div><details><summary>기존 렌더 조회</summary><label>작업 ID<input id="render-job-id" autocomplete="off" placeholder="렌더 작업 ID"></label><button id="render-job-resume" class="secondary">기록 조회</button></details>';
 host.append(panel);
 let active=null,watchVersion=0,watching=false,cancelling=false,cancelRequestedId=null,loadingResult=false,queryError=null,actionError=null;
 const running=()=>!!active&&['queued','running','cancelling'].includes(active.status);
 const sameDesign=()=>active?.result&&active.result.revision_id===ctx.state.revision?.id&&JSON.stringify(ordered(active.result.parameters))===JSON.stringify(ordered(ctx.params()));
 function refresh(){
  $('#render-job-refresh').disabled=!active||cancelling;$('#render-job-cancel').disabled=!running()||cancelling||active.status==='cancelling'||active.can_cancel!==true;
  $('#render-job-use').disabled=loadingResult||active?.status!=='succeeded'||!sameDesign();
  $('#render-job-resume').disabled=actionBusy;
  $('#render-export-run').disabled=actionBusy||running();
  if(!active)return;
  $('#render-job-description').hidden=false;
  const names={queued:'접수 대기',running:'Cycles 렌더 중',cancelling:'렌더 중단 중',cancelled:'중단 완료',succeeded:'렌더 완료',failed:'렌더 실패'};
  const started=active.started_at??active.created_at,elapsed=running()&&Number.isFinite(started)?` · ${Math.max(0,Math.floor(Date.now()/1000-started))}초`:'';
  $('#render-job-state').textContent=queryError?'상태 조회 중단':(names[active.status]||'상태 확인 필요')+elapsed;
  const req=active.request,labels={hero:'전체 투시',facade:'외피 상세',roof:'상부 구조',current:'저장한 웹 시점'};
  const same=req&&req.revision_id===ctx.state.revision?.id&&JSON.stringify(ordered(req.parameters))===JSON.stringify(ordered(ctx.params()));
  $('#render-job-description').textContent=[req?`${req.parameters?.layout==='eight'?'4+4동':'2동'} · ${labels[req.camera]||'구도 확인'} · ${req.resolution} px`:'요청 조건 확인 중',same?'현재 모델 조건':'이전 또는 다른 모델 조건 · 편집 결과에 자동 반영 없음',active.progress?.label||'',queryError||actionError||active.error||'',running()&&active.can_cancel===false&&active.status!=='cancelling'?'현재 서버의 작업 소유권 없음 · 상태 조회만 가능':''].filter(Boolean).join(' / ');
 }
 function update(row,job,request){
  active={...row,id:job.id||row.id||job.result_url?.split('/').at(-1),result_url:job.result_url||`/api/render/jobs/${job.id}`,request:row.request||request||active?.request};
  if(['succeeded','failed','cancelled'].includes(active.status))actionError=null;
  if((cancelling||cancelRequestedId===active.id)&&['queued','running'].includes(active.status))active.status='cancelling';
  if(active.id){$('#render-job-id').value=active.id;try{if(jobUUID.test(active.id))sessionStorage.setItem('gyeop-last-render-job',active.id);}catch{}}
  refresh();
 }
 async function observe(job,request=null){
  const ticket=++watchVersion;watching=true;queryError=null;actionError=null;const started=Date.now();update({status:job.status||'queued',can_cancel:null},job,request);
  try{for(;;){
   if(ticket!==watchVersion)return null;const row=await ctx.api(job.result_url);if(ticket!==watchVersion)return null;update(row,job,request);
   if(['succeeded','failed','cancelled'].includes(row.status))return row;
   if(Date.now()-started>670000)throw Error('렌더 상태 조회 시간 초과 · 작업 ID로 재조회 필요');
   await new Promise(resolve=>setTimeout(resolve,2000));
  }}catch(error){if(ticket!==watchVersion)return null;queryError=error.message;refresh();throw error;}
  finally{if(ticket===watchVersion){watching=false;refresh();}}
 }
 async function resume(id=$('#render-job-id').value.trim()){
  if(!jobUUID.test(id))throw Error('올바른 렌더 작업 ID 입력 필요');
  if(actionBusy&&active?.id!==id)throw Error('현재 렌더 접수·처리 종료 후 다른 기록 조회 가능');
  return observe({id,result_url:`/api/render/jobs/${id}`});
 }
 async function cancel(){
  if(!running()||active.can_cancel!==true||cancelling)return;const id=active.id,ticket=watchVersion;cancelling=true;refresh();
  try{const row=await ctx.api(`/api/render/jobs/${id}/cancel`,{});if(ticket!==watchVersion||active?.id!==id)return;queryError=null;actionError=null;if(['queued','running','cancelling'].includes(row.status))cancelRequestedId=id;update(row,active,active.request);}
  catch(error){if(ticket!==watchVersion)return;actionError='중단 요청 미확인 · '+error.message;throw error;}
  finally{cancelling=false;refresh();}
 }
 ctx.bind('#render-job-refresh',()=>resume(active.id),()=>!!active&&!cancelling);
 ctx.bind('#render-job-resume',()=>resume(),()=>!actionBusy);
 ctx.bind('#render-job-cancel',cancel,()=>running()&&!cancelling&&active.status!=='cancelling'&&active.can_cancel===true);
 ctx.bind('#render-job-use',async()=>{if(!sameDesign())throw Error('현재 설계와 렌더 모델 불일치');const id=active.id,ticket=watchVersion;loadingResult=true;refresh();try{await restoreRender(id,{isCurrent:()=>ticket===watchVersion&&active?.id===id});}finally{loadingResult=false;refresh();}},()=>!loadingResult&&active?.status==='succeeded'&&!!sameDesign());
 for(const event of ['design-values','design-invalidated','design-evaluated','render-completed'])window.addEventListener(event,refresh);
 try{const previous=sessionStorage.getItem('gyeop-last-render-job');if(jobUUID.test(previous)){$('#render-job-id').value=previous;$('#render-job-state').textContent='이전 작업 기록 · 조회 필요';}}catch{}
 return {observe,refresh,running,snapshot:()=>active?JSON.parse(JSON.stringify({...active,watching,query_error:queryError,action_error:actionError})):null};
}
export async function restoreRender(resultId,{isCurrent=()=>true}={}){
 if(!context)throw Error('렌더 작업 화면 준비 필요');
 if(!isCurrent())return false;
 const ticket=++generation;restoreKey=null;clearPreview();$('#render-export-state').textContent=resultId?'저장 렌더 확인 중':'생성 전';
 if(resultId===null||resultId===undefined){restoreOptions({camera:browserMode()?'current':'hero',lighting:'day',skin_finish:'original',resolution:1280});return true;}
 if(browserMode())throw Error('이 서버는 기기 WebGL 출력 사용 · 기존 Cycles 결과 복원 미지원');
 const initial=currentKey();restoreKey=initial;
 const current=()=>ticket===generation&&isCurrent()&&initial===currentKey();
 try{
  if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(resultId))throw Error('저장 렌더 식별자 확인 필요');
  if(!current())return false;
  const row=await context.api('/api/render/jobs/'+resultId);if(!current())return false;
  const value=row.result;if(row.status!=='succeeded'||value?.status!=='succeeded'||value.id!==resultId)throw Error('완료된 저장 렌더 없음');
  if(value.revision_id!==context.state.revision?.id||JSON.stringify(ordered(value.parameters))!==JSON.stringify(ordered(context.params())))throw Error('저장 렌더와 현재 설계·모델 조건 불일치');
  const options=value.options;if(!options||!['hero','facade','roof','current'].includes(options.camera)||!['day','studio','warm'].includes(options.lighting)||!['original','ivory','silver','graphite'].includes(options.skin_finish)||![1280,1920].includes(options.resolution))throw Error('저장 렌더 출력 설정 확인 필요');
  if(options.camera==='current'){
   const view=value.view;const vector=(v,max)=>Array.isArray(v)&&v.length===3&&v.every(x=>Number.isFinite(x)&&Math.abs(x)<=max);
   if(!view||!vector(view.position,500)||!vector(view.target,500)||!vector(view.up,2)||!Number.isFinite(view.aspect)||view.aspect<.5||view.aspect>3||!Number.isFinite(view.fov_deg)||view.fov_deg<10||view.fov_deg>100)throw Error('저장 카메라 시점 확인 필요');
  }else if(value.view!=null)throw Error('저장 구도와 카메라 시점 불일치');
  if(value.image_url!==`/api/render/jobs/${resultId}/image.png`)throw Error('저장 렌더 이미지 경로 불일치');
  const blob=await imageBlob(value);if(!current())return false;
  restoreOptions(options,value.view);restoreKey=null;publish(value,currentKey(),blob,'저장 렌더 복원 완료');return true;
 }catch(error){if(!current())return false;clearPreview();$('#render-export-state').textContent='저장 렌더 복원 실패 · 재확인 필요';throw error;
 }finally{if(ticket===generation){restoreKey=null;if(!result&&$('#render-export-state').textContent==='저장 렌더 확인 중')$('#render-export-state').textContent='복원 취소 · 현재 조건 유지';}}
}
export function mountRenderExport(ctx){
 context=ctx;savedView=null;const host=document.createElement('div');host.className='render-export';
 host.innerHTML=`<div class="render-export-options"><label>출력 구도<select id="render-camera"><option value="hero">전체 투시</option><option value="facade">외피 상세</option><option value="roof">상부 구조</option></select></label><label>이미지 크기<select id="render-resolution"><option value="1280">1,280 px</option><option value="1920">1,920 px</option></select></label><button id="render-export-run" class="primary">고화질 렌더 생성 <span>→</span></button></div><div class="render-export-caption"><span id="render-export-state" role="status">생성 전</span></div><details class="render-output-details"><summary>출력 설정</summary><p class="subtle">구도·조명 종류·외피 마감 반영. 미리보기의 조명 각도와 노출은 출력에 미반영.</p></details><figure id="render-export-figure" hidden><img id="render-export-image" alt="현재 설계 리비전의 Blender 렌더"><figcaption><span id="render-export-info"></span><button id="render-export-save" class="secondary" disabled>PNG 저장 ↓</button></figcaption></figure>`;
 $('.render-settings').append(host);
 jobControls=mountJobControls(ctx,host);
 const currentOption=document.createElement('option');currentOption.value='current';currentOption.textContent='저장한 웹 시점';$('#render-camera').append(currentOption);
 const viewTools=document.createElement('div');viewTools.className='render-view-tools';viewTools.innerHTML='<button id="render-use-view" class="secondary">현재 시점 사용</button><span id="render-view-state" role="status">웹에서 조정한 시점·화면 비율 저장</span>';host.prepend(viewTools);
 const browserTools=document.createElement('div');browserTools.className='browser-render-tools';browserTools.hidden=true;
 browserTools.innerHTML='<details><summary>출력 정보</summary><p class="subtle">현재 기기의 3D 화면·조명·마감으로 PNG 생성. 서버 Cycles·검증 PDF 자동 연결 제외.</p></details><button id="browser-render-cancel" class="secondary" disabled>이미지 생성 중단</button><button id="browser-render-manifest" class="secondary" disabled>출력 근거 JSON ↓</button>';host.append(browserTools);
 function configureProfile(){const browser=browserMode();browserTools.hidden=!browser;host.querySelector('.render-job-panel').hidden=browser;viewTools.hidden=browser;$('#render-camera').disabled=browser;
  if(browser){$('#render-camera').value='current';$('#render-export-state').textContent='기기 WebGL 출력 · 현재 화면 사용';$('#render-camera').querySelector?.('option[value="current"]')?.setAttribute('label','현재 웹 화면');}
  const details=host.querySelector('.render-output-details');if(details)details.hidden=browser;
 }
 window.addEventListener('service-capabilities',configureProfile);configureProfile();
 function invalidate(){
  if(settingRestore)return;
  if(restoreKey&&restoreKey!==currentKey()){generation++;restoreKey=null;$('#render-export-state').textContent='조건 변경 · 저장 렌더 복원 취소';}
  if(!result)return;
  // A completed image remains bound to every option and the exact revision.
  // Returning to those same values restores eligibility without another job.
  // Image loading/error belongs to render-presentation; do not change its src.
  const matches=!!currentRenderImageSnapshot(),wasStale=host.classList.contains('render-export-stale');
  $('#render-export-save').disabled=!matches||!previewUrl;
  $('#browser-render-manifest').disabled=!matches||result?.engine!=='browser-webgl';
  if(matches)host.classList.remove('render-export-stale');else host.classList.add('render-export-stale');
  if(!matches)$('#render-export-state').textContent='조건 변경 · 렌더 재생성 필요';
  else if(wasStale)$('#render-export-state').textContent='동일 조건 렌더 · 기존 이미지 사용 가능';
 }
 for(const id of ['render-camera','render-resolution','render-lighting','render-finish'])$('#'+id).addEventListener('change',invalidate);
 for(const id of ['render-quality','render-direction','render-elevation','render-exposure'])$('#'+id)?.addEventListener('input',invalidate);
 for(const name of ['design-values','design-invalidated','design-evaluated','model-direct-edit','spatial-plan-changed','geometry-status'])window.addEventListener(name,invalidate);
 ctx.bind('#render-use-view',async()=>{const ticket=++generation;restoreKey=null;const initial=JSON.stringify(ctx.params());await ctx.ensureViewer();if(ticket!==generation)return;if(initial!==JSON.stringify(ctx.params()))throw Error('설계 변경 · 시점 다시 저장 필요');const viewer=ctx.getViewer();if(viewer.layout!==ctx.params().layout||viewer.geometryNeedsRebuild(ctx.params()))throw Error('현재 형식 모델 로딩 후 시점 저장 가능');savedView=viewer.cameraSnapshot();$('#render-camera').value='current';$('#render-view-state').textContent=`시점 저장됨 · ${savedView.aspect.toFixed(2)}:1 · 다시 누르면 현재 시점으로 변경`;invalidate();});
 ctx.bind('#render-export-run',async()=>{
  if(!ctx.state.capabilities){const token=generation,before=currentKey(),status=await ctx.api('/api/studio/status');if(token!==generation||before!==currentKey())return false;if(!status.capabilities)throw Error('서버 실행 모드 확인 필요 · 연결 상태 재확인');ctx.state.capabilities=status.capabilities;configureProfile();}
  if(browserMode()){
   const ticket=++generation;restoreKey=null;actionBusy=true;browserBusy=true;clearPreview();jobControls.refresh();$('#browser-render-cancel').disabled=false;$('#browser-render-manifest').disabled=true;$('#render-export-state').textContent='기기에서 현재 모델 이미지 생성 중';
   const initial=JSON.stringify({parameters:ctx.params(),options:settings()});
   try{
    browserRenderer??=await import('./browser-render.js');
    const current=()=>ticket===generation&&initial===JSON.stringify({parameters:ctx.params(),options:settings()});
    if(!current())return false;
    const output=await browserRenderer.renderBrowserImage(ctx,{width:settings().resolution,isCurrent:current});
    if(!current())return false;
    const viewer=ctx.getViewer();if(viewer.controls&&!viewer.controls.__browserRenderObserved){viewer.controls.addEventListener('change',invalidate);viewer.controls.__browserRenderObserved=true;}
    publish({...output.metadata,id:'browser-'+output.metadata.source_fingerprint.slice(0,16),browser_key:output.key},currentKey(),output.blob,'기기 WebGL 이미지 생성 완료');$('#browser-render-manifest').disabled=false;return true;
   }catch(error){if(ticket!==generation)return false;$('#render-export-state').textContent='기기 이미지 생성 중단 · 현재 조건 확인 후 재실행';throw error;}
   finally{browserBusy=false;actionBusy=false;$('#browser-render-cancel').disabled=true;jobControls.refresh();}
  }
  if(jobControls.running())throw Error('접수된 렌더 완료 또는 중단 후 재실행 가능');
  if(settings().camera==='current'&&!savedView)throw Error('현재 시점 사용 버튼으로 출력 구도 저장 필요');
  const ticket=++generation;restoreKey=null;actionBusy=true;jobControls.refresh();const original=JSON.stringify({parameters:ctx.params(),options:settings()});clearPreview();
  try{
   if(!ctx.state.revision){$('#render-export-state').textContent='현재 조건 모델 생성 중';await ctx.generateModel();}
   if(ticket!==generation)return;
   if(original!==JSON.stringify({parameters:ctx.params(),options:settings()})||!ctx.state.revision){$('#render-export-state').textContent='조건 변경 · 현재 설계로 재요청 필요';return;}
   const captured=currentKey(),request={revision_id:ctx.state.revision.id,parameters:ctx.params(),...settings()},job=await ctx.api('/api/render/jobs',request);
   if(ticket===generation)$('#render-export-state').textContent='Cycles 렌더 접수 · 작업 상태에서 진행 확인';
   const row=await jobControls.observe(job,request);
   if(!row||ticket!==generation)return;
   if(row.status==='cancelled'){$('#render-export-state').textContent='렌더 중단 완료 · 현재 조건으로 재실행 가능';return;}
   if(currentKey()!==captured){$('#render-export-state').textContent='조건 변경 · 이전 렌더 결과 제외';return;}
   if(row.status==='failed')throw Error(row.error||'렌더 생성 실패');
   const blob=await imageBlob(row.result);if(ticket!==generation)return;if(currentKey()!==captured){$('#render-export-state').textContent='조건 변경 · 이전 렌더 결과 제외';return;}
   publish(row.result,captured,blob,job.cached?'저장된 동일 조건 렌더':'렌더 생성 완료');
  }catch(e){if(ticket!==generation)return;$('#render-export-state').textContent=jobControls.running()?'렌더 상태 조회 중단 · 작업 재조회 필요':jobControls.snapshot()?.status==='succeeded'?'렌더 결과 수신 실패 · 다시 실행 또는 기록 재조회 가능':'렌더 중단 · 다시 실행 가능';throw e;}
  finally{actionBusy=false;jobControls.refresh();}
 },()=>!actionBusy&&!jobControls.running());
 ctx.bind('#browser-render-cancel',()=>{generation++;restoreKey=null;clearPreview();$('#browser-render-manifest').disabled=true;$('#render-export-state').textContent='기기 이미지 생성 중단 · 현재 조건 유지';},()=>browserBusy);
 function downloadEligible(browserOnly=false){const valid=!!currentRenderImageSnapshot()&&!!previewUrl&&(!browserOnly||result?.engine==='browser-webgl');if(!valid&&previewUrl){$('#render-export-state').textContent='모델·시점 변경 · 이미지 다시 생성 필요';$('#render-export-save').disabled=true;$('#browser-render-manifest').disabled=true;}return valid;}
 ctx.bind('#browser-render-manifest',()=>{if(!downloadEligible(true))throw Error('현재 조건의 기기 이미지 생성 필요');const {browser_key,...metadata}=result,a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify(metadata,null,2)],{type:'application/json'}));a.href=url;a.download='modular-browser-render.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);},()=>downloadEligible(true));
 ctx.bind('#render-export-save',()=>{if(!downloadEligible())throw Error('현재 조건의 렌더 생성 후 저장 가능');const a=document.createElement('a');a.href=previewUrl;a.download='modular-render-'+result.id.slice(0,8)+'.png';a.click();},()=>downloadEligible());
}
