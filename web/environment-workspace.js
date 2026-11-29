const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const n=(v,d=1)=>Number(v).toLocaleString('ko-KR',{maximumFractionDigits:d});
let ctx, timer, serial=0, contextSerial=0, loadedLocation=null;
const fields={outdoor_c:['외기 온도','°C',32,-40,50],outdoor_rh:['외기 습도','%',70,1,100],indoor_c:['실내 온도','°C',26,5,40],indoor_rh:['실내 습도','%',50,1,100],wind_speed_m_s:['풍속','m/s',3,0,60],wind_from_deg:['풍향','°',180,0,359],rain_mm_h:['강우 강도','mm/h',0,0,300],snow_depth_cm:['적설 깊이','cm',0,0,500],snow_density_kg_m3:['눈 밀도','kg/m³',200,10,917],ventilation_l_s_person:['1인당 환기량','L/s',6,0,30],cavity_mm:['통기층 가정','mm',100,0,600]};
const defaults=()=>Object.fromEntries(Object.entries(fields).map(([key,row])=>[key,row[2]]));
export function siteEvidenceSnapshot(){
  const r=ctx?.state.site_context,p=ctx?.params();
  return r?.evidence&&Math.abs(r.input.latitude-p.latitude)<1e-6&&Math.abs(r.input.longitude-p.longitude)<1e-6?{...r.evidence}:null;
}
export async function restoreSiteEvidence(reference,{isCurrent=()=>true}={}){
  if(!ctx||!isCurrent())return false;
  const generation=++contextSerial;ctx.state.site_context=null;loadedLocation=null;
  $('#place-context-output').innerHTML='<p class="subtle">저장 부지 자료 확인 중</p>';
  if(!reference){$('#place-context-output').innerHTML='<p class="subtle">저장된 부지 통계 미연결 · 자료 조회 필요</p>';return true;}
  const p=ctx.params(),stamp=JSON.stringify([p.latitude,p.longitude]);
  let result;
  try{result=await ctx.api('/api/sites/evidence/'+encodeURIComponent(reference.id)+'?sha256='+encodeURIComponent(reference.sha256));}
  catch(error){if(isCurrent()&&generation===contextSerial)$('#place-context-output').innerHTML='<p class="subtle">저장 부지 통계 복원 실패 · 원본 확인 또는 재조회 필요</p>';throw error;}
  if(!isCurrent()||generation!==contextSerial||stamp!==JSON.stringify([ctx.params().latitude,ctx.params().longitude]))return false;
  if(result.evidence?.id!==reference.id||result.evidence?.sha256!==reference.sha256||Math.abs(result.input.latitude-p.latitude)>1e-6||Math.abs(result.input.longitude-p.longitude)>1e-6)throw Error('저장 부지 통계와 현재 대상지 불일치');
  ctx.state.site_context=result;loadedLocation=JSON.stringify({latitude:p.latitude,longitude:p.longitude,live:$('#public-data-enabled').checked});renderSiteContext(result);
  return true;
}
export function environmentState(){
  if(!ctx)return null;
  const values=Object.fromEntries(Object.keys(fields).map(k=>[k,+$('#env-'+k).value]));
  const p=ctx.params();
  return {...values,season:$('#env-season').value,roof_slope_deg:p.roof_slope_deg??9.62,porosity_pct:p.porosity_pct??43.6};
}
export function restoreEnvironment(value){
  if(!ctx)return;
  const p=ctx.params();
  const v={...defaults(),season:'summer',wind_speed_m_s:p.wind_speed_m_s??3,wind_from_deg:p.wind_from_deg??180,...(value||{})};
  for(const key of Object.keys(fields))$('#env-'+key).value=v[key];
  // Restoring a scenario must not rewrite the separately stored design snapshot.
  $('#env-season').value=v.season;ctx.state.environment=null;schedule();
}
function syncWind(changed){for(const [field,id]of[['wind_speed_m_s','wind-speed'],['wind_from_deg','wind-from']])if(changed.id==='env-'+field&&$('#'+id))$('#'+id).value=changed.value;}
function schedule(){clearTimeout(timer);timer=setTimeout(()=>analyseEnvironment({silent:true}).catch(ctx.error),450);}
function invalidateEnvironment(){
  ctx.state.environment=null;
  $('#analysis-stage-status').textContent='조건 변경 · 재계산 대기';
  $('#environment-output').innerHTML='<p class="subtle">현재 조건의 환경 검토 재계산 필요</p>';
}
export async function analyseEnvironment({silent=false}={}){
  if(!ctx)return null;
  clearTimeout(timer);
  const invalid=[...document.querySelectorAll('[data-env]')].find(el=>!el.checkValidity()||el.value==='');
  if(invalid){
    serial++;invalidateEnvironment();
    if(silent)return null;
    for(let parent=invalid.closest?.('details');parent;parent=parent.parentElement?.closest?.('details'))parent.open=true;
    invalid.reportValidity?.();invalid.focus?.();
    throw Error('환경 조건의 빈칸·입력 범위 확인 필요');
  }
  const payload={parameters:ctx.params(),conditions:environmentState()},stamp=JSON.stringify(payload),generation=++serial;
  const result=await ctx.api('/api/environment/analyse',payload);
  if(generation!==serial||stamp!==JSON.stringify({parameters:ctx.params(),conditions:environmentState()}))return null;
  ctx.state.environment=result;
  const m=result.metrics;
  const cards=[['평면벽 결로 여유',m.condensation_margin_c,'°C','표면 추정온도 − 실내 이슬점'],['필요 환기량',m.air_flow_m3_h,'m³/h','입력 인원·1인당 풍량 기준'],['환기 현열 부하',m.sensible_ventilation_w/1000,'kW','현재 내외기·열회수 효율 기준'],['참고 동압',m.dynamic_pressure_pa,'Pa','풍압계수·돌풍계수 제외'],['입력 적설 중량',m.snow_mass_kg_m2,'kg/m²','법정 설계하중과 별도'],['강우 집수량',m.rain_flow_l_min,'L/min','지붕 수평 집수면적 기준']];
  $('#environment-output').innerHTML=`<div class="environment-results">${cards.map(([label,value,unit])=>`<div><label>${label}</label><strong>${n(value)} <em>${unit}</em></strong></div>`).join('')}</div><details><summary>분석 상세</summary><ul class="environment-notes">${cards.map(([label,,,help])=>`<li><b>${label}</b>${help}</li>`).join('')}</ul><ul class="environment-notes">${result.checks.map(x=>`<li><b>${esc(x.title)}</b>${esc(x.detail)}</li>`).join('')}</ul><p class="environment-disclaimer">입력 기상 시나리오의 예비 검토 · 연간 예측·구조 안전 판정과 별도</p></details>`;
  $('#analysis-stage-status').textContent='조건 분석 완료';
  window.dispatchEvent(new CustomEvent('environment-analysed',{detail:result}));
  return result;
}
function renderParcel(r){
  const loss=r.area_m2-r.usable_area_m2;
  $('#site-statistics').innerHTML=[['대상 면적',n(r.area_m2,0),'m²'],['배치 가용 면적',n(r.usable_area_m2,0),'m²'],['이격 제외 면적',n(loss,0),'m²'],['배치 검토',r.fits?'수용':'충돌',r.fits?'입력 경계 기준':`${n(r.conflict_area_m2)} m²`]].map(([label,value,unit])=>`<div><label>${label}</label><strong>${value}</strong><small>${unit}</small></div>`).join('');
  $('#site-boundary-source').textContent='';
}
async function contextAnalysis(force=false){
  if(ctx.state.capabilities===null)return;
  const p=ctx.params(),live=$('#public-data-enabled').checked;
  const key=JSON.stringify({latitude:p.latitude,longitude:p.longitude,live});
  if(!force&&key===loadedLocation)return;
  loadedLocation=key;const generation=++contextSerial;
  $('#place-context-output').innerHTML='<p class="subtle">대상지 자료 확인 중</p>';
  try{
    const path=ctx.state.capabilities?.public_demo===true?'/api/public/sites/context':'/api/sites/context';
    const result=await ctx.api(path,{latitude:p.latitude,longitude:p.longitude,radius_m:300,year:new Date().getFullYear()-1},{mode:live?'live':'demo'});
    if(generation!==contextSerial||key!==JSON.stringify({latitude:ctx.params().latitude,longitude:ctx.params().longitude,live:$('#public-data-enabled').checked}))return;
    ctx.state.site_context=result;
    window.dispatchEvent(new CustomEvent('site-context-ready',{detail:result}));
    renderSiteContext(result);
  }catch(e){if(generation!==contextSerial)return;loadedLocation=null;$('#place-context-output').innerHTML=`<p class="subtle">${esc(e.message)} · 다시 조회 가능</p>`;}
}
function renderSiteContext(result){
  const climate=result.climate||{},surroundings=result.surroundings||{};
  const counts=surroundings.counts||{},annual=climate.annual||{},monthly=climate.monthly||[];
  const year=result.input?.year??'미확인';
  const metric=(label,value,unit)=>`<div><label>${label}</label><strong>${value==null?'—':n(value,1)}</strong><small>${unit}</small></div>`;
  const weather=[['연평균 기온',annual.temperature_mean_c,'°C'],['연간 강수량',annual.precipitation_mm,'mm'],['연간 강설량',annual.snowfall_cm,'cm'],['최대 일풍속',annual.wind_max_ms,'m/s']];
  const contexts=[['등록 건물 객체',counts.buildings,'개'],['도로 구간 객체',counts.road_segments,'개'],['녹지 객체',counts.green_features,'개'],['지형 고도',result.elevation?.elevation_m,'m']];
  const max=Math.max(...monthly.map(x=>x.precipitation_mm??0),1);
  const chart=monthly.length?`<div class="climate-chart" role="img" aria-label="${year}년 월별 강수량">${monthly.map(m=>`<div class="climate-month" title="${m.month}월 ${m.precipitation_mm??'자료 없음'} mm"><i style="height:${Math.max(2,(m.precipitation_mm??0)/max*85)}px"></i><span>${m.month}월</span></div>`).join('')}</div><p class="environment-disclaimer">${year}년 월별 강수량 · mm</p>`:'';
  const issues=(result.errors||[]).map(e=>esc(e.message||e.code)).join(' · ');
  $('#place-context-output').innerHTML=`<div class="context-section"><h3>지역 기후 <span>${year} / ERA5</span></h3><div class="site-statistics context-statistics">${weather.map(row=>metric(...row)).join('')}</div>${chart}</div><div class="context-section"><h3>주변 현황 <span>반경 ${result.input?.radius_m??300} m</span></h3><div class="site-statistics context-statistics">${contexts.map(row=>metric(...row)).join('')}</div></div>${issues?`<p class="result-note">일부 자료 미수신 · ${issues}</p>`:''}<details><summary>자료 출처</summary><p class="environment-disclaimer">Open-Meteo · Copernicus ERA5 / © OpenStreetMap contributors<br>격자 기상·등록 객체 기준 · 현장 관측·전수 통계와 구분${result.evidence?' · 원본 기록 연결':''}${result.mode==='saved_evidence'?' · 저장 시점 자료, 최신 현황과 다를 수 있음':''}</p></details>`;
}
export function mountEnvironment(context){
  ctx=context;
  let publicScope=ctx.state.capabilities?.public_demo===true;
  const input=(key)=>{const [label,unit,value,min,max]=fields[key];return `<label>${label} <span>${unit}</span><input data-env id="env-${key}" type="number" min="${min}" max="${max}" step="any" value="${value}"></label>`;};
  const pairs=keys=>`<div class="environment-grid">${keys.map(input).join('')}</div>`;
  $('.weather-stamp').insertAdjacentHTML('beforebegin',`<div class="environment-inputs"><details><summary>환경 조건</summary><label>계절 시나리오<select id="env-season"><option value="summer">여름</option><option value="winter">겨울</option><option value="shoulder">중간기</option></select></label>${pairs(['outdoor_c','outdoor_rh','indoor_c','indoor_rh'])}<details><summary>바람·강우·적설</summary>${pairs(['wind_speed_m_s','wind_from_deg','rain_mm_h','snow_depth_cm','snow_density_kg_m3'])}</details><details><summary>환기·통기층</summary>${pairs(['ventilation_l_s_person','cavity_mm'])}<p class="subtle">통기층은 검토 가정 · 형상 조정과 별도</p></details></details><button id="analyse-environment" class="secondary">환경 조건 분석 <span>↗</span></button></div>`);
  $('.canvas-column').insertAdjacentHTML('afterbegin',`<section class="site-overview"><div class="site-overview-title"><h2>대상지 현황</h2><span id="site-boundary-source" hidden></span></div><div class="site-statistics" id="site-statistics"></div></section>`);
  $('#site-analytics').insertAdjacentHTML('beforeend',`<section class="analysis-summary"><div class="analysis-summary-heading"><h2>대상지 통계</h2><label class="public-data-toggle"><input type="checkbox" id="public-data-enabled" checked>공개 자료 자동 조회</label></div><button id="reload-site-context" class="text-link">자료 다시 조회</button><div id="place-context-output"></div></section><section class="analysis-summary"><div class="analysis-summary-heading"><h2>환경 조건 분석</h2><span id="analysis-stage-status">입력 조건 대기</span></div><div id="environment-output"><p>기후 조건 입력 후 분석</p></div></section>`);
  document.querySelectorAll('[data-env]').forEach(el=>el.addEventListener('change',()=>{syncWind(el);ctx.state.environment=null;ctx.invalidate();schedule();}));
  $('#env-season').onchange=()=>{const presets={summer:{outdoor_c:32,outdoor_rh:70,indoor_c:26,indoor_rh:50,rain_mm_h:30,snow_depth_cm:0},winter:{outdoor_c:-10,outdoor_rh:70,indoor_c:20,indoor_rh:50,rain_mm_h:0,snow_depth_cm:20},shoulder:{outdoor_c:18,outdoor_rh:55,indoor_c:22,indoor_rh:50,rain_mm_h:0,snow_depth_cm:0}};Object.entries(presets[$('#env-season').value]).forEach(([k,v])=>$('#env-'+k).value=v);ctx.invalidate();schedule();};
  ctx.bind('#analyse-environment',analyseEnvironment);
  $('#public-data-enabled').onchange=()=>{ctx.state.site_context=null;contextAnalysis(true);};
  ctx.bind('#reload-site-context',()=>contextAnalysis(true));
  window.addEventListener('parcel-result',e=>{renderParcel(e.detail);contextAnalysis();schedule();});
  window.addEventListener('design-values',()=>{invalidateEnvironment();schedule();});
  window.addEventListener('design-invalidated',()=>{
    invalidateEnvironment();
    const p=ctx.params(),key=JSON.stringify({latitude:p.latitude,longitude:p.longitude,live:$('#public-data-enabled').checked});
    if(loadedLocation&&loadedLocation!==key){contextSerial++;loadedLocation=null;ctx.state.site_context=null;$('#place-context-output').innerHTML='<p class="subtle">위치 변경 · 현재 대상지 통계 조회 대기</p>';}
  });
  window.addEventListener('service-capabilities',event=>{
    const next=event.detail?.public_demo===true,changed=next!==publicScope;publicScope=next;ctx.state.capabilities=event.detail||{public_demo:false};
    if(changed){contextSerial++;loadedLocation=null;ctx.state.site_context=null;}
    if(changed||loadedLocation===null)contextAnalysis(true);
  });
  schedule();contextAnalysis();
}
