// GeometryLoader may resolve a superseded request without throwing. A resolved
// ensureViewer therefore does not itself prove that the requested model is visible.
const ordered=v=>Array.isArray(v)?v.map(ordered):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,ordered(v[k])])):v;
export async function captureCurrentViewer(ctx,{width=2048,beforeCapture}={}){
 if(!Number.isInteger(width)||width<256||width>4096)throw Error('이미지 크기 확인 필요');
 const key=()=>JSON.stringify(ordered({parameters:ctx.params(),revision:ctx.state?.revision?.id??null}));
 const initial=key();let edited=false;
 const invalidate=()=>{edited=true;};
 window.addEventListener('design-values',invalidate);window.addEventListener('design-invalidated',invalidate);
 try{
  await ctx.ensureViewer();
  if(edited||key()!==initial)throw Error('설계 변경 · 모델 로딩 완료 후 이미지 다시 저장 필요');
  const viewer=ctx.getViewer(),parameters=ctx.params();
  if(!viewer?.root||viewer.layout!==parameters.layout||viewer.geometryNeedsRebuild(parameters))throw Error('현재 형식 모델 로딩 완료 후 이미지 저장 가능');
  beforeCapture?.(viewer);
  if(edited||key()!==initial)throw Error('설계 변경 · 이미지 다시 저장 필요');
  return viewer.capture(width);
 }finally{window.removeEventListener('design-values',invalidate);window.removeEventListener('design-invalidated',invalidate);}
}
