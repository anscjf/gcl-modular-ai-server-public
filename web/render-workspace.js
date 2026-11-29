import {captureCurrentViewer} from './capture-current-viewer.js';
import {exportCurrentModel} from './browser-model-export.js';
const $=s=>document.querySelector(s);
export function mountRenderWorkspace(ctx){
 const section=document.createElement('details');section.className='render-settings';
 section.open=true;
 section.innerHTML=`<summary>재질·조명</summary><div class="render-controls"><label>조명<select id="render-lighting"><option value="daylight">자연광</option><option value="studio">스튜디오</option><option value="warm">따뜻한 자연광</option></select></label><label>미리보기 품질<select id="render-quality"><option value="standard">표준</option><option value="high">고화질</option></select></label><label>조명 방향<output id="render-direction-value">35°</output><input id="render-direction" type="range" min="0" max="360" value="35"></label><label>조명 높이<output id="render-elevation-value">48°</output><input id="render-elevation" type="range" min="10" max="80" value="48"></label><label>노출<output id="render-exposure-value">1.00</output><input id="render-exposure" type="range" min=".5" max="1.6" value="1" step=".01"></label><label>외피 마감<select id="render-finish"><option value="original">원본 재질</option><option value="ivory">아이보리 도장</option><option value="silver">실버 금속</option><option value="graphite">흑연색 도장</option></select></label></div><div class="render-actions"><button class="secondary" id="model-save-glb">모델 저장 <span>GLB ↓</span></button><button class="secondary" id="render-save">이미지 저장 <span>2K PNG ↓</span></button></div>`;
 $('.model-stage').insertAdjacentElement('afterend',section);
 function change(){const viewer=ctx.getViewer();if(!viewer)return;const direction=+$('#render-direction').value,elevation=+$('#render-elevation').value,exposure=+$('#render-exposure').value;$('#render-direction-value').textContent=direction+'°';$('#render-elevation-value').textContent=elevation+'°';$('#render-exposure-value').textContent=exposure.toFixed(2);viewer.setRenderSettings({direction,elevation,exposure,quality:$('#render-quality').value,lighting:$('#render-lighting').value});viewer.setFinish($('#render-finish').value);}
 for(const id of ['render-direction','render-elevation','render-exposure'])$('#'+id).addEventListener('input',change);
 for(const id of ['render-lighting','render-quality','render-finish'])$('#'+id).addEventListener('change',change);
 window.addEventListener('design-values',change);
 window.addEventListener('geometry-status',e=>{if(e.detail.status==='ready')change();});
 ctx.bind('#render-save',async()=>{const image=await captureCurrentViewer(ctx,{width:2048,beforeCapture:change});const a=document.createElement('a');a.href=image;a.download='gcl-modular-render.png';a.click();ctx.toast('이미지 저장');});
 ctx.bind('#model-save-glb',async()=>{
  const binary=await exportCurrentModel(ctx,{beforeExport:change}),url=URL.createObjectURL(new Blob([binary],{type:'model/gltf-binary'}));
  const a=document.createElement('a');a.href=url;a.download='gcl-modular-'+ctx.params().layout+'.glb';
  try{document.body.append(a);a.click();ctx.toast('모델 저장');}
  finally{a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);}
 });
}
