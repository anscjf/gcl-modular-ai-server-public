/** Explicit scenario-to-frame handoff. No automatic load application or solve. */
const stable=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const numeric=(value,digits=4)=>Number.isFinite(value)?value.toLocaleString('ko-KR',{maximumFractionDigits:digits}):'—';
const roles={roof_snow_kpa:['지붕 적설하중','kPa'],lateral_pressure_kpa:['등가 횡압','kPa'],lateral_direction_deg:['횡압 힘 방향','°']};

export function scenarioProvenanceMatches(provenance,input,conditions){
 if(!provenance?.conditions||!input||stable(provenance.parameters)!==stable(input.parameters)||stable(provenance.conditions)!==stable(conditions))return false;
 const c=provenance.conditions;
 const matches=(actual,expected)=>Number.isFinite(actual)&&Number.isFinite(expected)&&Math.abs(actual-expected)<=1e-8;
 if(provenance.snow_basis==='roof_vertical_equivalent'&&!matches(input.roof_snow_kpa,c.snow_density_kg_m3*c.snow_depth_cm/100*9.80665/1000))return false;
 if(provenance.equivalent_wind_coefficient!=null&&(!matches(input.lateral_pressure_kpa,.5*1.2*c.wind_speed_m_s**2*provenance.equivalent_wind_coefficient/1000)||!matches(input.lateral_direction_deg,(270-c.wind_from_deg+360)%360)))return false;
 return true;
}

export function mountEnvironmentLoads(ctx,{host,getInput,apply}){
 const panel=document.createElement('details');panel.className='environment-loads';panel.id='environment-loads';
 panel.innerHTML=`<summary>환경 조건의 하중 반영 <span id="env-load-link-state">수동 하중</span></summary><div class="environment-load-layout"><div class="environment-load-settings"><p id="env-load-scenario" class="subtle"></p><label class="environment-load-check"><input type="checkbox" id="env-load-snow">지붕 적설 반영</label><p class="subtle">입력 적설 깊이·밀도를 지붕 수평투영면적 기준의 수직 적설량으로 확인. 지상 관측값의 자동 변환 없음.</p><label class="environment-load-check"><input type="checkbox" id="env-load-wind">등가 횡압 반영</label><label class="environment-load-coefficient">등가 항력계수 <span>C<sub>eq</sub></span><input id="env-load-coefficient" type="number" min="0" max="5" step="any" disabled placeholder="직접 입력" aria-describedby="env-load-coefficient-note"></label><p class="subtle" id="env-load-coefficient-note">전체 투영면적 기준의 사용자 계수. 외피 개별 부재 풍압계수와 구분.</p><button type="button" class="secondary" id="env-load-preview">반영값 확인</button></div><div class="environment-load-review"><p role="status" id="env-load-state">반영 항목 선택 후 하중 비교</p><div id="env-load-values"></div><button type="button" class="secondary" id="env-load-apply" disabled>하중에 반영</button><p class="subtle">기존 지붕 고정·변동하중 유지. 적설을 더한 1.0배 단일 시나리오이며 법정 하중조합·구조 안전 판정과 별도.</p></div></div>`;
 host.querySelector('.simulation-layout').before(panel);
 const $=id=>panel.querySelector('#'+id);
 let preview=null,stamp=null,displayKey=null,generation=0,applying=false;
 const capture=()=>({parameters:ctx.params(),conditions:ctx.getEnvironment(),snow_basis:$('env-load-snow').checked?'roof_vertical_equivalent':'unspecified',equivalent_wind_coefficient:$('env-load-wind').checked&&$('env-load-coefficient').value!==''?Number($('env-load-coefficient').value):null});
 const currentKey=()=>{try{return stable({request:capture(),input:getInput()});}catch{return null;}};
 function invalidate(message='조건 변경 · 반영값 재확인 필요'){
  if(applying)return;generation++;
  if(preview||stamp||displayKey){preview=null;stamp=null;displayKey=null;$('env-load-state').textContent=message;$('env-load-values').replaceChildren();}
  $('env-load-apply').disabled=true;refresh();
 }
 function refresh(){
  let c,input;try{c=ctx.getEnvironment();input=getInput();}catch{return;}
  $('env-load-scenario').textContent=`현재 환경 조건 · 적설 ${numeric(c.snow_depth_cm,2)} cm / ${numeric(c.snow_density_kg_m3,0)} kg/m³ · 풍속 ${numeric(c.wind_speed_m_s,2)} m/s / 풍향 ${numeric(c.wind_from_deg,1)}°`;
  const linked=scenarioProvenanceMatches(input.scenario_provenance,input,c);
  $('env-load-link-state').textContent=linked?'환경 조건 연계':'수동 하중';
 }
 for(const id of ['env-load-snow','env-load-wind','env-load-coefficient'])$(id).addEventListener('input',()=>{
  $('env-load-coefficient').disabled=!$('env-load-wind').checked;
  invalidate();
 });
 for(const event of ['design-values','design-invalidated','design-evaluated','environment-analysed','fem-input-changed'])window.addEventListener(event,()=>{if(applying)return;if((stamp||displayKey)&&(stamp||displayKey)!==currentKey())invalidate();else refresh();});
 ctx.bind('#env-load-preview',async()=>{
  invalidate();
  if(!$('env-load-snow').checked&&!$('env-load-wind').checked)throw Error('반영할 적설 또는 횡압 선택 필요');
  if($('env-load-wind').checked&&($('env-load-coefficient').value===''||!$('env-load-coefficient').checkValidity())){
   $('env-load-coefficient').focus();throw Error('등가 항력계수 0~5 입력 필요');
  }
  const request=capture(),captured=currentKey();if(!captured)throw Error('단면·하중 입력 범위 확인 필요');
  const token=++generation;stamp=captured;$('env-load-state').textContent='환경 조건의 하중 계산 중';
  try{
   const data=await ctx.api('/api/environment/loadcase-preview',request);
   if(token!==generation)return false;
   if(captured!==currentKey()){invalidate();return false;}
   if(stable(data.parameters)!==stable(request.parameters)||stable(data.conditions)!==stable(request.conditions))throw Error('반영값의 설계·환경 조건 불일치');
   if(!data.provenance||!Object.keys(data.fem_patch||{}).length)throw Error('반영 가능한 하중 없음');
   const before=getInput();preview=data;stamp=captured;displayKey=captured;
   const rows=Object.entries(data.fem_patch).map(([key,value])=>{if(!roles[key]||!Number.isFinite(value))throw Error('반영값 형식 확인 필요');return `<tr><th scope="row">${roles[key][0]}</th><td>${numeric(before[key]??0)} ${roles[key][1]}</td><td>${numeric(value)} ${roles[key][1]}</td></tr>`;}).join('');
   const total=(before.roof_dead_kpa||0)+(before.roof_live_kpa||0)+(data.fem_patch.roof_snow_kpa??before.roof_snow_kpa??0);
   const m=data.metrics;
   $('env-load-values').innerHTML=`<div class="table-scroll"><table><caption class="sr-only">현재 하중과 반영할 하중 비교</caption><thead><tr><th scope="col">항목</th><th scope="col">현재</th><th scope="col">반영값</th></tr></thead><tbody>${rows}</tbody></table></div><p class="environment-load-total">반영 후 지붕 면하중 <strong>${numeric(total)} kPa</strong><small>고정 + 변동 + 적설 · 부재 자중 별도</small></p><details><summary>산출 근거</summary><p>참고 동압 ${numeric(m.wind_dynamic_pressure_pa,2)} Pa · 적설 중량 ${numeric(m.snow_mass_kg_m2,2)} kg/m²</p><p>횡압 힘 방향: 동쪽 0° · 북쪽 90° · 서쪽 180° · 남쪽 270°. 입력 풍향은 바람이 불어오는 방향.</p>${(data.limitations||[]).map(x=>`<p>${esc(x)}</p>`).join('')}</details>`;
   $('env-load-state').textContent='현재 하중과 반영값 확인';$('env-load-apply').disabled=false;return true;
  }catch(error){if(token!==generation)return false;if(captured!==currentKey()){invalidate();return false;}preview=null;stamp=null;$('env-load-state').textContent='반영값 확인 실패 · 입력 확인 후 재시도';$('env-load-apply').disabled=true;throw error;}
 });
 ctx.bind('#env-load-apply',()=>{
  if(!preview||stamp!==currentKey()){invalidate();throw Error('조건 변경 · 반영값 재확인 필요');}
  applying=true;try{apply(preview.fem_patch,preview.provenance);}finally{applying=false;}
  preview=null;stamp=null;displayKey=currentKey();generation++;$('env-load-apply').disabled=true;$('env-load-state').textContent='하중 반영 완료 · 구조 해석 실행 필요';refresh();return true;
 },()=>!!preview&&stamp===currentKey());
 refresh();return{invalidate,refresh};
}
