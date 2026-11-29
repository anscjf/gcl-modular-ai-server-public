const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = (v, d=1) => Number(v).toLocaleString('ko-KR',{maximumFractionDigits:d});
const names = {roof_profile:'지붕 형태',facade_pattern:'외피 형태',roof_slope_deg:'지붕 경사',porosity_pct:'외피 개구율',projection_m:'차양 돌출',drop_m:'차양 낙차',azimuth_deg:'주 창 방위각',erv_efficiency:'열회수 효율',occupants_per_classroom:'교실당 인원',wall_u:'외벽 U값',window_shgc:'창 SHGC',budget_krw:'예산',setback_m:'이격거리'};
const shapeNames={roof_profile:{stepped:'단차형',mono:'편경사',butterfly:'버터플라이',sawtooth:'톱니형'},facade_pattern:{triangular:'삼각 패널',vertical_fins:'수직 핀'}};
const displayValue=(field,value)=>shapeNames[field]?.[value]??num(value,3);
const stable=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const publicFields=new Set(['azimuth_deg','projection_m','drop_m','roof_slope_deg','porosity_pct','roof_profile','facade_pattern','erv_efficiency','latitude','longitude','occupants_per_classroom','wall_u','window_shgc','obstruction_altitude_deg','budget_krw','wind_speed_m_s','wind_from_deg','site_width_m','site_depth_m','setback_m']);
async function requestHash(body){
  const bytes=new TextEncoder().encode(JSON.stringify(body));
  return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(n=>n.toString(16).padStart(2,'0')).join('');
}
function checkPublicReview(result,body,hash){
  if(result?.storage!=='stateless'||result.id!==null||result.mode!=='demo'||result.usage?.provider_calls!==0||result.demo?.language_model_used!==false||result.request_body_sha256!==hash||stable(result.baseline?.parameters)!==stable(body.parameters))throw Error('수정안의 입력 조건 불일치 · 재검토 필요');
  if(!Array.isArray(result.changes)||!Array.isArray(result.blocked_reasons)||typeof result.can_apply!=='boolean'||result.constraints?.preserve_budget!==body.preserve_budget||!Array.isArray(result.constraints?.locked_fields)||body.locked_fields.some(field=>!result.constraints.locked_fields.includes(field)))throw Error('수정안의 고정 조건 불일치 · 재검토 필요');
  const expected={...body.parameters},seen=new Set();
  for(const change of result.changes){
    if(!publicFields.has(change.field)||seen.has(change.field)||expected[change.field]!==change.before||body.locked_fields.includes(change.field)||(change.field==='budget_krw'&&body.preserve_budget))throw Error('수정 범위 불일치 · 재검토 필요');
    seen.add(change.field);expected[change.field]=change.after;
  }
  if(stable(expected)!==stable(result.proposed?.parameters)||(result.can_apply&&result.blocked_reasons.length))throw Error('검토한 변경값 불일치 · 재검토 필요');
  return expected;
}

export function mountDesignConversation(ctx, parcelState) {
  let parent = null, proposal = null, previous = null, generation = 0, requestPending = false;
  const history = [];
  const publicVisitor=()=>ctx.state.capabilities?.public_demo===true&&!globalThis.sessionStorage?.getItem('gyeop-api-key');
  const input = $('#design-prompt');
  $('#search-ai').insertAdjacentHTML('beforebegin', `<div class="frame-preservation"><span aria-hidden="true">◇</span><div>기본 골조 유지<small>모듈 치수·기둥·보·접합부 고정</small></div></div>
    <details><summary>고정할 설계 조건</summary>
      ${[['azimuth_deg','방위각'],['projection_m','차양 돌출'],['drop_m','차양 낙차'],['roof_profile','지붕 형태'],['roof_slope_deg','지붕 경사'],['facade_pattern','외피 형태'],['porosity_pct','외피 개구율'],['erv_efficiency','열회수 효율']].map(([field,label])=>`<label class="research-check"><span>${label} 고정</span><input type="checkbox" data-lock="${field}"></label>`).join('')}
    </details>
    <label class="research-check"><span>예산 유지</span><input id="copilot-budget" type="checkbox"></label>
    <p class="conversation-help">미산정 품목이 있으면 반영 보류. 예산 상한 입력 시 체크 여부와 관계없이 예산 검토 필요.</p>
    <button class="primary" id="copilot-run">수정안 검토 <span>↗</span></button>
    <div id="copilot-output" aria-live="polite"></div>
    <details class="conversation-history"><summary>대화·수정 기록 <span id="conversation-count">0</span></summary><ol id="conversation-log"></ol><button id="conversation-reset" class="text-link">새 대화</button></details>
    <details class="multi-search"><summary>여러 대안 동시 탐색</summary></details>`);
  $('.multi-search').append($('#search-ai'));
  $('#search-ai').className = 'secondary';
  $('.multi-search').insertAdjacentHTML('beforeend','<p class="subtle">학습 모델·다목적 탐색을 통한 후보 비교</p>');
  $('#assistant>p.subtle')?.remove();
  input.placeholder = '예: 골조 유지, 지붕 톱니형, 외피 수직 핀';
  function snapshot() {
    const {prompt, ...parameters} = ctx.params();
    return JSON.stringify({parameters, rates:ctx.rates(), parcel:parcelState()});
  }
  const restoreSnapshot=()=>JSON.stringify({parameters:ctx.params(),rates:ctx.rates(),parcel:parcelState()});
  function constraints(){return JSON.stringify({preserve_budget:$('#copilot-budget').checked,locked_fields:[...document.querySelectorAll('[data-lock]:checked')].map(x=>x.dataset.lock).sort()});}
  function addRecord(request, result) {
    history.push({request, result});
    if (history.length > 20) history.shift();
    $('#conversation-count').textContent = history.length;
    $('#conversation-log').innerHTML = history.map((h,i)=>`<li><span>${String(i+1).padStart(2,'0')}</span><div><p>${esc(h.request)}</p><small>${esc(h.result)}</small></div></li>`).join('');
  }
  $('#conversation-reset').onclick = () => {
    generation++;
    requestPending=false;
    parent = proposal = previous = null;
    history.length = 0;
    $('#conversation-log').innerHTML = '';
    $('#conversation-count').textContent = '0';
    $('#copilot-output').innerHTML = '';
    input.value = '';
    input.focus();
    ctx.toast('현재 설계 조건에서 새 대화 시작');
  };
  ctx.bind('#copilot-run', async () => {
    const request = input.value.trim();
    if (!request) throw Error('수정할 내용 입력 필요');
    const isPublic=publicVisitor();
    if(isPublic&&(ctx.state.spatialPlan||ctx.state.directEdits?.length))throw Error('현재 공간 배치는 공간 설계에서 수정 가능');
    const requestGeneration=++generation;proposal=null;requestPending=true;
    const baseline = ctx.params(), captured = snapshot(),constraintSnapshot=constraints();
    const parentId = !isPublic && parent && parent.snapshot === captured ? parent.id : null;
    $('#copilot-output').innerHTML = '<p class="subtle">요구 조건 해석 · 성능·비용 재계산 중</p>';
    try {
      const requestBody={
        request, parameters:baseline, rates:ctx.rates(), parcel_context:parcelState(),
        research_id:isPublic?null:ctx.state.research_id || null, parent_proposal_id:parentId,
        preserve_budget:$('#copilot-budget').checked,
        locked_fields:[...document.querySelectorAll('[data-lock]:checked')].map(x=>x.dataset.lock)
      };
      const submittedHash=isPublic?await requestHash(requestBody):null;
      const r = await ctx.api(isPublic?'/api/public/designs/proposal':'/api/copilot/proposals',requestBody,isPublic?{mode:'demo'}:{});
      if(isPublic)checkPublicReview(r,requestBody,submittedHash);
      if(requestGeneration!==generation)return;
      requestPending=false;
      if (captured !== snapshot() || request !== input.value.trim() || constraintSnapshot!==constraints()) {
        $('#copilot-output').innerHTML = '<p class="subtle">입력 변경 감지 · 현재 조건으로 재검토 필요</p>';
        return;
      }
      proposal = r;
      const sign = v => (v>0?'+':'') + num(v);
      const unmodelled=r.validation?.performance_comparison==='unmodelled';
      const partialCost=r.validation?.cost_comparison==='partial'||r.deltas.total_krw===null;
      $('#copilot-output').innerHTML = `
        <div class="conversation-response"><strong>${esc(r.title || '수정안 검토')}</strong><small>${parentId?'이전 반영안 기준':'현재 설계 기준'} · ${esc(r.model)}</small></div>
        ${r.changes.map(c=>`<div class="copilot-change"><b>${esc(names[c.field]||c.field)} ${esc(displayValue(c.field,c.before))} → ${esc(displayValue(c.field,c.after))}</b><small>${esc(c.reason)}</small></div>`).join('')}
        <div class="copilot-stats"><div>기본형 연간 전력 차이<strong>${unmodelled?'효과 미평가':sign(r.deltas.annual_hvac_kwh)+' <small>kWh</small>'}</strong></div><div>비용 차이<strong>${partialCost?'미산정':sign(r.deltas.total_krw/10000)+' <small>만원</small>'}</strong></div><div>여름 차폐 ${unmodelled?'효과 미평가':sign(r.deltas.summer_shade_pct)+'%p'}</div><div>겨울 일사 ${unmodelled?'효과 미평가':sign(r.deltas.winter_admission_pct)+'%p'}</div></div>
        ${r.validation?.unmodelled_performance_fields?.length?'<p class="conversation-help">지붕·외피 형태, 경사·개구율의 에너지·환기 효과 미산정 · 위 수치에서 제외</p>':''}
        ${r.blocked_reasons.length?`<p class="result-note">반영 보류 · ${r.blocked_reasons.map(esc).join(' · ')}</p>`:''}
        ${r.unresolved.length?`<details><summary>추가 검토 ${r.unresolved.length}건</summary><p>${r.unresolved.map(esc).join('<br>')}</p></details>`:''}
        <button id="copilot-apply" class="secondary" ${r.can_apply?'':'disabled'}>검토한 수정안 반영 <span>→</span></button>
        <details><summary>검토 과정·근거</summary><p>${r.trace.map(t=>`${esc(t.label)} · ${esc(t.detail)}`).join('<br>')}</p></details>
        <p class="conversation-help">간이 열수지·가정 단가 기준 · ${r.elapsed_seconds}초</p>`;
      addRecord(request, r.can_apply ? '수정안 검토 완료 · 반영 대기' : '반영 보류 · 조건 재검토');
      ctx.bind('#copilot-apply', async () => {
        const reviewed=r,applySnapshot=snapshot(),applyConstraints=constraints(),applyRequest=input.value.trim();
        if(requestGeneration!==generation||captured!==applySnapshot||constraintSnapshot!==applyConstraints||request!==applyRequest){ctx.toast('검토 이후 조건 변경 · 수정안 재검토 필요');return;}
        if(!reviewed.can_apply||reviewed.blocked_reasons.length)throw Error('반영 보류 · 조건 재검토 필요');
        let applied;
        if(isPublic){
          if(!publicVisitor())throw Error('연결 상태 변경 · 수정안 재검토 필요');
          const parameters=checkPublicReview(reviewed,requestBody,submittedHash);
          applied=await ctx.api('/api/spatial/parameters',parameters,{mode:'demo'});
          if(stable(applied.parameters)!==stable(parameters))throw Error('검토한 변경값 불일치 · 재검토 필요');
        }else applied=await ctx.api(`/api/copilot/proposals/${reviewed.id}/apply`, {parameters:ctx.params(), rates:ctx.rates(), parcel_context:parcelState()});
        if(requestGeneration!==generation||applySnapshot!==snapshot()||applyConstraints!==constraints()||applyRequest!==input.value.trim()||proposal!==reviewed){
          ctx.toast('요청 시점 수정안 승인 기록 완료 · 이후 편집 유지, 현재 화면 미반영');return;
        }
        const previousParent=parent;
        ctx.invalidate();
        ctx.setParams(applied.parameters);
        ctx.metrics(reviewed.proposed.metrics);
        ctx.state.copilot_id = isPublic?null:reviewed.id;
        ctx.state.site = null;
        $('#site-result').innerHTML = '';
        parent = isPublic?null:{id:reviewed.id, snapshot:snapshot()};
        previous = {parameters:baseline,parent:previousParent,appliedSnapshot:restoreSnapshot()};
        $('#copilot-output').innerHTML = '<p class="result-note">수정안 반영 완료 · 기본 골조 유지</p><button id="copilot-undo" class="text-link">이전 설계 조건으로 복원</button>';
        addRecord(request, '반영 완료 · 설계 조건 갱신');
        ctx.bind('#copilot-undo', async () => {
          const restore = previous;
          if (!restore) return;
          if(restore.appliedSnapshot!==restoreSnapshot()){
            const button=$('#copilot-undo');if(button){button.disabled=true;button.textContent='후속 편집 있음 · 복원 보류';}
            ctx.toast('후속 편집 유지 · 형상 변경은 실행취소에서 검토 가능');return;
          }
          ctx.invalidate(); ctx.setParams(restore.parameters);
          parent = restore.parent; previous = null;
          const restoreGeneration=++generation,restoredSnapshot=restoreSnapshot();
          try{await ctx.evaluate();}catch(error){if(restoreGeneration!==generation||restoredSnapshot!==restoreSnapshot())return;throw error;}
          if(restoreGeneration!==generation||restoredSnapshot!==restoreSnapshot())return;
          $('#copilot-output').innerHTML = '<p class="result-note">이전 설계 조건 복원 완료</p>';
          addRecord('이전 설계 조건으로 복원', '복원 완료 · 성능 재계산');
        });
        input.placeholder = '이어지는 수정 요청 입력';
        // The prompt is conversational text, not a changed geometry condition.
        ctx.toast('수정안 반영 완료'); ctx.log('대화 수정안 반영 · 골조 보존');
        input.focus();
      });
    } catch(e) {
      if(requestGeneration!==generation)return;
      requestPending=false;
      $('#copilot-output').innerHTML = '<p class="subtle">수정안 검토 중단 · 입력 조건 또는 연결 상태 확인</p>';
      throw e;
    }
  });
  input.addEventListener('keydown', e => {if ((e.ctrlKey||e.metaKey)&&e.key==='Enter') {e.preventDefault();if(!$('#copilot-run').disabled)$('#copilot-run').click();}});
  window.addEventListener('design-invalidated', () => {
    generation++;
    if(requestPending){requestPending=false;$('#copilot-output').innerHTML='<p class="subtle">조건 변경 · 현재 조건으로 재검토 필요</p>';}
    if ($('#copilot-apply')) {$('#copilot-apply').disabled=true;$('#copilot-apply').textContent='조건 변경 · 재검토 필요';}
    if ($('#copilot-undo')) {$('#copilot-undo').disabled=true;$('#copilot-undo').textContent='후속 편집 있음 · 복원 보류';}
  });
  window.addEventListener('design-draft-changed', () => {
    if ($('#copilot-apply')) {$('#copilot-apply').disabled=true;$('#copilot-apply').textContent='요청 변경 · 재검토 필요';}
  });
  document.querySelectorAll('[data-lock],#copilot-budget').forEach(el=>el.addEventListener('change',()=>{
    if($('#copilot-apply')){$('#copilot-apply').disabled=true;$('#copilot-apply').textContent='고정 조건 변경 · 재검토 필요';}
  }));
}
