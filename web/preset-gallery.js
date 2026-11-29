import {profileCatalog} from './geometry-workspace.js';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const geometryFields=['azimuth_deg','projection_m','drop_m','roof_slope_deg','porosity_pct','roof_profile','facade_pattern'];
export async function mountPresetGallery(ctx){
 const host=document.querySelector('#preset-list');
 try{
   const {presets}=await profileCatalog();let applyGeneration=0;
   host.innerHTML=presets.map((p,i)=>`<article class="preset-card"><img class="preset-image" src="${esc(p.images.hero)}" alt="${esc(p.name)} 실제 Blender 투시 렌더" loading="lazy" width="1200" height="800"><div class="preset-info"><h3>${esc(p.name)}</h3><p>${esc(p.description)}</p><div class="preset-views" role="group" aria-label="${esc(p.name)} 구도">${[['hero','투시'],['facade','외피'],['roof','상부']].map(([key,name])=>`<button data-preset-view="${i}:${key}" aria-pressed="${key==='hero'}">${name}</button>`).join('')}</div><button id="preset-apply-${i}" class="preset-apply">현재 부지에 적용 →</button><a data-preset-file="${i}" href="${esc(p.blend_url)}">예시 Blender 파일 ↓</a></div></article>`).join('');
   host.querySelectorAll('[data-preset-view]').forEach(b=>b.onclick=()=>{const [i,key]=b.dataset.presetView.split(':'),card=b.closest('article');card.querySelector('img').classList.remove('is-changing');card.querySelector('img').src=presets[+i].images[key];requestAnimationFrame(()=>card.querySelector('img').classList.add('is-changing')); card.querySelector('img').alt=`${presets[+i].name} ${b.textContent} 실제 Blender 렌더`;card.querySelectorAll('[data-preset-view]').forEach(x=>x.setAttribute('aria-pressed',x===b));});
   presets.forEach((p,i)=>ctx.bind('#preset-apply-'+i,async()=>{
     const generation=++applyGeneration,current=ctx.params();
     // Templates change geometry only. Site, weather, envelope specs and budget survive.
     if(current.layout!==p.parameters.layout){const loading=ctx.setLayout(p.parameters.layout),expected=JSON.stringify(ctx.params());await loading;if(expected!==JSON.stringify(ctx.params())){ctx.toast('조건 변경 · 직접 수정한 값 유지');return;}}else ctx.invalidate();
     if(generation!==applyGeneration)return;const next={...current,layout:p.parameters.layout};for(const key of geometryFields)next[key]=p.parameters[key];
     ctx.setParams(next);const applied=JSON.stringify(ctx.params());await ctx.ensureViewer();
     if(generation!==applyGeneration||applied!==JSON.stringify(ctx.params()))return;await ctx.loadRevision({glb_url:p.glb_url,parameters:p.parameters});
     if(generation!==applyGeneration||applied!==JSON.stringify(ctx.params()))return;ctx.state.revision=null;
     document.querySelectorAll('.preset-apply').forEach(x=>x.classList.toggle('active',x.id==='preset-apply-'+i));
     ctx.toast(p.name+' 형상 반영 · 현재 부지의 성능·비용 재검토 필요');
   }));
   host.querySelectorAll('[data-preset-file]').forEach(a=>a.onclick=e=>{e.preventDefault();const p=presets[+a.dataset.presetFile];ctx.download(p.blend_url,'modular-'+p.id+'.blend').catch(ctx.error);});
 }catch(e){host.innerHTML='<p class="subtle">설계 출발점 불러오기 실패 · 직접 편집 가능</p>';ctx.log(e.message);}
}
