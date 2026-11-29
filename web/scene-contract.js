import {validateSpatialPlan,spatialMetrics} from './spatial-plan.js';
import {normalizeTransform} from './editor-transforms.js';
const clone=value=>JSON.parse(JSON.stringify(value));
export function spatialConditions(parameters,plan){return {site_width_m:parameters.site_width_m,site_depth_m:parameters.site_depth_m,setback_m:parameters.setback_m,budget_krw:parameters.budget_krw??null,module_count:plan.modules.length,max_storeys:Math.max(...plan.modules.map(m=>m.floor))+1};}
export function spatialParcelPayload(parameters,plan,placement={}){
 validateSpatialPlan(plan);
 return{plan:clone(plan),conditions:spatialConditions(parameters,plan),latitude:parameters.latitude,longitude:parameters.longitude,azimuth_deg:parameters.azimuth_deg,east_m:placement.east_m??0,north_m:placement.north_m??0,boundary:placement.boundary??null,source_label:placement.source_label||'사용자 경계'};
}
// The old solver contract only contains the two/eight-module template. Sending
// that payload for a different scene would produce a plausible, wrong result.
export function sceneRequest(path,body,{plan=null,patches=[]}={}){
 const modified=patches.length>0;
 if(path==='/api/gis/parcel'&&plan&&!modified)return{path:'/api/spatial/parcel',body:spatialParcelPayload(body,plan,body)};
 if((plan||modified)&&body!==undefined&&/^\/api\/(?:environment\/analyse|simulation\/|render\/jobs(?:$|\/)|copilot\/|studio\/(?:evaluate|cost|search|blender|model-studies|designs)(?:$|[-/]))/.test(path))throw Error('현재 편집 형상의 해석 연동 필요. GLB·설계 파일 저장 가능');
 if(modified&&path==='/api/gis/parcel')throw Error('부재 변형 후 배치 재검토 필요. 편집 초기화 후 지도 갱신 가능');
 return{path,body};
}
export function sceneDocument({title,parameters,plan=null,patches=[],gis=null,sourceRevisionId=null}){
 if(plan)validateSpatialPlan(plan);
 if(!Array.isArray(patches)||patches.length>4000)throw Error('편집 기록 형식 확인 필요');
 const ids=new Set();const edits=patches.map(item=>{if(typeof item?.id!=='string'||!item.id||item.id.length>220||ids.has(item.id))throw Error('부재 식별자 확인 필요');ids.add(item.id);return{id:item.id,...normalizeTransform(item)};});
 if(sourceRevisionId!==null&&(typeof sourceRevisionId!=='string'||!/^[a-f0-9-]{36}$/i.test(sourceRevisionId)))throw Error('원본 모델 식별자 확인 필요');
 return{product:'GCL modular AI',kind:'editable-scene',version:2,title:String(title||'공간 설계').slice(0,80),parameters:clone(parameters),plan:plan?clone(plan):null,direct_edits:edits,gis_state:gis?clone(gis):null,source_revision_id:plan?null:sourceRevisionId,metrics:plan?spatialMetrics(plan):null};
}
export function parseSceneDocument(value){
 if(value?.product!=='GCL modular AI'||value.kind!=='editable-scene'||value.version!==2||!value.parameters||!['two','eight'].includes(value.parameters.layout))throw Error('GCL 설계 파일 형식 확인 필요');
 return sceneDocument({title:value.title,parameters:value.parameters,plan:value.plan,patches:value.direct_edits??[],gis:value.gis_state,sourceRevisionId:value.source_revision_id??null});
}
const STORAGE_KEY='gcl-editable-scenes-v2';
export function sceneRecords(storage=localStorage){
 let rows;try{rows=JSON.parse(storage.getItem(STORAGE_KEY)||'[]');}catch{throw Error('저장한 설계 목록 읽기 실패');}
 if(!Array.isArray(rows))throw Error('저장한 설계 목록 형식 오류');return rows.slice(0,30);
}
export function storeScene(document,storage=localStorage,{id=crypto.randomUUID(),now=Date.now()}={}){
 const validated=parseSceneDocument(document),row={...validated,id:'scene-'+id,created_at:now/1000};
 const rows=[row,...sceneRecords(storage)].slice(0,30);storage.setItem(STORAGE_KEY,JSON.stringify(rows));return row;
}
export function downloadScene(document){
 const url=URL.createObjectURL(new Blob([JSON.stringify(document,null,2)],{type:'application/json'})),a=globalThis.document.createElement('a');a.href=url;a.download='gcl-modular-design.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
