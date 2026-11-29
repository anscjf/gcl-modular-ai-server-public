const ordered=value=>Array.isArray(value)?value.map(ordered):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,ordered(value[key])])):value;

// Copy the design itself. Layer hiding, selection, section planes and exploded
// positions are viewer tools and must not become missing or displaced components.
export function createModelSnapshot(root,{parameters,revisionId=null}={}){
 if(!root)throw Error('모델 로딩 완료 후 저장 가능');
 root.updateMatrixWorld(true);
 const geometries=new Map(),materials=new Map();
 function material(source){
  if(materials.has(source))return materials.get(source);
  const copy=source.clone();materials.set(source,copy);copy.clippingPlanes=[];
  if(source.userData?.oldEmissive&&copy.emissive){copy.emissive.copy(source.userData.oldEmissive);copy.emissiveIntensity=source.userData.oldEmissiveIntensity;}
  delete copy.userData.oldEmissive;delete copy.userData.oldEmissiveIntensity;
  return copy;
 }
 function copyNode(source){
  if(source.isCamera||source.isLight||source.isHelper||source.type?.endsWith('Helper')||source.userData?.presentation_only)return null;
  const copy=source.clone(false);copy.visible=true;delete copy.userData.basePosition;
  if(source.isMesh){
   if(!geometries.has(source.geometry))geometries.set(source.geometry,source.geometry.clone());
   copy.geometry=geometries.get(source.geometry);
   copy.material=Array.isArray(source.material)?source.material.map(material):material(source.material);
  }
  if(source.parent===root&&source.userData.basePosition){copy.position.copy(source.userData.basePosition);copy.updateMatrix();}
  for(const child of source.children){const node=copyNode(child);if(node)copy.add(node);}
  return copy;
 }
 const snapshot=copyNode(root);
 if(!snapshot)throw Error('저장할 모델 없음');
 // The model normally has an identity scene parent; retain the world transform
 // as well if a future viewer introduces a transformed model container.
 snapshot.matrix.copy(root.matrixWorld);snapshot.matrix.decompose(snapshot.position,snapshot.quaternion,snapshot.scale);
 snapshot.userData.gcl_model_export={version:1,product:'GCL modular AI',source:'browser-edited-model',design_kind:root.userData.gcl_spatial_plan?'spatial':'parametric',units:'m',up_axis:'Y',parameters:JSON.parse(JSON.stringify(parameters??{})),source_revision_id:revisionId};
 snapshot.updateMatrixWorld(true);
 return snapshot;
}

export function disposeModelSnapshot(snapshot){
 const geometry=new Set(),materials=new Set();
 snapshot?.traverse(node=>{if(!node.isMesh)return;geometry.add(node.geometry);for(const material of Array.isArray(node.material)?node.material:[node.material])materials.add(material);});
 for(const value of geometry)value.dispose();for(const value of materials)value.dispose();
}

export async function serializeBrowserModel(root,metadata,{loadExporter=()=>import('three/addons/exporters/GLTFExporter.js')}={}){
 // Snapshot before the first await: edits made while the exporter loads cannot
 // leak into an earlier request, or into only some of its geometry buffers.
 const snapshot=createModelSnapshot(root,metadata);
 try{
  const {GLTFExporter}=await loadExporter();
  // GLTFExporter treats a top-level Scene as a glTF scene, whose transform is
  // ignored. A neutral outer scene keeps our edited Scene as a regular node.
  let input=snapshot;
  if(snapshot.isScene){input=snapshot.clone(false);input.name='GCL modular AI';input.userData={};input.position.set(0,0,0);input.quaternion.identity();input.scale.set(1,1,1);input.matrix.identity();input.matrixWorld.identity();input.add(snapshot);}
  const binary=await new GLTFExporter().parseAsync(input,{binary:true,onlyVisible:false,trs:false});
  if(!(binary instanceof ArrayBuffer)||binary.byteLength<20||new DataView(binary).getUint32(0,true)!==0x46546c67)throw Error('모델 파일 생성 실패');
  return binary;
 }finally{disposeModelSnapshot(snapshot);}
}

export async function exportCurrentModel(ctx,{beforeExport}={}){
 const key=()=>JSON.stringify(ordered({parameters:ctx.params(),revision:ctx.state?.revision?.id??null}));
 const initial=key();let changed=false;
 const invalidate=()=>{changed=true;};
 window.addEventListener('design-values',invalidate);window.addEventListener('design-invalidated',invalidate);window.addEventListener('model-direct-edit',invalidate);
 try{
  await ctx.ensureViewer();
  if(changed||key()!==initial)throw Error('설계 변경 · 모델 다시 저장 필요');
  const viewer=ctx.getViewer(),parameters=ctx.params();
  if(!viewer?.root||viewer.layout!==parameters.layout||viewer.geometryNeedsRebuild(parameters))throw Error('현재 모델 로딩 완료 후 저장 가능');
  if(viewer.transformDragging)throw Error('편집 완료 후 모델 저장 가능');
  beforeExport?.(viewer);viewer.apply(parameters);
  const viewKey=viewer.exportStateKey();
  if(changed||key()!==initial)throw Error('설계 변경 · 모델 다시 저장 필요');
  const binary=await viewer.exportGLB({parameters,revisionId:ctx.state?.revision?.id??null});
  if(changed||key()!==initial||ctx.getViewer()!==viewer||viewer.exportStateKey()!==viewKey)throw Error('설계 변경 · 모델 다시 저장 필요');
  return binary;
 }finally{window.removeEventListener('design-values',invalidate);window.removeEventListener('design-invalidated',invalidate);window.removeEventListener('model-direct-edit',invalidate);}
}
