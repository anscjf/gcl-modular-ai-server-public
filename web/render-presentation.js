import {currentRenderImageSnapshot as renderSnapshot} from './render-export.js';

// The editor and the actual Cycles image share one viewing area. The WebGL
// canvas keeps its dimensions when covered, preserving the captured camera.
export function mountRenderPresentation(ctx){
 const q=s=>document.querySelector(s), stage=q('.model-stage'), viewport=q('#viewport');
 const figure=q('#render-export-figure'), image=q('#render-export-image');
 const sourceStatus=q('#render-export-state'), sourceSave=q('#render-export-save');
 if(!stage||!viewport||!figure||!sourceStatus)return;
 const tabs=document.createElement('div');tabs.className='model-display-tabs';
 tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','설계 화면');
 tabs.innerHTML='<button id="model-display-edit" role="tab" aria-selected="true" aria-controls="viewport" type="button">3D 편집</button><button id="model-display-render" role="tab" aria-selected="false" aria-controls="model-render-pane" tabindex="-1" type="button">렌더 이미지<span id="model-render-ready" hidden>완료</span></button>';
 q('.model-header').append(tabs);
 const surface=document.createElement('div');surface.className='model-surface';
 viewport.before(surface);surface.append(viewport);
 const pane=document.createElement('section');pane.id='model-render-pane';pane.hidden=true;
 pane.setAttribute('role','tabpanel');pane.setAttribute('aria-labelledby','model-display-render');
 pane.innerHTML='<div id="model-render-empty"><strong>렌더 이미지</strong><p id="model-render-message" role="status">현재 설계의 고화질 이미지 생성</p><button id="model-render-start" class="primary" type="button">렌더 생성</button></div><p id="model-render-stale" role="status" hidden>조건 변경 · 이전 렌더 이미지</p>';
 pane.append(figure);surface.append(pane);
 viewport.setAttribute('role','tabpanel');viewport.setAttribute('aria-labelledby','model-display-edit');
 const edit=q('#model-display-edit'),render=q('#model-display-render'),empty=q('#model-render-empty');
 const message=q('#model-render-message'),start=q('#model-render-start'),stale=q('#model-render-stale');
 let mode='edit', hasImage=false, valid=false,designKey=JSON.stringify(ctx.params()),observedSrc=null,imageState='empty';
 function setMode(next,focus=false){
  const active=document.activeElement;
  const losingFocus=next==='edit'?pane.contains(active):[viewport,...stage.querySelectorAll('.model-tools,.part-inspector,.layer-drawer,.canvas-foot,.design-history')].some(el=>el.contains(active));
  mode=next;stage.dataset.display=mode;pane.hidden=mode!=='render';
  // Visibility, rather than display:none, keeps the Three.js renderer size.
  viewport.style.visibility=mode==='render'?'hidden':'';viewport.inert=mode==='render';
  viewport.setAttribute('aria-hidden',String(mode==='render'));
  for(const [button,name] of [[edit,'edit'],[render,'render']]){
   button.setAttribute('aria-selected',String(mode===name));button.tabIndex=mode===name?0:-1;
  }
  if(focus||losingFocus)(mode==='edit'?edit:render).focus();
 }
 function sync(){
  const src=image.getAttribute('src');
  if(src!==observedSrc){observedSrc=src;imageState=src?'loading':'empty';}
  if(src&&image.complete)imageState=image.naturalWidth>0?'ready':'failed';
  hasImage=!figure.hidden&&!!src;valid=hasImage&&!!renderSnapshot();
  empty.hidden=hasImage&&imageState==='ready';stale.hidden=!hasImage||valid;
  empty.classList.toggle('over-image',hasImage);pane.dataset.imageState=imageState;
  pane.classList.toggle('is-stale',hasImage&&!valid);
  q('#model-render-ready').hidden=!valid||imageState!=='ready';
  message.textContent=hasImage?(imageState==='failed'?'이미지 표시 실패 · PNG 저장 또는 다시 표시':imageState==='loading'?'렌더 이미지 표시 중':sourceStatus.textContent):sourceStatus.textContent==='생성 전'?'현재 설계의 고화질 이미지 생성':sourceStatus.textContent;
  const busy=q('#render-export-run').disabled;
  start.hidden=hasImage&&imageState==='loading';start.disabled=hasImage&&imageState==='failed'?false:busy;
  start.textContent=hasImage&&imageState==='failed'?'다시 표시':busy?'이미지 생성 중':'렌더 생성';
  pane.setAttribute('aria-busy',String(busy));
  if((empty.hidden&&empty.contains(document.activeElement))||(figure.hidden&&figure.contains(document.activeElement)))render.focus();
 }
 edit.addEventListener('click',()=>setMode('edit'));
 render.addEventListener('click',()=>{sync();setMode('render');});
 tabs.addEventListener('keydown',event=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
  event.preventDefault();setMode(event.key==='Home'?'edit':event.key==='End'?'render':mode==='edit'?'render':'edit',true);
 });
 start.addEventListener('click',()=>{
  if(hasImage&&imageState==='failed'){
   const src=image.getAttribute('src');imageState='loading';image.removeAttribute('src');image.src=src;sync();return;
  }
  q('#render-export-run').click();
 });
 image.addEventListener('load',sync);
 image.addEventListener('error',()=>{imageState='failed';sync();});
 q('#render-export-run').addEventListener('click',()=>{sync();setMode('render');});
 // A completed background job never steals focus or changes the active page.
 window.addEventListener('render-completed',sync);
 const onDesignChange=()=>{const next=JSON.stringify(ctx.params()),changed=next!==designKey;designKey=next;sync();if(mode==='render'&&changed)setMode('edit');};
 for(const name of ['design-values','design-invalidated'])window.addEventListener(name,onDesignChange);
 for(const name of ['model-direct-edit','spatial-plan-changed'])window.addEventListener(name,()=>{sync();if(mode==='render')setMode('edit');});
 for(const id of ['render-lighting','render-quality','render-direction','render-elevation','render-exposure','render-finish']){
  const control=q('#'+id);if(control)control.addEventListener(control.type==='range'?'input':'change',()=>setMode('edit'));
 }
 const observer=new MutationObserver(sync);
 observer.observe(sourceStatus,{childList:true,subtree:true,characterData:true});
 observer.observe(figure,{attributes:true,attributeFilter:['hidden']});
 observer.observe(image,{attributes:true,attributeFilter:['src']});
 observer.observe(sourceSave,{attributes:true,attributeFilter:['disabled']});
 observer.observe(q('#render-export-run'),{attributes:true,attributeFilter:['disabled']});
 setMode('edit');sync();
 return{sync,setMode,disconnect:()=>observer.disconnect()};
}
