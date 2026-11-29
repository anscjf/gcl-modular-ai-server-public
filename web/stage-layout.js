import {analyseEnvironment} from './environment-workspace.js';
import {femSnapshot} from './fem-workspace.js';
import {cfdSnapshot} from './cfd-workspace.js';
import {meshSolarSnapshot} from './mesh-solar-workspace.js';
import {currentRenderImageSnapshot as renderSnapshot} from './render-export.js';
import {mountVerificationBoard} from './verification-board.js';
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function mountStageLayouts(ctx){
 // Site-specific composition: map left, compact inputs and graphs right, detail below.
 const siteContext=document.querySelector('#place-context-output').closest('.analysis-summary');
 $('#site-context-panel').append(siteContext);
 const settings=document.createElement('section');settings.className='site-settings';
 settings.innerHTML='<div class="panel-heading"><h2>상세 조건</h2></div>';
 document.querySelectorAll('.site-config>details,.site-config>.environment-inputs,.site-config>.weather-stamp').forEach(el=>settings.append(el));
 $('#site-analytics').prepend(settings);
 document.querySelector('.canvas-column').append(document.querySelector('.site-overview'));
 document.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>ctx.stage(b.dataset.go));
 const safeSnapshot=read=>{try{return read();}catch{return null;}};
 mountVerificationBoard(ctx,()=>({fem:safeSnapshot(femSnapshot),cfd:safeSnapshot(cfdSnapshot),solar:safeSnapshot(meshSolarSnapshot),render:safeSnapshot(renderSnapshot)}));
 window.addEventListener('environment-analysed',()=>{$('#review-environment-output').innerHTML=$('#environment-output').innerHTML;});
 window.addEventListener('design-invalidated',()=>{$('#review-environment-output').innerHTML='<p class="subtle">조건 변경 · 환경 검토 재계산 필요</p>';});
 ctx.bind('#review-environment-run',analyseEnvironment);
 let readings=[];
 window.addEventListener('observation-recorded',e=>{
   const d=e.detail;readings=readings.filter(x=>x.context===d.context);readings.unshift(d);readings=readings.slice(0,40);
   const r=d.reading,a=d.assessment;
   $('#observation-summary').innerHTML=[['최근 실내온도',r.indoor_c,'°C'],['최근 실내습도',r.indoor_rh,'%'],['표면온도 여유',a.margin_c,'°C']].map(([label,value,unit])=>`<div><span>${label}</span><strong>${esc(value)}<small>${unit}</small></strong></div>`).join('');
   $('#observation-table').innerHTML='<table><thead><tr><th>기록 시각</th><th>실내온도</th><th>습도</th><th>표면온도</th><th>결로 여유</th></tr></thead><tbody>'+readings.map(({reading:r,assessment:a})=>`<tr><td>${esc(new Date(r.measured_at).toLocaleTimeString('ko-KR'))}</td><td>${r.indoor_c} °C</td><td>${r.indoor_rh}%</td><td>${r.surface_c} °C</td><td>${a.margin_c} °C</td></tr>`).join('')+'</tbody></table>';
 });
}
