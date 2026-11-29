import {environmentState,siteEvidenceSnapshot} from './environment-workspace.js';
import {femSnapshot} from './fem-workspace.js';
import {cfdSnapshot} from './cfd-workspace.js';
import {renderSnapshot} from './render-export.js';
import {meshSolarSnapshot} from './mesh-solar-workspace.js';
import {spatialParcelPayload} from './scene-contract.js';
/** PDF exports use the same current design and parcel as the workspace. */
let reportContext, getParcel, previewUrl, previewGeneration=0;
export function currentObservation(ctx=reportContext) {
  const saved=ctx?.state.last_telemetry;
  if(!saved)return null;
  const p=ctx.params(),context=JSON.stringify({name:document.querySelector('#project-name').value,layout:p.layout,latitude:p.latitude,longitude:p.longitude});
  if(ctx.state.telemetry_context!==context)return null;
  const matches=[['indoor_c','op-temp'],['indoor_rh','op-rh'],['surface_c','op-surface']].every(([key,id])=>saved[key]===+document.getElementById(id).value);
  return matches?saved:null;
}
function reportPayload(kind) {
  if(reportContext.state.directEdits?.length)throw Error('부재 변형 후 보고서 재검토 필요. 현재 모델은 GLB 저장 가능');
  if(reportContext.state.spatialPlan){
    if(kind==='fem'){
      const fem=femSnapshot();
      if(fem?.geometry_mode!=='spatial'||!fem.input?.plan)throw Error('현재 배치의 구조 해석 후 PDF 저장 가능');
      return{analysis:fem.input,project_name:document.querySelector('#project-name').value};
    }
    return{...spatialParcelPayload(reportContext.params(),reportContext.state.spatialPlan,getParcel()||{}),project_name:document.querySelector('#project-name').value,direct_edits:[]};
  }
  const fem=femSnapshot();
  const visitor=reportContext.state.capabilities?.public_demo===true&&!sessionStorage.getItem('gyeop-api-key');
  if(kind==='design'&&!visitor&&!reportContext.state.revision)throw Error('현재 조건의 모델 생성 후 설계안 PDF 저장 가능');
  if(kind==='fem'&&!fem)throw Error('현재 조건의 구조 해석 후 PDF 저장 가능');
  return {kind, project_name: document.querySelector('#project-name').value,
    parameters: reportContext.params(), rates: reportContext.rates(), parcel_context: getParcel(),
    revision_id: visitor?null:reportContext.state.revision?.id || null,
    site_report_id:visitor?null:reportContext.state.site?.id||null,site_report_sha256:visitor?null:reportContext.state.site?.evidence_sha256||null,site_evidence:visitor?null:siteEvidenceSnapshot(),
    telemetry: currentObservation(),environment_conditions:environmentState(),
    fem_input:['fem','combined','verification'].includes(kind)?(fem?.input||null):null,
    cfd_result_id:!visitor&&['combined','verification'].includes(kind)?(cfdSnapshot()?.id||null):null,
    mesh_solar_result_id:!visitor&&['combined','verification'].includes(kind)?(meshSolarSnapshot()?.id||null):null,
    render_job_id:!visitor&&['design','combined','verification'].includes(kind)?(renderSnapshot()?.id||null):null};
}
async function requestPdf(payload) {
  const headers = {'Content-Type':'application/json', 'X-Gyeop-Mode':sessionStorage.getItem('gyeop-mode')||'demo'};
  const key=sessionStorage.getItem('gyeop-api-key'); if(key) headers['X-API-Key']=key;
  const response=await fetch(payload.analysis?'/api/spatial/fem/report':payload.plan?'/api/spatial/report':'/api/reports/pdf',{method:'POST',headers,body:JSON.stringify(payload)});
  if(!response.ok){const e=await response.json().catch(()=>({}));throw Error(typeof e.detail==='string'?e.detail:'보고서 생성 실패 · 입력 조건 확인 필요');}
  if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('PDF 응답 형식 확인 필요');
  return await response.blob();
}
function unchangedPayload(kind,snapshot){try{return snapshot===JSON.stringify(reportPayload(kind))}catch{return false}}
export async function previewReport(kind='combined') {
  const payload=reportPayload(kind),snapshot=JSON.stringify(payload),generation=++previewGeneration;
  const blob=await requestPdf(payload);
  if(generation!==previewGeneration)return;
  if(!unchangedPayload(kind,snapshot)){reportContext.toast('조건 변경 · 현재 조건으로 보고서 재생성 필요');return;}
  if(previewUrl)URL.revokeObjectURL(previewUrl);
  previewUrl=URL.createObjectURL(blob);
  const frame=document.querySelector('#report-frame');
  frame.removeAttribute('srcdoc'); frame.src=previewUrl;
  document.querySelector('#report-dialog').showModal();
}
export function mountReportDownloads(ctx, parcelState) {
  reportContext=ctx; getParcel=parcelState;
  const section = document.createElement('section');
  section.className = 'report-downloads';
  section.setAttribute('aria-labelledby', 'report-download-title');
  section.innerHTML = `<h3 id="report-download-title">보고서 내려받기</h3>
    <button data-report="analysis">부지·환경 분석<span>PDF ↓</span></button>
    <button data-report="design">설계안<span>PDF ↓</span></button>
    <button data-report="verification">설계 검증 결과<span>PDF ↓</span></button>
    <button data-report="fem">구조 해석 결과<span>PDF ↓</span></button>
    <button data-report="combined">종합 검토서<span>PDF ↓</span></button>
    <p>현재 조건 기준 재계산 · 배치도 및 검토 근거 포함</p>
    <p id="report-export-status" role="status" aria-live="polite"></p>`;
  document.querySelector('.review-delivery').append(section);
  const siteButton = document.createElement('button');
  siteButton.className = 'secondary';
  siteButton.id = 'download-site-pdf';
  siteButton.innerHTML = '부지 분석 PDF <span>↓</span>';
  document.querySelector('.site-config').append(siteButton);
  async function exportReport(kind) {
    const status = document.querySelector('#report-export-status');
    const payload = reportPayload(kind);
    const snapshot = JSON.stringify(payload);
    status.textContent = '현재 조건 재계산 · PDF 편집 중';
    try {
      const blob = await requestPdf(payload);
      const changed = !unchangedPayload(kind,snapshot);
      const a = document.createElement('a');
      const url = URL.createObjectURL(blob);
      a.href = url;
      a.download = `gyeop-${kind}-${new Date().toISOString().slice(0,10)}.pdf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      status.textContent = changed ? '다운로드 완료 · 요청 시점 조건 기준, 이후 변경 사항 미포함' : 'PDF 다운로드 완료';
      ctx.toast(status.textContent);
      ctx.log(`${{analysis:'부지·환경 분석', design:'설계안', verification:'설계 검증 결과', fem:'구조 해석 결과', combined:'종합 검토서'}[kind]} PDF 생성 완료`);
    } catch (e) {
      status.textContent = '보고서 생성 실패 · 다시 실행 가능';
      throw e;
    }
  }
  section.querySelectorAll('[data-report]').forEach(button => {
    button.id = 'download-pdf-' + button.dataset.report;
    ctx.bind('#' + button.id, () => exportReport(button.dataset.report));
  });
  ctx.bind('#download-site-pdf', () => exportReport('analysis'));
}
