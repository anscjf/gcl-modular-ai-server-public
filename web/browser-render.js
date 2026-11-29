import {captureCurrentViewer} from './capture-current-viewer.js';
const stable=value=>JSON.stringify(value,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
export function browserRenderKey(ctx,width){
 const viewer=ctx.getViewer();
 if(!viewer?.root)return null;
 return stable({parameters:ctx.params(),revision_id:ctx.state.revision?.id??null,width,
  scene:viewer.exportStateKey(),camera:viewer.cameraSnapshot(),render:viewer.renderSettings,
  finish:viewer.currentFinish??'original',plan:ctx.state.spatialPlan??null,direct_edits:ctx.state.directEdits??[],placement:viewer.root.userData?.gcl_parcel_context??null});
}
export async function renderBrowserImage(ctx,{width=1280,isCurrent=()=>true}={}){
 let captured,metadata;
 const existing=ctx.getViewer(),p=ctx.params();
 if(existing?.root&&existing.layout===p.layout&&!existing.geometryNeedsRebuild(p))existing.settleCameraForCapture?.();
 const requested=existing?.root&&existing.layout===p.layout&&!existing.geometryNeedsRebuild(p)?browserRenderKey(ctx,width):null;
 const dataURL=await captureCurrentViewer(ctx,{width,beforeCapture:viewer=>{
  if(!isCurrent())throw Error('이미지 생성 취소 · 현재 조건 유지');
  viewer.settleCameraForCapture?.();
  captured=browserRenderKey(ctx,width);
  if(requested!==null&&requested!==captured)throw Error('모델·시점 변경 · 이미지 재생성 필요');
  metadata={version:'browser-render-v1',engine:'browser-webgl',server_verified:false,created_at:new Date().toISOString(),
   parameters:JSON.parse(JSON.stringify(ctx.params())),revision_id:ctx.state.revision?.id??null,
   source:{scene_key:viewer.exportStateKey(),geometry_mode:viewer.root.userData?.geometry_mode??'template',
    basis:JSON.parse(JSON.stringify(viewer.basis??{})),direct_edit_version:viewer.directEditVersion??0,
    source_revision_id:ctx.state.sceneSourceRevision??ctx.state.revision?.id??null,
    plan:JSON.parse(JSON.stringify(ctx.state.spatialPlan??null)),direct_edits:JSON.parse(JSON.stringify(ctx.state.directEdits??[])),
    placement:JSON.parse(JSON.stringify(viewer.root.userData?.gcl_parcel_context??null))},
   view:viewer.cameraSnapshot(),render_settings:{...viewer.renderSettings},skin_finish:viewer.currentFinish??'original',
   limitations:['사용자 기기의 현재 WebGL 화면 출력 · 서버 Cycles 렌더와 구분','서버 검증 렌더·PDF·설계 패키지 자동 연결 없음']};
 }});
 const current=()=>isCurrent()&&captured===browserRenderKey(ctx,width);
 if(!current())throw Error('모델·시점 변경 · 이미지 재생성 필요');
 if(typeof dataURL!=='string'||!dataURL.startsWith('data:image/png;base64,'))throw Error('브라우저 PNG 생성 실패');
 const bytes=Uint8Array.from(atob(dataURL.slice(22)),c=>c.charCodeAt(0));
 if(bytes.length<24||bytes[0]!==137||String.fromCharCode(...bytes.slice(1,4))!=='PNG'||String.fromCharCode(...bytes.slice(12,16))!=='IHDR')throw Error('PNG 이미지 형식 확인 필요');
 const header=new DataView(bytes.buffer);metadata.width_px=header.getUint32(16);metadata.height_px=header.getUint32(20);
 if(metadata.width_px!==width||metadata.height_px<1||metadata.height_px>8192)throw Error('PNG 출력 크기 확인 필요');
 const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',value)),b=>b.toString(16).padStart(2,'0')).join('');
 metadata.source_fingerprint=await hash(new TextEncoder().encode(captured));metadata.image_sha256=await hash(bytes);
 if(!current())throw Error('모델·시점 변경 · 이미지 재생성 필요');
 return {blob:new Blob([bytes],{type:'image/png'}),key:captured,metadata};
}
