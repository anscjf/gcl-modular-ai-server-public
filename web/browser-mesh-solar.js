import * as THREE from 'three';
import {createModelSnapshot,disposeModelSnapshot} from './browser-model-export.js';
import {METHOD} from './browser-solar-kernel.js';
const hash=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),sub=(a,b)=>a.map((v,i)=>v-b[i]),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const normal=v=>{const length=Math.hypot(...v);return v.map(x=>x/length);};
const world=v=>[v.x,-v.z,v.y];
export function extractSolarGeometry(root,grid_n){
 const snapshot=createModelSnapshot(root),triangles=[],windows=[];const origin=world(new THREE.Vector3().setFromMatrixPosition(snapshot.matrixWorld));
 try{snapshot.traverse(mesh=>{
  if(!mesh.isMesh)return;let meta={};for(let item=mesh;item;item=item.parent)meta={...item.userData,...meta};
  const name=meta.component_id||meta.source_name||mesh.name,source=meta.source_name||mesh.name;
  const glazing=meta.component_class==='glazing'||/^(Perimeter_glass|End_glazing)/.test(source)||/\/facade\/.+\/glass$/.test(name);
  const transparent=glazing||/glass|glazing|clerestoryscreen/i.test(source)||(Array.isArray(mesh.material)?mesh.material:[mesh.material]).some(m=>/glass|glazing/i.test(m.name)||m.transmission>0);
  const pos=mesh.geometry.attributes.position,index=mesh.geometry.index,points=Array.from({length:pos.count},(_,i)=>world(new THREE.Vector3().fromBufferAttribute(pos,i).applyMatrix4(mesh.matrixWorld)));
  if(points.some(p=>p.some(v=>!Number.isFinite(v)||Math.abs(v)>2000)))throw Error('미터 단위 모델 좌표 확인 필요');
  const faces=[];for(let i=0;i<(index?index.count:pos.count);i+=3){const ids=[0,1,2].map(j=>index?index.getX(i+j):i+j),t=ids.map(j=>points[j]);if(!glazing&&!transparent)triangles.push(...t.flat());if(glazing)faces.push(t);}
  if(!glazing)return;
  const center=points.reduce((a,p)=>a.map((v,i)=>v+p[i]/points.length),[0,0,0]);let outward=sub(center,origin);outward[2]=0;
  const side=/\/facade\/(north|south|east|west)\//.exec(name)?.[1];
  if(side){const local={north:[0,0,1],south:[0,0,-1],east:[1,0,0],west:[-1,0,0]}[side];outward=sub(world(new THREE.Vector3(...local).applyMatrix4(snapshot.matrixWorld)),origin);}
  const groups=[];for(const tri of faces){const vec=cross(sub(tri[1],tri[0]),sub(tri[2],tri[0])),area=Math.hypot(...vec)/2;if(area<1e-10)continue;let n=normal(vec);if(Math.abs(n[2])>.01)continue;if(dot(n,outward)<0)n=n.map(v=>-v);const d=dot(n,tri[0]);let group=groups.find(g=>dot(g.normal,n)>.999999&&Math.abs(g.d-d)<1e-5);if(!group){group={normal:n,d,area:0,points:[]};groups.push(group);}group.area+=area;group.points.push(...tri);}
  groups.sort((a,b)=>b.area-a.area||b.d-a.d);const face=groups[0];if(!face)throw Error('수직 창면 추출 불가: '+name);
  // Of equal-area front/back faces choose the outward surface, not its centre.
  const selected=groups.filter(g=>Math.abs(g.area-face.area)<Math.max(1e-5,face.area*1e-5)).sort((a,b)=>b.d-a.d)[0],n=selected.normal,h=normal(cross([0,0,1],n)),v=cross(n,h),uv=selected.points.map(p=>[dot(p,h),dot(p,v)]),lo=[Math.min(...uv.map(p=>p[0])),Math.min(...uv.map(p=>p[1]))],hi=[Math.max(...uv.map(p=>p[0])),Math.max(...uv.map(p=>p[1]))],area=(hi[0]-lo[0])*(hi[1]-lo[1]);
  if(area<.01||area>100||Math.abs(area-selected.area)>Math.max(1e-4,area*1e-5)||[[lo[0],lo[1]],[lo[0],hi[1]],[hi[0],lo[1]],[hi[0],hi[1]]].some(c=>!uv.some(p=>Math.hypot(p[0]-c[0],p[1]-c[1])<1e-4)))throw Error('직사각형 창면 확인 불가: '+name);
  const point=(u,w)=>n.map((d,i)=>d*(selected.d+1e-4)+h[i]*u+v[i]*w),samples=[];for(let i=0;i<grid_n;i++)for(let j=0;j<grid_n;j++)samples.push(point(lo[0]+(i+.5)/grid_n*(hi[0]-lo[0]),lo[1]+(j+.5)/grid_n*(hi[1]-lo[1])));
  windows.push({id:name,area_m2:area,normal:n,center_m:point((lo[0]+hi[0])/2,(lo[1]+hi[1])/2),samples});
 });if(!windows.length||windows.length>128||triangles.length>3600000)throw Error('창면 또는 모델 복잡도 한도 확인 필요');return{triangles:new Float64Array(triangles),windows};}finally{disposeModelSnapshot(snapshot);}
}
export async function runBrowserSolar(ctx,grid_n,{signal,onProgress=()=>{}}={}){
 await ctx.ensureViewer();if(signal?.aborted)throw Error('일사 계산 취소');const viewer=ctx.getViewer();if(!viewer?.root||viewer.transformDragging||viewer.geometryNeedsRebuild(ctx.params()))throw Error('현재 모델 편집 완료 후 일사 계산 가능');viewer.apply(ctx.params());
 const parameters=JSON.parse(JSON.stringify(ctx.params())),geometry=extractSolarGeometry(viewer.root,grid_n);
 const triangleHash=await hash(geometry.triangles.buffer),geometry_sha256=await hash(new TextEncoder().encode(triangleHash+JSON.stringify(geometry.windows)));
 const climate=await ctx.api('/api/public/solar/weather',{latitude:parameters.latitude,longitude:parameters.longitude});if(signal?.aborted)throw Error('일사 계산 취소');
 const result=await new Promise((resolve,reject)=>{const worker=new Worker('/static/browser-mesh-solar-worker.js',{type:'module'}),timer=setTimeout(()=>finish(null,Error('기기 계산 시간 한도 · 격자 4로 재시도 필요')),120000);
  const abort=()=>finish(null,Error('조건 변경 · 일사 계산 취소'));function finish(value,error){clearTimeout(timer);signal?.removeEventListener('abort',abort);worker.terminate();error?reject(error):resolve(value);}
  signal?.addEventListener('abort',abort,{once:true});worker.onmessage=event=>{const data=event.data;if(data.type==='progress')onProgress(data.data);else if(data.type==='result')finish(data.result);else finish(null,Error(data.error));};worker.onerror=()=>finish(null,Error('브라우저 계산 작업 실패'));worker.postMessage({...geometry,weather:climate,grid_n},[geometry.triangles.buffer]);
 });result.parameters=parameters;result.geometry_sha256=geometry_sha256;result.weather=climate.weather;result.source='browser-edited-model';result.revision_id=null;
 result.input_fingerprint=await hash(new TextEncoder().encode(JSON.stringify({parameters,geometry_sha256,weather:climate.weather.sha256,grid_n,method:METHOD})));
 result.limitations=['현재 기기에서 실제 편집 모델의 광선 교차 계산. 서버가 형상·차폐 결과를 독립 재검증하지 않음.','직사각형 수직 창면 및 불투과 삼각형 기준. 유리 투과율·산란광·반사광·실내 열취득·냉난방 부하 제외.','대전 표준기상년 적용. 대상지 관측기상·주변 지형·건물 미반영.','분해도·레이어 숨김·단면 보기 제외, 직접 편집된 부재 형상 반영. 격자 수렴 검토 별도.'];return result;
}
export function solarReportBody(result,project_name){return{project_name,parameters:result.parameters,geometry_sha256:result.geometry_sha256,weather_sha256:result.weather.sha256,grid_n:result.grid_n,method:METHOD,windows:result.windows.map(({id,area_m2,normal,center_m,monthly})=>({id,area_m2,normal,center_m,monthly})),monthly:result.monthly,summary:result.summary};}
