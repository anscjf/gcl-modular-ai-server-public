import {meshSolarSnapshot} from './mesh-solar-workspace.js';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=1)=>Number.isFinite(v)?v.toLocaleString('ko-KR',{maximumFractionDigits:d}):'—';
const signed=v=>Number.isFinite(v)?`${v>0?'+':''}${num(v)}`:'—';
const roofs={stepped:'단차 지붕',mono:'편경사 지붕',butterfly:'중앙 집수 지붕',sawtooth:'톱니 지붕'};
const facades={triangular:'삼각 외피',vertical_fins:'수직핀'};
const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function solarGeometryLabel(p){return `${roofs[p.roof_profile]||'지붕 미확인'} · ${facades[p.facade_pattern]||'외피 미확인'} · 경사 ${num(p.roof_slope_deg)}°`;}
export function renderSolarComparison(data){
 const relation={baseline:'기준안',equivalent:'기준안과 동률',dominates_baseline:'두 계절 기준 우세',dominated_by_baseline:'두 계절 기준 열세',tradeoff:'계절 간 상충'};
 const goals={balanced:'계절 균형 · 비지배 등급',summer_shade:'여름 도달량 오름차순',winter_sun:'겨울 도달량 내림차순'};
 const energy=(r,period)=>{const p=r.periods[period],d=r.delta_vs_baseline[period];return `<td><strong>${num(p.absolute_kwh.arriving_direct_kwh)} kWh</strong><small>기준 차이 ${signed(d.absolute_kwh.arriving_direct_kwh)} kWh</small><span>${num(p.per_window_area_kwh_m2.arriving_direct_kwh)} kWh/m²</span><small>기준 차이 ${signed(d.per_window_area_kwh_m2.arriving_direct_kwh)} kWh/m²</small></td>`;};
 return `<p class="subtle">선택 모델끼리 비교 · ${esc(goals[data.goal]||'비교 기준 확인')} · 창 외측 직달일사</p><div class="table-scroll"><table class="solar-comparison-table"><caption class="sr-only">선택 완료 모델의 여름·겨울 창면 도달량과 기준안 차이</caption><thead><tr><th scope="col">모델</th><th scope="col">여름 · 6–8월</th><th scope="col">겨울 · 12–2월</th><th scope="col">선택안 내 평가</th><th scope="col">비용</th></tr></thead><tbody>${data.rows.map((r,i)=>`<tr><th scope="row">${i===0?'기준안':`비교안 ${i}`}<small>${esc(solarGeometryLabel(r.geometry))}</small><small>방위 ${num(r.geometry.azimuth_deg)}° · 차양 ${num(r.geometry.projection_m,2)} m · 개구율 ${num(r.geometry.porosity_pct)}%</small><small>창 ${num(r.window_count,0)}개 · ${num(r.window_area_m2)} m² · 모델 ${esc(r.revision_id.slice(0,8))}</small></th>${energy(r,'summer')}${energy(r,'winter')}<td><strong>${num(r.rank,0)}등급</strong><span>비지배 등급 ${num(r.pareto_front,0)}</span><small>${esc(relation[r.relation_to_baseline]||'관계 확인 필요')}</small></td><td>${r.cost.estimate_scope==='partial'?'<strong>전체 비용 미산정</strong>':`<strong>모델 범위 ${num(r.cost.total_krw/10000)}만원</strong>`}<small>부분 산정액 ${num(r.cost.priced_reference_krw/10000)}만원</small><small>비용 순위·예산 판정 제외</small>${r.cost.unpriced_items.length?`<details><summary>미산정 ${r.cost.unpriced_items.length}항목</summary>${r.cost.unpriced_items.map(x=>`<p>${esc(x.name)} · ${num(x.quantity,2)} ${esc(x.unit)}<br>${esc(x.reason)}</p>`).join('')}</details>`:''}</td></tr>`).join('')}</tbody></table></div><details class="solar-comparison-scope" open><summary>비교 범위</summary><p>비지배 1등급: 선택 모델 중 여름 도달량이 더 작고 겨울 도달량이 더 큰 다른 안이 없는 그룹. 같은 등급 간 우열 및 전체 설계공간의 최적 보장 없음.</p>${(data.warnings||[]).map(w=>`<p>${esc(w)}</p>`).join('')}</details>`;
}
export function mountSolarComparison(ctx){
 const section=document.createElement('section');section.id='solar-comparison-workspace';section.className='solar-comparison';
 section.innerHTML=`<div class="panel-heading"><h3>완료 모델 비교</h3><span id="solar-comparison-state" role="status">완료된 일사 분석 2~4개 선택</span></div><div class="solar-comparison-controls"><button id="solar-comparison-add" class="secondary" disabled>현재 분석 추가 +</button><label>비교 기준<select id="solar-comparison-goal"><option value="balanced">계절 균형</option><option value="summer_shade">여름 차폐</option><option value="winter_sun">겨울 일사 유입</option></select></label><button id="solar-comparison-run" class="primary" disabled>모델 비교 →</button><button id="solar-comparison-json" class="secondary" disabled>비교 JSON ↓</button></div><ol id="solar-comparison-list" class="solar-comparison-list" aria-label="비교할 완료 모델"></ol><div id="solar-comparison-result" class="solar-comparison-result"></div>`;
 document.querySelector('#mesh-solar-workspace').append(section);
 const pdfButton=document.createElement('button');pdfButton.id='solar-comparison-pdf';pdfButton.className='secondary';pdfButton.textContent='비교 PDF ↓';pdfButton.disabled=true;section.querySelector('#solar-comparison-json').parentNode.append(pdfButton);
 const $=id=>section.querySelector('#solar-comparison-'+id);
 let selected=[],version=0,result=null,pending=false,pdfPending=false,pdfTicket=0;
 const selectionKey=()=>JSON.stringify({job_ids:selected.map(x=>x.id),goal:$('goal').value});
 function refresh(){const current=meshSolarSnapshot();$('add').disabled=!current||!uuid.test(current.id)||selected.some(x=>x.id===current.id)||selected.length>=4;$('run').disabled=pending||selected.length<2;$('json').disabled=!result;$('pdf').disabled=!result||pdfPending;}
 function changed(){version++;pending=false;result=null;$('result').innerHTML='';$('state').textContent=selected.length<2?'완료된 일사 분석 2~4개 선택':'선택 모델 변경 · 비교 실행 필요';renderList();refresh();}
 function renderList(){
  $('list').innerHTML='';
  selected.forEach((item,i)=>{const row=document.createElement('li');row.className='solar-comparison-item';
   const text=document.createElement('span');text.textContent=`${i===0?'기준안':`비교안 ${i}`} · ${item.label} · 모델 ${item.revision_id.slice(0,8)}`;row.append(text);
   const base=document.createElement('button');base.type='button';base.className='secondary';base.textContent=i===0?'기준안':'기준안으로';base.disabled=i===0;base.setAttribute('aria-label',`${item.label} 기준안 지정`);base.addEventListener('click',()=>setBaseline(item.id));row.append(base);
   const remove=document.createElement('button');remove.type='button';remove.className='plain';remove.textContent='삭제';remove.setAttribute('aria-label',`${item.label} 비교 목록 삭제`);remove.addEventListener('click',()=>removeSelection(item.id));row.append(remove);$('list').append(row);
  });
 }
 function addCurrent(){const snapshot=meshSolarSnapshot();if(!snapshot||!uuid.test(snapshot.id))throw Error('현재 조건의 일사 분석 완료 후 추가 가능');if(selected.some(x=>x.id===snapshot.id))return;if(selected.length>=4)throw Error('최대 4개 모델 비교 가능');selected.push({id:snapshot.id,revision_id:snapshot.revision_id,label:solarGeometryLabel(ctx.params())});changed();}
 function removeSelection(id){if(!selected.some(x=>x.id===id))return;selected=selected.filter(x=>x.id!==id);changed();}
 function setBaseline(id){const i=selected.findIndex(x=>x.id===id);if(i<=0)return;selected.unshift(...selected.splice(i,1));changed();}
 async function compare(){
  if(selected.length<2||selected.length>4)throw Error('완료된 일사 분석 2~4개 선택 필요');
  const captured=selectionKey(),ticket=++version;pending=true;result=null;$('result').innerHTML='';$('state').textContent='선택 모델의 계산 근거 확인 중';refresh();
  try{const response=await ctx.api('/api/simulation/solar-comparison',JSON.parse(captured));if(ticket!==version||captured!==selectionKey())return;
   if(response.status!=='succeeded'||!response.comparable)throw Error('동일 계산 조건의 모델 비교 필요');
   result=response;$('result').innerHTML=renderSolarComparison(response);$('state').textContent=`선택 모델 ${response.rows.length}개 비교 완료`;
  }catch(error){if(ticket!==version||captured!==selectionKey())return;$('state').textContent='비교 중단 · 계산 조건 확인 필요';throw error;
  }finally{if(ticket===version){pending=false;refresh();}}
 }
 // Shared ctx.bind unconditionally enables a button in finally; these controls
 // must instead keep their selection-dependent disabled state after each action.
 const bind=(id,fn)=>$(id).addEventListener('click',async()=>{try{await fn();}catch(error){ctx.error(error);}finally{refresh();}});
 bind('add',addCurrent);bind('run',compare);
 bind('json',()=>{if(!result)throw Error('선택 모델 비교 완료 후 저장 가능');const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'})),a=document.createElement('a');a.href=url;a.download='modular-solar-comparison.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);});
 bind('pdf',async()=>{
  if(!result)throw Error('선택 모델 비교 완료 후 저장 가능');if(pdfPending)return;
  const captured=selectionKey(),revision=version,ticket=++pdfTicket;pdfPending=true;refresh();
  const unchanged=()=>ticket===pdfTicket&&revision===version&&captured===selectionKey()&&!!result;
  try{const token=sessionStorage.getItem('gyeop-api-key'),headers={'Content-Type':'application/json'};if(token)headers['X-API-Key']=token;
   const response=await fetch('/api/simulation/solar-comparison/pdf',{method:'POST',headers,body:captured});
   if(!unchanged())return;
   if(!response.ok){let detail;try{detail=(await response.json()).detail;}catch{}throw Error(typeof detail==='string'?detail:'비교 PDF 생성 실패');}
   if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('비교 PDF 응답 형식 확인 필요');
   const blob=await response.blob();if(!unchanged())return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='modular-solar-comparison.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
  }catch(error){if(unchanged())throw error;}finally{if(ticket===pdfTicket)pdfPending=false;}
 });
 $('goal').addEventListener('change',changed);for(const event of ['design-values','design-invalidated','design-evaluated'])window.addEventListener(event,refresh);document.querySelector('#mesh-solar-grid')?.addEventListener('change',refresh);refresh();
 return{refresh,addCurrent,remove:removeSelection,setBaseline,compare,selection:()=>selected.map(x=>({...x}))};
}
