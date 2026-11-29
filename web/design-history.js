// Parameter history, not a copy of model meshes or analysis results.
export const GEOMETRY_FIELDS=Object.freeze(['layout','roof_profile','facade_pattern','azimuth_deg','projection_m','drop_m','roof_slope_deg','porosity_pct']);
const defaults={layout:'two',roof_profile:'stepped',facade_pattern:'triangular',azimuth_deg:180,projection_m:.85,drop_m:.1,roof_slope_deg:9.62,porosity_pct:43.6};
export function geometrySnapshot(parameters){
 const result=Object.fromEntries(GEOMETRY_FIELDS.map(key=>[key,parameters[key]??defaults[key]]));
 if(Object.values(result).some(v=>typeof v==='number'&&!Number.isFinite(v)))throw Error('형상 입력값 확인 필요');
 return Object.freeze(result);
}
export const geometryEqual=(a,b)=>GEOMETRY_FIELDS.every(key=>a[key]===b[key]);

export class DesignHistory{
 constructor(parameters,{limit=40,mergeMs=250,clock=()=>Date.now()}={}){
  this.limit=Math.max(2,Math.min(40,limit));this.mergeMs=mergeMs;this.clock=clock;
  this.entries=[{snapshot:geometrySnapshot(parameters),at:-Infinity,group:null,continuous:false}];this.index=0;
 }
 get canUndo(){return this.index>0;}
 get canRedo(){return this.index<this.entries.length-1;}
 get current(){return this.entries[this.index].snapshot;}
 record(parameters,{continuous=false,group=null,transaction=false}={}){
  const snapshot=geometrySnapshot(parameters);if(geometryEqual(snapshot,this.current))return false;
  const at=this.clock(),previous=this.entries[this.index],branch=this.canRedo;
  if(branch)this.entries.splice(this.index+1);
  const entry={snapshot,at,group,continuous,transaction};
  const merge=group&&previous.group===group&&((continuous&&previous.continuous&&at-previous.at<=this.mergeMs)||(transaction&&previous.transaction));
  if(!branch&&this.index>0&&merge){
   this.entries[this.index]=entry;
   if(geometryEqual(snapshot,this.entries[this.index-1].snapshot)){this.entries.pop();this.index--;}
  }
  else{this.entries.push(entry);this.index++;}
  if(this.entries.length>this.limit){this.entries.shift();this.index--;}
  return true;
 }
 undo(){if(!this.canUndo)return null;this.index--;this.breakMerge();return this.current;}
 redo(){if(!this.canRedo)return null;this.index++;this.breakMerge();return this.current;}
 breakMerge(){this.entries[this.index].continuous=false;this.entries[this.index].transaction=false;}
}

export function applyGeometrySnapshot(ctx,snapshot){
 // setLayout synchronously changes state, then awaits a model load. Write the
 // rest of the target before yielding: a later user edit must never be replaced
 // by a continuation from this history operation.
 let layoutLoad;
 if(ctx.params().layout!==snapshot.layout)layoutLoad=ctx.setLayout(snapshot.layout);
 else ctx.invalidate();
 ctx.setParams({...ctx.params(),...geometrySnapshot(snapshot)});
 return Promise.all([Promise.resolve(layoutLoad),Promise.resolve(ctx.syncGeometry?.())]);
}

export function historyShortcut(event,{stage='design',dialogOpen=false}={}){
 if(stage!=='design'||dialogOpen||event.defaultPrevented||event.isComposing||event.repeat||event.altKey||!(event.ctrlKey||event.metaKey))return null;
 const target=event.target;
 if(target?.isContentEditable||target?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"]),dialog,[role="dialog"]'))return null;
 const key=event.key.toLowerCase();
 return key==='z'?(event.shiftKey?'redo':'undo'):key==='y'&&!event.shiftKey?'redo':null;
}

export function mountDesignHistory(ctx){
 const toolbar=document.querySelector('.model-tools');if(!toolbar||document.querySelector('#design-history'))return null;
 const history=new DesignHistory(ctx.params()),host=document.createElement('div');host.id='design-history';host.className='design-history';host.setAttribute('role','group');host.setAttribute('aria-label','형상 편집 이력');
 host.innerHTML='<button type="button" id="design-undo" title="실행취소 · Ctrl+Z" aria-keyshortcuts="Control+Z Meta+Z" disabled><span aria-hidden="true">↶</span> 실행취소</button><button type="button" id="design-redo" title="다시실행 · Ctrl+Y" aria-keyshortcuts="Control+Y Meta+Shift+Z" disabled><span aria-hidden="true">↷</span> 다시실행</button><span id="design-history-status" role="status" aria-live="polite">편집 이력 없음</span>';
 const footer=document.querySelector('.canvas-foot');if(footer)footer.insertAdjacentElement('afterend',host);else toolbar.insertAdjacentElement('afterend',host);
 const undo=host.querySelector('#design-undo'),redo=host.querySelector('#design-redo'),status=host.querySelector('#design-history-status');
 let replaying=false,scheduled=false,destroyed=false,generation=0,action=0,mode={continuous:false,group:null},message='';
 const update=()=>{undo.disabled=!history.canUndo;redo.disabled=!history.canRedo;status.textContent=message||(history.entries.length===1?'편집 이력 없음':`편집 이력 ${history.index} / ${history.entries.length-1}`);};
 const capture=()=>{
  scheduled=false;if(replaying||destroyed)return;
  try{if(history.record(ctx.params(),mode)){generation++;message='';update();}}catch{/* Invalid number input is not a restorable geometry state. */}
 };
 const schedule=()=>{if(replaying||scheduled||destroyed)return;scheduled=true;queueMicrotask(()=>{if(scheduled)capture()});};
 const trackInput=event=>{
  const target=event.target;
  // This capture listener runs before range handlers write parameters. The
  // microtask samples all synchronous edits once, including exact-value fields.
  if(target?.matches?.('#parameters input[type="range"]')&&['azimuth','projection','drop','roof-slope','porosity'].includes(target.id))mode={continuous:true,group:target.id};
  else mode={continuous:false,group:null};
  schedule();
 };
 const discrete=event=>{history.breakMerge();mode=event.target?.closest?.('[id^="preset-apply-"],[data-restore],[data-study],[data-option] button')?{transaction:true,group:`action-${++action}`}:{continuous:false,group:null};schedule();};
 const step=async direction=>{
  capture();const snapshot=history[direction]();if(!snapshot){update();return false;}
  const token=++generation;replaying=true;message=direction==='undo'?'실행취소 · 모델 반영 중':'다시실행 · 모델 반영 중';update();
  let completion;
  try{completion=applyGeometrySnapshot(ctx,snapshot);}
  catch(error){completion=Promise.reject(error);}
  finally{replaying=false;mode={continuous:false,group:null};}
  try{await completion;if(token===generation&&geometryEqual(geometrySnapshot(ctx.params()),snapshot)){message=direction==='undo'?'실행취소 완료 · 재검토 필요':'다시실행 완료 · 재검토 필요';update();}return true;}
  catch(error){if(token===generation){message='조건 복원 · 모델 재로드 필요';update();ctx.error(error);}return false;}
 };
 undo.onclick=()=>{void step('undo');};redo.onclick=()=>{void step('redo');};
 const keydown=event=>{
  const direction=historyShortcut(event,{stage:document.body.dataset.stage,dialogOpen:!!document.querySelector('dialog[open],[role="dialog"][aria-modal="true"]')});
  if(!direction)return;
  capture();if(!(direction==='undo'?history.canUndo:history.canRedo))return;
  event.preventDefault();void step(direction);
 };
 window.addEventListener('design-values',schedule);window.addEventListener('design-invalidated',schedule);
 document.addEventListener('input',trackInput,true);document.addEventListener('change',trackInput,true);document.addEventListener('click',discrete,true);document.addEventListener('keydown',keydown);
 update();
 return {history,undo:()=>step('undo'),redo:()=>step('redo'),destroy(){destroyed=true;window.removeEventListener('design-values',schedule);window.removeEventListener('design-invalidated',schedule);document.removeEventListener('input',trackInput,true);document.removeEventListener('change',trackInput,true);document.removeEventListener('click',discrete,true);document.removeEventListener('keydown',keydown);host.remove();}};
}
