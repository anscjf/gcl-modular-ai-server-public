import * as THREE from 'three';
import {TransformControls} from 'three/addons/controls/TransformControls.js';
import {TransformHistory,editableObject,objectIdentity,normalizeTransform,transformModes,validateObjectTransform} from './editor-transforms.js';

const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const labels={module:'모듈',skin:'외피·차양',roof:'지붕',structure:'주골조',frame:'외곽 골조',shell:'외벽',services:'설비',base:'기초',joints:'이음부',stairs:'계단'};
const number=value=>Number(value.toFixed(4));
const pose=object=>({position:object.position.clone(),quaternion:object.quaternion.clone(),scale:object.scale.clone()});

export function mountEditorWorkspace(ctx){
 const host=ctx.host||document.querySelector('#editor-workspace');if(!host)throw Error('모델 편집 패널 누락');
 host.innerHTML=`<div class="editor-heading"><h2>오브젝트</h2><span id="editor-count">—</span></div><div class="editor-search"><input id="editor-search" type="search" placeholder="부재 검색" aria-label="부재 검색"><select id="editor-layer" aria-label="부재 종류"><option value="">전체</option>${Object.entries(labels).map(([id,label])=>`<option value="${id}">${label}</option>`).join('')}</select></div><div id="editor-outliner" class="editor-outliner" role="listbox" aria-label="모델 부재"></div><div class="editor-selection"><strong id="editor-selected">선택 없음</strong><span id="editor-lock-state"></span></div><div class="editor-tool-row" role="group" aria-label="변형 도구"><button type="button" data-editor-mode="translate" aria-pressed="true" title="이동 G">이동</button><button type="button" data-editor-mode="rotate" aria-pressed="false" title="회전 R">회전</button><button type="button" data-editor-mode="scale" aria-pressed="false" title="크기 S">크기</button></div><fieldset id="editor-transform-fields" disabled>${[['position','이동','m',.01],['rotation','회전','°',1],['scale','배율','×',.05]].map(([key,label,unit,step])=>`<div class="editor-vector"><legend>${label} <span>${unit}</span></legend>${['X','Y','Z'].map((axis,i)=>`<label><span>${axis}</span><input data-editor-vector="${key}" data-axis="${i}" aria-label="${label} ${axis}" type="number" step="${step}" value="${key==='scale'?1:0}" ${key==='scale'?'min="0.1" max="10"':key==='position'?'min="-100" max="100"':'min="-36000" max="36000"'}></label>`).join('')}</div>`).join('')}</fieldset><div class="editor-snap"><label><input id="editor-snap" type="checkbox">스냅</label><select id="editor-snap-size" aria-label="이동 스냅 간격"><option value="0.1">100 mm</option><option value="0.25">250 mm</option><option value="0.5">500 mm</option><option value="1">1 m</option></select></div><div class="editor-history"><button id="editor-undo" type="button" title="되돌리기 Ctrl+Z" disabled>실행 취소</button><button id="editor-redo" type="button" title="다시 실행 Ctrl+Shift+Z" disabled>다시 실행</button><button id="editor-reset" type="button" disabled>선택 초기화</button></div><div class="editor-bottom"><span id="editor-edit-state" role="status">편집 대기</span><button id="editor-reset-all" type="button" disabled>전체 초기화</button></div>`;
 const $=s=>host.querySelector(s),all=s=>[...host.querySelectorAll(s)];
 let viewer=null,root=null,gizmo=null,helper=null,pivot=null,selected=null,selectedId=null,drag=null,history=new TransformHistory(),records=new Map(),mode='translate',disposed=false,rebuilding=false,loading=false;
 const error=exception=>{if(ctx.error)ctx.error(exception);else $('#editor-edit-state').textContent=exception.message;};
 const snapshot=()=>history.snapshot();
 const changed=(reason='edit')=>{
  if(!viewer)return;viewer.directEditVersion=(viewer.directEditVersion||0)+1;
  const detail={patches:snapshot(),canAnalyzeBaseParameters:!history.dirty,version:viewer.directEditVersion,rootId:root?.uuid||null,reason};
  if(root)root.userData.gcl_direct_edits=detail.patches;
  window.dispatchEvent(new CustomEvent('model-direct-edit',{detail}));ctx.onChange?.(detail);refreshFields();
 };
 function commitPose(record,transform){
  const object=record.object,value=validateObjectTransform(object,transform),base=record.base;
  object.position.copy(base.position).add(new THREE.Vector3(...value.position));
  object.quaternion.copy(base.quaternion).multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(...value.rotation.map(x=>THREE.MathUtils.degToRad(x)),'XYZ')));
  object.scale.copy(base.scale).multiply(new THREE.Vector3(...value.scale));
  if(object.parent===root)object.userData.basePosition=object.position.clone();
  object.updateMatrix();object.updateMatrixWorld(true);
 }
 function transformFromPose(record){
  const object=record.object,base=record.base,rotation=new THREE.Euler().setFromQuaternion(base.quaternion.clone().invert().multiply(object.quaternion),'XYZ');
  return normalizeTransform({position:object.position.clone().sub(base.position).toArray(),rotation:[rotation.x,rotation.y,rotation.z].map(THREE.MathUtils.radToDeg),scale:object.scale.clone().divide(base.scale).toArray()});
 }
 function applyHistory(){for(const [id,record]of records)commitPose(record,history.get(id));updatePivot();}
 function updatePivot(){
  if(!pivot||!selected)return;
  selected.updateWorldMatrix(true,true);
  new THREE.Box3().setFromObject(selected).getCenter(pivot.position);
  selected.getWorldQuaternion(pivot.quaternion);pivot.scale.set(1,1,1);pivot.updateMatrixWorld(true);
  helper?.setFromObject(selected);
 }
 function refreshFields(){
  const unlocked=!!selected&&editableObject(selected)&&!viewer?.exploded&&!loading;
  $('#editor-transform-fields').disabled=!unlocked;
  const allowed=transformModes(selected);if(allowed.length&&!allowed.includes(mode)){mode=allowed[0];gizmo?.setMode(mode);}
  all('[data-editor-mode]').forEach(b=>{b.disabled=!unlocked||!allowed.includes(b.dataset.editorMode);b.setAttribute('aria-pressed',String(b.dataset.editorMode===mode));});
  $('#editor-reset').disabled=!unlocked||!selectedId||!history.values.has(selectedId);
  $('#editor-undo').disabled=!history.canUndo;$('#editor-redo').disabled=!history.canRedo;$('#editor-reset-all').disabled=!history.dirty;
  $('#editor-selected').textContent=selected?selected.userData.label||selected.userData.source_name||selected.name:'선택 없음';
  $('#editor-lock-state').textContent=selected?(editableObject(selected)?'': '고정 부재'):'';
  const value=selectedId?history.get(selectedId):normalizeTransform();
  all('[data-editor-vector]').forEach(input=>{input.value=number(value[input.dataset.editorVector][+input.dataset.axis]);input.disabled=!allowed.includes({position:'translate',rotation:'rotate',scale:'scale'}[input.dataset.editorVector]);});
  $('#editor-edit-state').textContent=history.dirty?`${history.values.size}개 부재 수정`:'편집 대기';
  if(gizmo){if(unlocked)gizmo.attach(pivot);else gizmo.detach();}
 }
 function outline(){
  const query=$('#editor-search').value.trim().toLocaleLowerCase(),layer=$('#editor-layer').value;
  const rows=[...records].filter(([id,{object}])=>{const type=object.userData.editor_type||object.userData.studio_layer||'module';return(!layer||layer===type)&&(!query||`${id} ${object.name} ${object.userData.label||''}`.toLocaleLowerCase().includes(query));});
  $('#editor-count').textContent=`${records.size.toLocaleString()}개`;
  $('#editor-outliner').innerHTML=rows.map(([id,{object}])=>`<button type="button" role="option" aria-selected="${id===selectedId}" data-editor-object="${esc(id)}"><span>${esc(object.userData.label||object.userData.source_name||object.name)}</span><small>${editableObject(object)?'': '고정'}</small></button>`).join('')||'<p class="editor-empty">일치하는 부재 없음</p>';
 }
 function choose(object){
  if(drag||loading)return;
  let target=object;
  // Procedural module groups expose one stable editable identity; their meshes
  // remain locked locally, so a whole module moves with its core intact.
  for(let p=object;p&&p!==root;p=p.parent)if(p.userData?.editable===true&&p.userData?.editor_id)target=p;
  selectedId=target?objectIdentity(target):null;selected=records.get(selectedId)?.object||null;if(viewer)viewer.selectedObject=selected;
  viewer?.clearSelection();if(selected)selected.traverse(o=>{if(o.isMesh)viewer.tint(o);});
  if(helper){viewer.scene.remove(helper);helper.dispose();helper=null;}
  if(selected){helper=new THREE.BoxHelper(selected,0x315ee8);helper.userData.presentation_only=true;viewer.scene.add(helper);}
  if(viewer?.exploded){viewer.exploded=false;for(const child of root.children)if(child.userData.basePosition)child.position.copy(child.userData.basePosition);}
  updatePivot();refreshFields();outline();
 }
 function cleanupControls(){
  if(gizmo){gizmo.detach();viewer?.scene.remove(gizmo.getHelper());gizmo.dispose();}
  if(pivot)viewer?.scene.remove(pivot);if(helper){viewer?.scene.remove(helper);helper.dispose();}
  if(viewer){viewer.controls.enabled=true;viewer.transformDragging=false;viewer.transformEditing=false;}
  gizmo=helper=pivot=null;selected=null;selectedId=null;drag=null;
 }
 function connect(){
  if(disposed||rebuilding)return;const next=ctx.getViewer?.();if(!next?.root||next===viewer&&next.root===root)return;
  rebuilding=true;
  try{
   const hadChanges=history.dirty;cleanupControls();viewer=next;root=next.root;history=new TransformHistory();records=new Map();
   root.traverse(object=>{
    if(object===root||(!object.isMesh&&object.userData?.editable!==true&&!(object.userData?.source_name&&object.userData?.studio_layer)))return;
    // Do not show descendants individually when an editable module owns them.
    for(let p=object.parent;p&&p!==root;p=p.parent)if(p.userData?.editable===true&&p.userData?.editor_id||objectIdentity(p)===objectIdentity(object))return;
    const id=objectIdentity(object);if(!id)return;
    if(records.has(id)){records.delete(id);throw Error('중복 부재 식별자 · 개별 편집 중단');}
    if(object.parent===root&&object.userData.basePosition)object.position.copy(object.userData.basePosition);
    records.set(id,{object,base:pose(object)});
   });
   pivot=new THREE.Object3D();pivot.userData.presentation_only=true;viewer.scene.add(pivot);
   gizmo=new TransformControls(viewer.camera,viewer.renderer.domElement);gizmo.setMode(mode);gizmo.setSpace('local');gizmo.setSize(.7);gizmo.getHelper().userData.presentation_only=true;viewer.scene.add(gizmo.getHelper());
   gizmo.addEventListener('dragging-changed',event=>{viewer.controls.enabled=!event.value;viewer.transformDragging=event.value;});
   gizmo.addEventListener('mouseDown',()=>{
    if(!selected||!editableObject(selected))return;
    history.begin(selectedId);viewer.transformEditing=true;selected.updateWorldMatrix(true,true);pivot.updateWorldMatrix(true,true);
    drag={id:selectedId,objectMatrix:selected.matrixWorld.clone(),pivotInverse:pivot.matrixWorld.clone().invert()};
   });
   gizmo.addEventListener('objectChange',()=>{
    if(!drag||!selected||drag.id!==selectedId)return;
    try{
     pivot.updateMatrixWorld(true);selected.parent.updateWorldMatrix(true,false);
     const local=selected.parent.matrixWorld.clone().invert().multiply(pivot.matrixWorld).multiply(drag.pivotInverse).multiply(drag.objectMatrix);
     local.decompose(selected.position,selected.quaternion,selected.scale);
     history.preview(transformFromPose(records.get(selectedId)));commitPose(records.get(selectedId),history.get(selectedId));helper?.setFromObject(selected);changed();
    }catch(e){history.cancel();drag=null;applyHistory();changed();error(e);}
   });
   gizmo.addEventListener('mouseUp',()=>{if(drag){history.commit();drag=null;updatePivot();changed();}setTimeout(()=>{if(viewer)viewer.transformEditing=false;},0);});
   updateSnap();outline();refreshFields();if(hadChanges)changed('root-reset');
  }catch(e){cleanupControls();error(e);}finally{rebuilding=false;}
 }
 function updateSnap(){if(!gizmo)return;const enabled=$('#editor-snap').checked;gizmo.setTranslationSnap(enabled?+$('#editor-snap-size').value:null);gizmo.setRotationSnap(enabled?Math.PI/12:null);gizmo.setScaleSnap(enabled?.1:null);}
 function finishAction(action){if(drag||loading)return;try{if(action()){applyHistory();changed();}}catch(e){error(e);}}
 $('#editor-search').addEventListener('input',outline);$('#editor-layer').addEventListener('change',outline);
 $('#editor-outliner').addEventListener('click',event=>{const id=event.target.closest('[data-editor-object]')?.dataset.editorObject;if(id)choose(records.get(id)?.object);});
 all('[data-editor-mode]').forEach(button=>button.addEventListener('click',()=>{mode=button.dataset.editorMode;gizmo?.setMode(mode);refreshFields();}));
 all('[data-editor-vector]').forEach(input=>input.addEventListener('change',()=>{
  if(!selected||!editableObject(selected)||loading)return;
  if(!input.checkValidity()||input.value===''){input.reportValidity();refreshFields();return;}
  if(input.disabled)return;
  const value=history.get(selectedId);value[input.dataset.editorVector][+input.dataset.axis]=+input.value;
  finishAction(()=>history.set(selectedId,value));
 }));
 $('#editor-snap').addEventListener('change',updateSnap);$('#editor-snap-size').addEventListener('change',updateSnap);
 $('#editor-undo').addEventListener('click',()=>finishAction(()=>history.undo()));$('#editor-redo').addEventListener('click',()=>finishAction(()=>history.redo()));
 $('#editor-reset').addEventListener('click',()=>finishAction(()=>selectedId&&history.reset(selectedId)));
 const resetAll=()=>finishAction(()=>history.resetAll());$('#editor-reset-all').addEventListener('click',resetAll);
 const selectEvent=event=>{connect();if(event.detail?.viewer===viewer)choose(event.detail.object);};
 const geometryEvent=event=>{
  const status=event.detail?.status;if(!['ready','loading','failed'].includes(status))return;
  loading=status!=='ready';
  if(loading&&drag){history.cancel();drag=null;applyHistory();viewer.transformDragging=false;viewer.transformEditing=false;viewer.controls.enabled=true;changed();}
  if(!loading)connect();refreshFields();
 };
 const valuesEvent=()=>{connect();if(!drag){updatePivot();refreshFields();}};
 const keyEvent=event=>{
  if(disposed||document.body.dataset.stage!=='design'||event.target.closest?.('input,textarea,select,[contenteditable=true]'))return;
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();finishAction(()=>event.shiftKey?history.redo():history.undo());return;}
  if(event.ctrlKey||event.metaKey||event.altKey)return;
  const next={g:'translate',r:'rotate',s:'scale'}[event.key.toLowerCase()];if(next&&selected&&transformModes(selected).includes(next)){event.preventDefault();mode=next;gizmo?.setMode(mode);refreshFields();}
  if(event.key==='Escape'&&drag){event.preventDefault();history.cancel();drag=null;gizmo?.reset();viewer.transformDragging=false;viewer.transformEditing=false;viewer.controls.enabled=true;applyHistory();changed();}
 };
 window.addEventListener('model-part-selected',selectEvent);window.addEventListener('geometry-status',geometryEvent);window.addEventListener('model-root-changed',connect);window.addEventListener('design-values',valuesEvent);document.addEventListener('keydown',keyEvent);
 connect();
 return {snapshot,hasChanges:()=>history.dirty,resetAll,select:choose,
  restore(patches){connect();for(const item of patches||[]){const record=records.get(item.id);if(!record||!editableObject(record.object))throw Error('편집 기록과 현재 부재 불일치');validateObjectTransform(record.object,item);}history.restore(patches);applyHistory();changed();},
  dispose(){disposed=true;cleanupControls();window.removeEventListener('model-part-selected',selectEvent);window.removeEventListener('geometry-status',geometryEvent);window.removeEventListener('model-root-changed',connect);window.removeEventListener('design-values',valuesEvent);document.removeEventListener('keydown',keyEvent);}
 };
}
