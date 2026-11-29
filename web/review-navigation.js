/** Keep each analysis tool at a stable, focused workspace instead of a long form. */
export function mountReviewNavigation(){
 const page=document.querySelector('[data-panel="review"]');
 const panels=[['overview','종합 검토','.review-layout'],['solar','창면 일사','#mesh-solar-workspace'],['fem','구조 해석','#fem-workspace'],['cfd','유동 해석','#cfd-workspace']].map(([id,label,selector])=>({id,label,panel:page.querySelector(selector)}));
 const nav=document.createElement('div');nav.className='review-navigation';nav.setAttribute('role','tablist');nav.setAttribute('aria-label','검토 종류');
 for(const item of panels){
  const button=document.createElement('button');button.id='review-tab-'+item.id;button.type='button';button.textContent=item.label;button.setAttribute('role','tab');button.setAttribute('aria-controls','review-pane-'+item.id);item.button=button;
  // The section's existing ID is a contract for modules; an enclosing tabpanel preserves it.
  const pane=document.createElement('div');pane.id='review-pane-'+item.id;pane.className='review-pane';pane.setAttribute('role','tabpanel');pane.setAttribute('aria-labelledby',button.id);item.panel.before(pane);pane.append(item.panel);item.pane=pane;nav.append(button);
  button.addEventListener('click',()=>select(item.id));
 }
 page.prepend(nav);
 function select(id){if(!panels.some(item=>item.id===id))return;const hiddenFocus=panels.some(item=>item.id!==id&&item.pane.contains?.(document.activeElement));for(const item of panels){const active=item.id===id;item.pane.hidden=!active;item.button.setAttribute('aria-selected',String(active));item.button.tabIndex=active?0:-1;if(active&&hiddenFocus)item.button.focus();}window.dispatchEvent(new CustomEvent('review-selected',{detail:id}));}
 nav.addEventListener('keydown',event=>{const index=panels.findIndex(item=>item.button===document.activeElement);if(index<0)return;const next=event.key==='ArrowRight'?(index+1)%panels.length:event.key==='ArrowLeft'?(index+panels.length-1)%panels.length:event.key==='Home'?0:event.key==='End'?panels.length-1:-1;if(next>=0){event.preventDefault();select(panels[next].id);panels[next].button.focus();}});
 window.addEventListener('review-open',event=>{if(panels.some(p=>p.id===event.detail))select(event.detail);});
 select('overview');return{select};
}
