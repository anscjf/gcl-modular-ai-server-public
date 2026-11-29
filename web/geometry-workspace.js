export const roofNames={stepped:'분절 차양',mono:'편경사',butterfly:'중앙골',sawtooth:'톱니지붕'};
export const facadeNames={triangular:'입체 삼각 외피',vertical_fins:'수직핀'};
export const shapeKey=p=>`${p.layout}-${p.roof_profile??'stepped'}-${p.facade_pattern??'triangular'}`;
let catalogPromise;
export function profileCatalog(refresh=false){
 if(refresh)catalogPromise=null;
 if(!catalogPromise)catalogPromise=fetch('/static/assets/profiles/catalog.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('형식 모델 자료 수신 실패');return r.json()}).catch(e=>{catalogPromise=null;throw e});
 return catalogPromise;
}
// One owner of model requests. Late catalog, network and parse completions cannot win.
export class GeometryLoader{
 constructor(viewer,getParameters,onStatus,resolveTemplate=async p=>{
  let catalog=await profileCatalog(),entry=catalog.templates.find(x=>shapeKey(x.parameters)===shapeKey(p));
  if(!entry){catalog=await profileCatalog(true);entry=catalog.templates.find(x=>shapeKey(x.parameters)===shapeKey(p));}
  if(!entry)throw Error('선택 형식의 모델 없음 · 다시 시도 필요');return entry;
 }){Object.assign(this,{viewer,getParameters,onStatus,resolveTemplate});this.generation=0;this.pending=null;this.status=null;this.loadedRevision=false;}
 reportStatus(state){this.status=state.status;this.onStatus(state);}
 cancel(){this.generation++;this.viewer.cancelLoad?.();this.pending=null;}
 async sync(revision=null,force=false){
  const p=this.getParameters(),key=shapeKey(p);
  if(revision&&shapeKey(revision.parameters)!==key)throw Error('현재 형식과 모델 불일치');
  if(!revision&&!force&&this.pending?.key===key)return this.pending.promise;
  if(!revision&&!force&&!this.pending&&this.viewer.root&&shapeKey({layout:this.viewer.layout,...this.viewer.basis})===key){
   this.viewer.apply(p);const count=this.viewer.parts.length;
   // Undo can return to the still-valid model after another topology failed.
   // Clear only its failure overlay; no mesh replacement/view reset occurred.
   if(this.status!=='ready')this.reportStatus({status:'ready',key,count,revision:this.loadedRevision,reused:true});
   return count;
  }
  const generation=++this.generation;this.viewer.cancelLoad?.();this.reportStatus({status:'loading',key});
  const run=(async()=>{
   try{
    const entry=revision||await this.resolveTemplate(p);
    if(generation!==this.generation)return;
    const count=await this.viewer.load(p.layout,entry.glb_url,entry.parameters);
    if(generation!==this.generation||shapeKey(this.getParameters())!==key)return;
    this.viewer.apply(this.getParameters());this.loadedRevision=!!revision;this.reportStatus({status:'ready',key,count,revision:this.loadedRevision});return count;
   }catch(e){if(generation!==this.generation||e.name==='AbortError')return;this.reportStatus({status:'failed',key,error:e});throw e;}
   finally{if(generation===this.generation)this.pending=null;}
  })();this.pending={key,promise:run};return run;
 }
}
export function mountGeometryWorkspace(ctx){
 const host=document.querySelector('#parameters');if(!host)return;
 const section=document.createElement('section');section.className='geometry-controls';section.setAttribute('aria-label','형식 선택');
 section.innerHTML=`<div class="input-pair"><label>지붕 형식<select id="roof-profile">${Object.entries(roofNames).map(([v,n])=>`<option value="${v}">${n}</option>`).join('')}</select></label><label>외피 방식<select id="facade-pattern">${Object.entries(facadeNames).map(([v,n])=>`<option value="${v}">${n}</option>`).join('')}</select></label></div><p class="subtle" id="geometry-status" aria-live="polite">본체·주골조 유지 / 상부 차양·외피 교체</p><button class="text-link hidden" id="geometry-retry">모델 다시 불러오기 ↻</button>`;host.prepend(section);
 const roof=section.querySelector('#roof-profile'),facade=section.querySelector('#facade-pattern'),status=section.querySelector('#geometry-status'),retry=section.querySelector('#geometry-retry');
 const refresh=()=>{const p=ctx.params();roof.value=p.roof_profile??'stepped';facade.value=p.facade_pattern??'triangular';};
 const change=async()=>{ctx.invalidate();ctx.setParams({...ctx.params(),roof_profile:roof.value,facade_pattern:facade.value});try{await ctx.ensureViewer();await ctx.syncGeometry();}catch(e){ctx.error(e)}};
 roof.addEventListener('change',change);facade.addEventListener('change',change);
 retry.onclick=async()=>{try{await ctx.ensureViewer();await ctx.syncGeometry(true)}catch(e){ctx.error(e)}};
 window.addEventListener('design-values',refresh);
 window.addEventListener('geometry-status',e=>{const d=e.detail;status.textContent=d.status==='loading'?'형식 모델 불러오는 중':d.status==='failed'?'모델 로딩 실패 · 현재 화면은 이전 형상':`${roofNames[ctx.params().roof_profile]||roofNames.stepped} · ${facadeNames[ctx.params().facade_pattern]||facadeNames.triangular} / 제작 검토 전`;retry.classList.toggle('hidden',d.status!=='failed');section.setAttribute('aria-busy',String(d.status==='loading'))});refresh();
}
