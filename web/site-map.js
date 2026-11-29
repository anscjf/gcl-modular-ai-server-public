import {coordinateInput} from './coordinate-input.js';
/* Actual OSM basemap in demo and live; parcel predicates use metre-based AEQD. */
const NS = 'http://www.w3.org/2000/svg';
const fields = ['latitude','longitude','site_width_m','site_depth_m','setback_m','layout','azimuth_deg','projection_m'];
const defaults = {latitude:36.4,longitude:127.4,site_width_m:34,site_depth_m:26,setback_m:3,layout:'two',azimuth_deg:180,projection_m:.85};

export function mountSiteMap({host, getParameters=()=>({}), onChange=()=>{}, onResult=()=>{}, request}) {
  if (!host) throw new Error('GIS 표시 영역 누락');
  if (!document.querySelector('link[data-site-map-style]')) {
    const link=document.createElement('link');link.rel='stylesheet';link.href='/static/site-map.css';link.dataset.siteMapStyle='';document.head.append(link);
  }
  request ||= async (path, body) => {
    const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await r.json();if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:'GIS 입력 오류');return d;
  };
  let result=null, boundary=null, sourceLabel='', east=0, north=0, generation=0, disposed=false;
  let viewport={x:-24,y:-16,w:48,h:32}, baseVisible=true, pointMode=false, drag=null, timer=null, tileTimer=null;
  let latestKey='', currentOrigin={latitude:36.4,longitude:127.4};
  let searchGeneration=0, searchSelection=0;
  host.classList.add('site-map');
  host.innerHTML=`<div class="site-map-heading"><div><strong>부지·배치 지도</strong></div></div>
    <div class="site-map-search" role="search" aria-label="부지 위치 검색"><label><span>주소·학교명</span><input type="search" data-map-query maxlength="160" placeholder="주소·학교명 또는 위도, 경도" autocomplete="off"></label><select data-map-search-source aria-label="검색 자료"><option value="live">주소·장소 검색</option><option value="demo">서울시청</option></select><button type="button" data-map-action="search">위치 검색</button></div><div class="site-map-search-results" data-map-search-results aria-live="polite"></div>
    <div class="site-map-toolbar" role="group" aria-label="지도 도구">
      <button type="button" data-map-action="zoom-in" aria-label="지도 확대">＋</button><button type="button" data-map-action="zoom-out" aria-label="지도 축소">−</button><button type="button" data-map-action="fit">전체 영역</button>
      <button type="button" data-map-action="point" aria-pressed="false">좌표 선택</button><button type="button" data-map-action="basemap">지도 새로고침</button>
      <label class="site-map-upload">경계 업로드<input type="file" accept=".json,.geojson,application/geo+json,application/json" data-map-upload aria-label="GeoJSON 경계 업로드"></label>
    </div>
    <div class="site-map-canvas"><svg data-map-svg role="img" aria-label="미터 단위 부지 배치 지도. 건물 끌기로 배치 이동, 빈 영역 끌기로 지도 이동" tabindex="0" preserveAspectRatio="xMidYMid meet"><defs><pattern id="gyeop-parcel-grid" width="5" height="5" patternUnits="userSpaceOnUse"><path d="M 5 0 L 0 0 0 5" fill="none" stroke="#d5dbd8" stroke-width=".06"/></pattern></defs><rect data-map-backdrop fill="#edf0ed"/><g data-map-tiles></g><rect data-map-grid fill="url(#gyeop-parcel-grid)"/><g data-map-geometries></g><g data-map-pin pointer-events="none"></g></svg><span class="site-map-north">N ↑</span><span data-map-scale class="site-map-scale"></span><div data-map-attribution class="site-map-attribution">© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors · <a href="https://www.openstreetmap.org/fixthemap" target="_blank" rel="noopener">지도 오류 제보</a></div></div>
    <div class="site-map-help" data-map-help></div>
    <div class="site-map-position"><label>동서 이동 <input data-map-east type="number" min="-500" max="500" step=".1" value="0"> m</label><label>남북 이동 <input data-map-north type="number" min="-500" max="500" step=".1" value="0"> m</label><button type="button" data-map-action="center">배치 초기화</button><button type="button" data-map-action="rectangle">치수 경계 사용</button><button type="button" data-map-action="export">경계 저장</button></div>
    <div class="site-map-stats" data-map-stats aria-live="polite">경계 계산 준비</div><p data-map-notice class="site-map-help" role="status" hidden></p><p class="site-map-error" data-map-error role="alert" hidden></p>
    <details class="site-map-notes"><summary>지도 정보</summary><p data-map-source></p><p>지도 클릭: 위치 지정 · 드래그: 이동 · Ctrl+휠: 확대</p><p>EPSG:4326 경계 → WGS84 지역 AEQD 미터 좌표. 외곽 프레임·차양·이격거리 포함. 입력 경계의 법적·측량 정확도 별도 확인.</p><p>항공영상·지적도·침수·지반·주변 차폐 미연결. 배경지도는 위치 참고용. 배경지도와 위치 검색은 데모에서도 무료 공개 자료 사용.</p></details>`;
  const $=s=>host.querySelector(s), svg=$('[data-map-svg]'), layer=$('[data-map-geometries]'), tiles=$('[data-map-tiles]');
  const error=message=>{const el=$('[data-map-error]');el.textContent=message;el.hidden=!message;};
  function showSelectedLocation(name,label=name){
    const area=$('[data-map-search-results]'),summary=document.createElement('p');
    summary.textContent='선택 위치 · '+name;summary.title=label;
    summary.setAttribute('style','white-space:nowrap;overflow:hidden;text-overflow:ellipsis');
    area.replaceChildren();area.append(summary);
    $('[data-map-action="search"]').focus?.();
  }
  async function searchLocation(){
    const query=$('[data-map-query]').value.trim(), source=$('[data-map-search-source]').value, area=$('[data-map-search-results]'), button=$('[data-map-action="search"]');
    if(button.disabled)return;
    try{const coordinate=coordinateInput(query);if(coordinate){searchGeneration++;searchSelection++;showSelectedLocation(`${coordinate.latitude}, ${coordinate.longitude}`);boundary=null;sourceLabel='';east=north=0;onChange({...coordinate,gis_east_m:0,gis_north_m:0});await analyse({resetView:true});return;}}catch(e){error(e.message);return;}
    if(query.length<2){error('검색어는 2자 이상 입력하세요.');$('[data-map-query]').focus();return;}
    const id=++searchGeneration;searchSelection++;button.disabled=true;button.textContent='검색 중';area.replaceChildren();error('');
    try{
      const data=await request('/api/gis/geocode',{query,source},{mode:source==='live'?'live':'demo'});if(disposed||id!==searchGeneration)return;
      const status=document.createElement('p');status.textContent=data.message||`‘${query}’ ${data.results.length}개 위치 · ${data.cached?'저장 자료':'실시간 조회'}`;area.append(status);
      for(const place of data.results){
        const item=document.createElement('button');item.type='button';item.className='site-map-place';const label=document.createElement('strong');label.textContent=place.name;const address=document.createElement('span');address.textContent=place.label;item.append(label,address);
        item.addEventListener('click',async()=>{if(disposed||id!==searchGeneration)return;const selected=++searchSelection;showSelectedLocation(place.name,place.label||place.name);boundary=null;sourceLabel='';east=north=0;onChange({latitude:place.latitude,longitude:place.longitude,gis_east_m:0,gis_north_m:0});await analyse({resetView:true});if(disposed||id!==searchGeneration||selected!==searchSelection)return;$('[data-map-help]').textContent=place.name;});
        area.append(item);
      }
      const credit=document.createElement('p'),link=document.createElement('a');link.href='https://www.openstreetmap.org/copyright';link.target='_blank';link.rel='noopener';link.textContent='© OpenStreetMap contributors';credit.append('Photon / ',link);area.append(credit);
    }catch(exc){if(id===searchGeneration&&!disposed)error(exc.message);}
    finally{if(id===searchGeneration&&!disposed){button.disabled=false;button.textContent='위치 검색';}}
  }
  $('[data-map-query]').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();searchLocation();}});
  const baseParams=()=>Object.fromEntries(fields.map(k=>[k,getParameters()[k]??defaults[k]]));
  const location=()=>{const p=baseParams();return [p.latitude,p.longitude];};
  let observedLocation=location();
  const notice=message=>{const el=$('[data-map-notice]');el.textContent=message;el.hidden=!message;};
  const payload=()=>({...baseParams(),boundary,source_label:sourceLabel||'사용자 경계',east_m:east,north_m:north});
  const point=event=>{const p=svg.createSVGPoint();p.x=event.clientX;p.y=event.clientY;return p.matrixTransform(svg.getScreenCTM().inverse());};
  const pathFor=geometry=>{
    if(!geometry?.coordinates?.length)return '';
    const polygons=geometry.type==='Polygon'?[geometry.coordinates]:geometry.type==='MultiPolygon'?geometry.coordinates:[];
    return polygons.map(poly=>poly.map(ring=>ring.map(([x,y],i)=>`${i?'L':'M'}${x},${-y}`).join(' ')+' Z').join(' ')).join(' ');
  };
  function setView(){
    svg.setAttribute('viewBox',`${viewport.x} ${viewport.y} ${viewport.w} ${viewport.h}`);
    for(const key of ['backdrop','grid'])for(const attr of ['x','y','width','height'])$(`[data-map-${key}]`).setAttribute(attr,viewport[{width:'w',height:'h'}[attr]||attr]);
    $('[data-map-scale]').textContent=`지도 폭 ${Math.round(viewport.w)} m`;
    $('[data-map-grid]').setAttribute('opacity','.06');
    const pinScale=viewport.w/Math.max(svg.clientWidth,640);
    $('[data-map-pin]').setAttribute('transform',`scale(${pinScale})`);
    $('[data-map-pin]').innerHTML='<path d="M0 0 C-5 -7 -12 -14 -12 -22 A12 12 0 1 1 12 -22 C12 -14 5 -7 0 0Z" fill="#315ee8" stroke="white" stroke-width="2"/><circle cx="0" cy="-22" r="4" fill="white"/>';
    $('[data-map-help]').textContent=`${currentOrigin.latitude.toFixed(6)}, ${currentOrigin.longitude.toFixed(6)}`;
    
    clearTimeout(tileTimer);tileTimer=setTimeout(drawTiles,200);
  }
  function fit(context=false){if(!result)return;const [a,b,c,d]=result.bounds_m;const w=Math.max(c-a,context?350:24)*1.35,h=Math.max(d-b,context?230:18)*1.5;const ratio=svg.clientWidth>0?Math.max(.5,svg.clientWidth/Math.max(1,svg.clientHeight)):2;viewport.w=Math.max(w,h*ratio);viewport.h=viewport.w/ratio;viewport.x=(a+c-viewport.w)/2;viewport.y=-(b+d+viewport.h)/2;setView();}
  function draw(){
    if(!result)return;
    layer.innerHTML=['boundary','usable','envelope','floor','conflict'].map(key=>`<path data-map-part="${key}" d="${pathFor(result.geometry[key])}" fill-rule="evenodd" vector-effect="non-scaling-stroke"/>`).join('');
    const label=document.createElementNS(NS,'text');label.setAttribute('x',east);label.setAttribute('y',-north);label.setAttribute('text-anchor','middle');label.setAttribute('dominant-baseline','middle');label.setAttribute('font-size','1.2');label.setAttribute('pointer-events','none');label.textContent=result.design_reference?.module_count?result.design_reference.module_count+'동':baseParams().layout==='two'?'2동':'4+4동';layer.append(label);
    $('[data-map-source]').textContent=result.source;
    $('[data-map-stats]').innerHTML=`<span>부지 <b>${result.area_m2.toLocaleString()} m²</b></span><span>이격 후 <b>${result.usable_area_m2.toLocaleString()} m²</b></span><span class="${result.fits?'is-fit':'is-conflict'}">${result.fits?'배치 적합':'경계·이격 충돌'} <b>${result.fits?`${result.minimum_boundary_clearance_m} m 이격`:`${result.conflict_area_m2} m² 침범`}</b></span>`;
    $('[data-map-east]').value=Number(east.toFixed(1));$('[data-map-north]').value=Number(north.toFixed(1));
  }
  async function analyse({resetView=false}={}){
    const id=++generation, input=payload();latestKey=JSON.stringify(input);
    $('[data-map-stats]').textContent='배치 계산 중';error('');
    try{const data=await request('/api/gis/parcel',input);if(disposed||id!==generation)return;result=data;currentOrigin=data.origin;draw();if(resetView)fit(true);else setView();onResult(data);}
    catch(e){if(id!==generation||disposed)return;error(e.message);$('[data-map-stats]').textContent='계산 실패 · 입력 확인';}
  }
  function schedule(){clearTimeout(timer);timer=setTimeout(()=>analyse(),160);}
  function zoom(factor){const w=Math.min(15000,Math.max(12,viewport.w*factor)), ratio=w/viewport.w;viewport.x+=(viewport.w-w)/2;viewport.y+=(viewport.h-viewport.h*ratio)/2;viewport.w=w;viewport.h*=ratio;setView();}
  function drawTiles(){
    if(!baseVisible){tiles.replaceChildren();return;}
    // Web Mercator imagery is a contextual background. Parcel predicates always
    // use server-side ellipsoidal AEQD, independently of raster display.
    const {longitude:lon,latitude:lat}=currentOrigin, R=6378137, latRad=lat*Math.PI/180, cos=Math.cos(latRad);
    const z=Math.max(10,Math.min(19,Math.round(Math.log2(2*Math.PI*R*cos*Math.max(svg.clientWidth,640)/(256*viewport.w))))), n=2**z;
    const cx=(lon+180)/360*n, cy=(1-Math.asinh(Math.tan(latRad))/Math.PI)/2*n, metres=2*Math.PI*R*cos/n;
    const x0=Math.floor(cx+viewport.x/metres),x1=Math.floor(cx+(viewport.x+viewport.w)/metres),y0=Math.floor(cy+viewport.y/metres),y1=Math.floor(cy+(viewport.y+viewport.h)/metres);
    const wanted=new Set();let count=0;
    for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++){
      if(y<0||y>=n||count++>=40)continue;const key=`${z}-${x}-${y}`;wanted.add(key);let el=tiles.querySelector(`[data-tile="${key}"]`);
      if(!el){el=document.createElementNS(NS,'foreignObject');el.dataset.tile=key;const img=document.createElement('img');img.alt='';img.draggable=false;img.referrerPolicy='strict-origin-when-cross-origin';img.style.cssText='width:100%;height:100%;display:block';img.src=`https://tile.openstreetmap.org/${z}/${((x%n)+n)%n}/${y}.png`;img.onerror=()=>error('배경지도 수신 실패. 경계·배치 계산은 계속 가능합니다.');el.append(img);tiles.append(el);}
      el.setAttribute('x',(x-cx)*metres);el.setAttribute('y',(y-cy)*metres);el.setAttribute('width',metres+.015);el.setAttribute('height',metres+.015);
    }
    for(const el of [...tiles.children])if(!wanted.has(el.dataset.tile))el.remove();
  }
  async function selectCoordinate(p){
    const id=++generation;clearTimeout(timer);
    try{const origin=await request('/api/gis/coordinate',{...currentOrigin,east_m:p.x,north_m:-p.y});if(disposed||id!==generation)return;boundary=null;sourceLabel='';east=north=0;onChange({latitude:origin.latitude,longitude:origin.longitude});pointMode=false;$('[data-map-action="point"]').setAttribute('aria-pressed','false');$('[data-map-help]').textContent='위치 지정 완료';await analyse({resetView:true});}
    catch(e){if(!disposed&&id===generation)error(e.message);}
  }
  svg.addEventListener('pointerdown',e=>{if(e.button!==0)return;const p=point(e);if(pointMode){selectCoordinate(p);return;}drag={id:e.pointerId,p,startX:e.clientX,startY:e.clientY,viewport:{...viewport},east,north,building:!!e.target.closest('[data-map-part="floor"],[data-map-part="envelope"]')};svg.setPointerCapture(e.pointerId);});
  svg.addEventListener('pointermove',e=>{if(!drag)return;const p=point(e);if(drag.building){east=Math.max(-500,Math.min(500,drag.east+p.x-drag.p.x));north=Math.max(-500,Math.min(500,drag.north-p.y+drag.p.y));const floor=layer.querySelector('[data-map-part="floor"]'),env=layer.querySelector('[data-map-part="envelope"]');for(const el of [floor,env])el?.setAttribute('transform',`translate(${east-drag.east} ${drag.north-north})`);$('[data-map-east]').value=east.toFixed(1);$('[data-map-north]').value=north.toFixed(1);}
    else{viewport.x+=drag.p.x-p.x;viewport.y+=drag.p.y-p.y;setView();}});
  function release(event){if(!drag)return;const previous=drag;drag=null;const clicked=event.type==='pointerup'&&Math.hypot(event.clientX-previous.startX,event.clientY-previous.startY)<4;if(clicked&&!previous.building){selectCoordinate(point(event));return;}if(previous.building&&!clicked){onChange({gis_east_m:east,gis_north_m:north});analyse();}}
  svg.addEventListener('pointerup',release);svg.addEventListener('pointercancel',release);
  svg.addEventListener('wheel',e=>{if(!e.ctrlKey&&document.activeElement!==svg)return;e.preventDefault();zoom(e.deltaY>0?1.2:1/1.2);},{passive:false});
  svg.addEventListener('keydown',e=>{const dirs={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};if(dirs[e.key]){e.preventDefault();viewport.x+=dirs[e.key][0]*viewport.w*.1;viewport.y+=dirs[e.key][1]*viewport.h*.1;setView();}else if(e.key==='+'||e.key==='='){e.preventDefault();zoom(1/1.25);}else if(e.key==='-'){e.preventDefault();zoom(1.25);}else if(e.key==='Home'){e.preventDefault();fit();}});
  host.addEventListener('click',e=>{const action=e.target.closest('[data-map-action]')?.dataset.mapAction;if(!action)return;
    if(action==='search'){searchLocation();return;}
    if(action==='zoom-in')zoom(1/1.3);if(action==='zoom-out')zoom(1.3);if(action==='fit')fit();
    if(action==='center'){east=north=0;onChange({gis_east_m:0,gis_north_m:0});analyse();}
    if(action==='rectangle'){boundary=null;sourceLabel='';onChange({gis_boundary_reset:true,gis_east_m:east,gis_north_m:north});analyse({resetView:true});}
    if(action==='point'){pointMode=!pointMode;e.target.setAttribute('aria-pressed',String(pointMode));$('[data-map-help]').textContent=pointMode?'지도에서 위치 선택':`${currentOrigin.latitude.toFixed(6)}, ${currentOrigin.longitude.toFixed(6)}`;}
    if(action==='basemap'){baseVisible=true;tiles.replaceChildren();drawTiles();}
    if(action==='export'&&result){const blob=new Blob([JSON.stringify({type:'Feature',properties:{source:result.source,geometry_check:result.status},geometry:result.boundary_geojson},null,2)],{type:'application/geo+json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='gyeop-site-boundary.geojson';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  });
  for(const key of ['east','north'])$(`[data-map-${key}]`).addEventListener('change',e=>{if(!e.target.checkValidity()){e.target.reportValidity();return;}if(key==='east')east=Number(e.target.value);else north=Number(e.target.value);onChange({gis_east_m:east,gis_north_m:north});analyse();});
  $('[data-map-upload]').addEventListener('change',async e=>{
    const file=e.target.files?.[0];if(!file)return;if(file.size>180000){error('경계 파일은 180 KB 이하로 제한됩니다.');e.target.value='';return;}
    const id=++generation;clearTimeout(timer);
    try{const next=JSON.parse(await file.text());const validated=await request('/api/gis/boundary-origin',{boundary:next});if(disposed||id!==generation)return;const input={...payload(),...validated.origin,boundary:next,east_m:0,north_m:0,source_label:file.name.slice(0,120)};const data=await request('/api/gis/parcel',input);if(disposed||id!==generation)return;boundary=next;sourceLabel=input.source_label;east=north=0;result=data;currentOrigin=data.origin;observedLocation=[data.origin.latitude,data.origin.longitude];onChange({...data.origin,gis_east_m:0,gis_north_m:0});notice('');error('');draw();fit();onResult(data);}
    catch(exc){if(!disposed&&id===generation)error(exc.message||'GeoJSON 형식 오류');}finally{e.target.value='';}
  });
  const resize=new ResizeObserver(()=>{if(result)setView();});resize.observe(svg);
  analyse({resetView:true});
  return {
    update(){
      if(disposed)return;
      const nextLocation=location(),moved=nextLocation.some((v,i)=>Math.abs(v-observedLocation[i])>1e-6);
      observedLocation=nextLocation;
      if(boundary&&moved){boundary=null;sourceLabel='';east=north=0;result=null;layer.replaceChildren();notice('좌표 변경 · 업로드 경계 해제 · 새 위치의 입력 치수 경계 적용. 실제 필지는 경계 재업로드 필요.');onChange({gis_boundary_reset:true,gis_east_m:0,gis_north_m:0});}
      if(JSON.stringify(payload())!==latestKey){generation++;schedule();}
    },
    refresh(){return analyse();},
    getResult(){return result;},
    check(parameters){return request('/api/gis/parcel',{...payload(),...Object.fromEntries(fields.filter(k=>parameters[k]!==undefined).map(k=>[k,parameters[k]]))});},
    getState(){return {boundary,source_label:sourceLabel,east_m:east,north_m:north};},
    setState(value={}){boundary=value.boundary??null;sourceLabel=value.source_label||'';east=Number(value.east_m)||0;north=Number(value.north_m)||0;observedLocation=location();notice('');return analyse({resetView:true});},
    destroy(){disposed=true;generation++;searchGeneration++;clearTimeout(timer);clearTimeout(tileTimer);resize.disconnect();host.replaceChildren();},
  };
}
