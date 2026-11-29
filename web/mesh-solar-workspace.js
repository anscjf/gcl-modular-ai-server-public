const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=1)=>Number.isFinite(v)?v.toLocaleString('ko-KR',{maximumFractionDigits:d}):'—';
let context,result=null,resultId=null,key=null,workspace=null,generation=0,busy=false,observedKey=null,browserAbort=null;
const stable=v=>JSON.stringify(v,(_,x)=>x&&typeof x==='object'&&!Array.isArray(x)?Object.fromEntries(Object.keys(x).sort().map(k=>[k,x[k]])):x);
const browserMode=()=>context?.state.capabilities?.public_demo===true||!!context?.state.spatialPlan||!!context?.state.directEdits?.length;
const browserModule=()=>import('./browser-mesh-solar.js');
const validId=id=>typeof id==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id);
export async function restoreMeshSolar(resultId,{isCurrent=()=>true}={}){if(!workspace||!isCurrent())return false;return workspace.restore(resultId,isCurrent);}

function currentKey(){if(!context)return null;return stable({parameters:context.params(),revision:context.state.revision?.id||null,grid_n:+$('#mesh-solar-grid').value,plan:context.state.spatialPlan??null,edits:context.state.directEdits??[]});}
export function meshSolarSnapshot(){return result?.status==='succeeded'&&key===currentKey()?{id:resultId,revision_id:result.revision_id,input_fingerprint:result.input_fingerprint,...(result.source==='browser-edited-model'?{source:result.source,geometry_sha256:result.geometry_sha256}: {})}:null;}
export function monthlySolarSvg(monthly){
 const max=Math.max(1,...monthly.map(m=>m.incident_direct_kwh));
 const bars=monthly.map((m,i)=>{const x=60+i*52,h=240*m.incident_direct_kwh/max,a=240*m.arriving_direct_kwh/max;return `<g><title>${m.month}월 · 입사 ${num(m.incident_direct_kwh)} kWh · 차폐 ${num(m.blocked_direct_kwh)} kWh · 도달 ${num(m.arriving_direct_kwh)} kWh</title><rect x="${x}" y="${270-h}" width="28" height="${h}" fill="#dce3ee"/><rect x="${x}" y="${270-a}" width="28" height="${a}" fill="#315ee8"/><text x="${x+14}" y="293" text-anchor="middle">${m.month}</text></g>`}).join('');
 return `<svg viewBox="0 0 710 320" role="img" aria-label="월별 창면 직달일사. 회색은 입사량, 파란색은 차폐 후 창면 도달량. 단위 kWh"><g fill="#697583" font-size="12" font-family="Pretendard, sans-serif"><text x="18" y="18">kWh</text>${[0,.5,1].map(v=>`<line x1="54" x2="691" y1="${270-v*240}" y2="${270-v*240}" stroke="#e5e9ef"/><text x="45" y="${274-v*240}" text-anchor="end">${num(v*max,0)}</text>`).join('')}${bars}<text x="692" y="309" text-anchor="end">월</text></g></svg>`;
}
export function mountMeshSolarWorkspace(ctx){
 context=ctx;generation++;busy=false;result=null;resultId=null;key=null;const section=document.createElement('section');section.id='mesh-solar-workspace';section.className='simulation-workspace';
 section.innerHTML=`<div class="panel-heading"><h2>창면 일사 분석</h2><span>실제 모델 · 8,760시간</span><span id="mesh-solar-state" role="status">계산 전</span></div><div class="simulation-layout"><div class="simulation-inputs"><h3>모델·기상 조건</h3><p id="mesh-solar-model" class="subtle"></p><label>창면 격자<select id="mesh-solar-grid"><option value="4">4 × 4</option><option value="6" selected>6 × 6</option><option value="12">12 × 12</option></select></label><button id="mesh-solar-run" class="primary">모델 일사 분석 <span>→</span></button><button id="mesh-solar-cancel" class="secondary hidden" disabled>기기 계산 중단</button><details><summary>계산 범위</summary><p>실제 창면과 지붕·외피·골조의 광선 교차 검사. 대전 표준기상년의 시간별 직달일사량 적용.</p><p>유리 투과 후 실내 열취득, 산란·반사광, 주변 건물·지형, 냉난방 부하는 별도 해석 대상.</p></details></div><div class="simulation-results"><div id="mesh-solar-metrics" class="simulation-metrics"></div><div id="mesh-solar-chart" class="simulation-view"><div class="simulation-empty">지붕·외피에 따른 창면 일사<div>월별 도달량과 차폐량 비교</div></div></div><div class="solar-chart-legend"><span><i></i>입사 직달일사</span><span><i></i>차폐 후 창면 도달</span></div><div class="simulation-file-actions"><button id="mesh-solar-json" class="secondary" disabled>시간별 데이터 ↓</button><button id="mesh-solar-pdf" class="secondary" disabled>일사 검토서 PDF ↓</button></div><div id="mesh-solar-details"></div></div></div>`;
 $('#fem-workspace').insertAdjacentElement('beforebegin',section);
 function update(){if(browserMode())$('#mesh-solar-cancel').classList.remove('hidden');else $('#mesh-solar-cancel').classList.add('hidden');if(busy&&observedKey!==currentKey()){generation++;busy=false;$('#mesh-solar-state').textContent='조건 변경 · 이전 요청 결과 제외';}observedKey=currentKey();const revision=ctx.state.revision;$('#mesh-solar-model').textContent=browserMode()?'현재 편집 모델 · 기기에서 계산 / 서버 모델 생성 없음':revision?'현재 모델 연결 · '+revision.id.slice(0,8):'현재 조건의 모델 생성 필요';if(result&&key!==currentKey()){$('#mesh-solar-state').textContent='조건 변경 · 재계산 필요';section.classList.add('simulation-stale');for(const id of ['json','pdf'])$('#mesh-solar-'+id).disabled=true;}}
 const edited=()=>{browserAbort?.abort();if(busy){generation++;busy=false;$('#mesh-solar-state').textContent='조건 변경 · 이전 요청 결과 제외';}else generation++;update();};$('#mesh-solar-grid').addEventListener('change',edited);for(const event of ['design-values','design-invalidated','spatial-plan-changed','spatial-reset','model-direct-edit'])window.addEventListener(event,edited);window.addEventListener('design-evaluated',update);update();
 function reset(message='계산 전',defaults=false){
  browserAbort?.abort();browserAbort=null;generation++;busy=false;result=null;resultId=null;key=null;ctx.state.mesh_solar=null;$('#mesh-solar-cancel').disabled=true;if(defaults)$('#mesh-solar-grid').value='6';observedKey=currentKey();
  section.classList.remove('simulation-stale');$('#mesh-solar-state').textContent=message;for(const id of ['json','pdf'])$('#mesh-solar-'+id).disabled=true;$('#mesh-solar-metrics').innerHTML='';$('#mesh-solar-details').innerHTML='';$('#mesh-solar-chart').innerHTML='<div class="simulation-empty">창면 일사 결과 없음</div>';window.dispatchEvent(new Event('design-evaluated'));
 }
 function present(row,id,captured){
   result=row.result;resultId=id;key=captured;ctx.state.mesh_solar={id,status:row.status};
   section.classList.remove('simulation-stale');$('#mesh-solar-state').textContent=row.status==='succeeded'?(result.source==='browser-edited-model'?'기기 계산 완료':'계산 완료'):'교차 검사 불일치 · 결과 검토 필요';
   const s=result.summary;
   $('#mesh-solar-metrics').innerHTML=[['창면 도달 직달일사',num(s.arriving_direct_kwh,0),'kWh/년'],['차폐 직달일사',num(s.blocked_direct_kwh,0),'kWh/년'],['해석 창면',num(s.window_area_m2),'m²']].map(([title,value,unit])=>`<div><span>${title}</span><strong>${value}<small>${unit}</small></strong></div>`).join('');
   $('#mesh-solar-chart').innerHTML=monthlySolarSvg(result.monthly);
   $('#mesh-solar-details').innerHTML=`<p class="subtle">${esc(result.weather.name)} · 대상지와 ${num(result.weather.site_distance_km)} km · 창 ${s.window_count}개</p><details><summary>계산 근거·한계</summary><p>${result.source==='browser-edited-model'?`기기 광선 계산 ${result.verification.checked_rays.toLocaleString()}개 · 서버 형상 독립 검증 없음`:`독립 광선 교차 검사 ${result.verification.checked_rays}개 · 불일치 ${result.verification.mismatches}개`}. 격자 수렴은 별도 검토.</p>${result.limitations.map(t=>`<p>${esc(t)}</p>`).join('')}</details><details><summary>월별 수치</summary><div class="table-scroll"><table><thead><tr><th>월</th><th>입사 kWh</th><th>차폐 kWh</th><th>창면 도달 kWh</th></tr></thead><tbody>${result.monthly.map(m=>`<tr><td>${m.month}월</td><td>${num(m.incident_direct_kwh)}</td><td>${num(m.blocked_direct_kwh)}</td><td>${num(m.arriving_direct_kwh)}</td></tr>`).join('')}</tbody></table></div></details>`;
   for(const id of ['json','pdf'])$('#mesh-solar-'+id).disabled=row.status!=='succeeded';
   window.dispatchEvent(new Event('design-evaluated'));return row.status==='succeeded';
 }
 workspace={async restore(id,isCurrent){
  reset('계산 전',true);if(id==null)return true;if(browserMode())throw Error('현재 기기 모델의 일사 재계산 필요 · 서버 기록 복원 미지원');const token=generation,captured=currentKey();busy=true;
  const active=()=>token===generation&&isCurrent()&&captured===currentKey();$('#mesh-solar-state').textContent='저장된 창면 일사 확인 중';
  try{
   if(!validId(id))throw Error('저장된 창면 일사 ID 확인 필요');
   const row=await ctx.api(`/api/simulation/mesh-solar/jobs/${id}`);if(!active()){if(token===generation)$('#mesh-solar-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}
   const r=row?.result;if(row.id!==id||row.status!=='succeeded'||r?.status!=='succeeded')throw Error('완료된 창면 일사 결과 없음 · 재계산 필요');
   if(stable(r.parameters)!==stable(ctx.params())||!ctx.state.revision?.id||r.revision_id!==ctx.state.revision.id)throw Error('저장된 창면 일사의 설계·모델 조건 불일치');
   if(![4,6,12].includes(r.grid_n))throw Error('저장된 창면 일사 격자 확인 필요');
   $('#mesh-solar-grid').value=String(r.grid_n);observedKey=currentKey();return present(row,id,currentKey());
  }catch(e){if(token!==generation||!isCurrent()){if(token===generation)$('#mesh-solar-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}reset('창면 일사 복원 실패 · 재계산 필요');throw e;}finally{if(token===generation)busy=false;}
 }};
 ctx.bind('#mesh-solar-run',async()=>{
  if(ctx.state.capabilities===null){const captured=currentKey(),status=await ctx.api('/api/studio/status');if(captured!==currentKey())return false;if(!status.capabilities)throw Error('서버 실행 모드 확인 필요');ctx.state.capabilities=status.capabilities;update();}
  if(browserMode())return executeBrowser();
  const original=stable(ctx.params()),grid=+$('#mesh-solar-grid').value;reset('모델 조건 확인 중');const token=generation;
  try{
   if(!ctx.state.revision){$('#mesh-solar-state').textContent='현재 조건 모델 생성 중';await ctx.generateModel();}
   if(token!==generation)return false;
   if(original!==stable(ctx.params())||grid!==+$('#mesh-solar-grid').value||!ctx.state.revision){$('#mesh-solar-state').textContent='조건 변경 · 현재 설계로 재요청 필요';return false;}
   const captured=currentKey();observedKey=captured;busy=true;
   const active=()=>token===generation&&currentKey()===captured;
   const job=await ctx.api('/api/simulation/mesh-solar/jobs',{revision_id:ctx.state.revision.id,parameters:ctx.params(),grid_n:grid});
   if(!active()){if(token===generation)$('#mesh-solar-state').textContent='조건 변경 · 이전 요청 결과 제외';return false;}
   const started=Date.now();let row;
   for(;;){
    row=await ctx.api(job.result_url);
    if(!active()){if(token===generation)$('#mesh-solar-state').textContent='조건 변경 · 이전 모델 계산은 별도 완료';return false;}
    if(['succeeded','verification_failed','failed'].includes(row.status))break;
    $('#mesh-solar-state').textContent=`창면 광선 계산 중 · ${Math.floor((Date.now()-started)/1000)}초`;
    if(Date.now()-started>970000)throw Error('작업 완료 확인 시간 초과 · 재요청 시 완료 결과 조회');
    await new Promise(resolve=>setTimeout(resolve,2000));if(!active())return false;
   }
   if(row.status==='failed')throw Error(row.error||'일사 계산 실패');
   return present(row,job.id,captured);
  }catch(e){if(token!==generation||original!==stable(ctx.params())||grid!==+$('#mesh-solar-grid').value)return false;reset('계산 중단 · 다시 실행 가능');throw e;}finally{if(token===generation)busy=false;}
 });

 async function executeBrowser(){
  reset('현재 모델·기상 자료 확인 중');const token=generation;browserAbort=new AbortController();const controller=browserAbort,initial=currentKey();busy=true;$('#mesh-solar-cancel').disabled=false;
  try{const {runBrowserSolar}=await browserModule();if(token!==generation)return false;
   const data=await runBrowserSolar(ctx,+$('#mesh-solar-grid').value,{signal:controller.signal,onProgress:p=>{if(token===generation)$('#mesh-solar-state').textContent=`창면 ${p.completed_windows}/${p.total_windows} · ${Math.round(p.elapsed_seconds)}초`;}});
   if(token!==generation||controller.signal.aborted||initial!==currentKey())return false;
   return present({status:'succeeded',result:data},null,currentKey());
  }catch(error){if(token!==generation||controller.signal.aborted)return false;reset('기기 계산 중단 · 조건 확인 후 재시도');throw error;}finally{if(token===generation){busy=false;browserAbort=null;$('#mesh-solar-cancel').disabled=true;}}
 }

 ctx.bind('#mesh-solar-cancel',()=>{if(browserAbort)reset('기기 계산 중단 · 재실행 가능');},()=>!!browserAbort);
 function guard(){if(!meshSolarSnapshot())throw Error('현재 조건의 일사 계산 후 저장 가능');}
 ctx.bind('#mesh-solar-json',()=>{guard();const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='modular-window-solar.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);},()=>!!meshSolarSnapshot());
 ctx.bind('#mesh-solar-pdf',async()=>{guard();if(result.source!=='browser-edited-model'){await ctx.download(`/api/simulation/mesh-solar/jobs/${resultId}/pdf`,'modular-window-solar.pdf');return;}const token=generation,captured=currentKey(),value=result;const {solarReportBody}=await browserModule();guard();const headers={'Content-Type':'application/json'},apiKey=sessionStorage.getItem('gyeop-api-key');if(apiKey)headers['X-API-Key']=apiKey;const response=await fetch('/api/public/solar/report',{method:'POST',headers,body:JSON.stringify(solarReportBody(value,$('#project-name')?.value||'창면 일사 검토'))});if(!response.ok)throw Error('일사 검토서 입력 검증 실패');if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('일사 검토서 형식 오류');const blob=await response.blob();if(token!==generation||captured!==currentKey())throw Error('조건 변경 · 이전 일사 검토서 다운로드 제외');const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='modular-window-solar.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);},()=>!!meshSolarSnapshot());
}
