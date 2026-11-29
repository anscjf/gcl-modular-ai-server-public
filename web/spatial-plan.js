export const MODULE_SIZE={length:12,width:3,height:3.2};
const EPS=1e-7;
export function moduleBounds(m){const width=m.rotation_deg===90?3:12,depth=m.rotation_deg===90?12:3;return{x0:m.x_m-width/2,x1:m.x_m+width/2,z0:m.z_m-depth/2,z1:m.z_m+depth/2};}
const overlap=(a0,a1,b0,b1)=>Math.min(a1,b1)-Math.max(a0,b0);
export function connected(a,b){
 const A=moduleBounds(a),B=moduleBounds(b);
 if(a.floor!==b.floor)return Math.abs(a.floor-b.floor)===1&&a.x_m===b.x_m&&a.z_m===b.z_m&&a.rotation_deg===b.rotation_deg;
 return ((Math.abs(A.x1-B.x0)<EPS||Math.abs(B.x1-A.x0)<EPS)&&overlap(A.z0,A.z1,B.z0,B.z1)>EPS)||((Math.abs(A.z1-B.z0)<EPS||Math.abs(B.z1-A.z0)<EPS)&&overlap(A.x0,A.x1,B.x0,B.x1)>EPS);
}
export function validateSpatialPlan(plan,conditions=null){
 if(plan?.version!==1||!Array.isArray(plan.modules)||plan.modules.length<2||plan.modules.length>12)throw Error('모듈은 2~12개 필요');
 const ids=new Set();
 for(const m of plan.modules){
  if(typeof m.id!=='string'||!/^[A-Za-z][A-Za-z0-9_-]{0,31}$/.test(m.id)||ids.has(m.id)||![m.x_m,m.z_m].every(x=>Number.isFinite(x)&&Math.abs(x)<=250)||![0,1].includes(m.floor)||![0,90].includes(m.rotation_deg))throw Error('모듈 위치·층·방향 확인 필요');ids.add(m.id);
  if(m.floor===1&&!plan.modules.some(n=>n.floor===0&&n.x_m===m.x_m&&n.z_m===m.z_m&&n.rotation_deg===m.rotation_deg))throw Error('상층 골조와 하층 골조의 정렬 필요');
 }
 for(let i=0;i<plan.modules.length;i++)for(let j=i+1;j<plan.modules.length;j++){const a=plan.modules[i],b=plan.modules[j];if(a.floor!==b.floor)continue;const A=moduleBounds(a),B=moduleBounds(b);if(overlap(A.x0,A.x1,B.x0,B.x1)>EPS&&overlap(A.z0,A.z1,B.z0,B.z1)>EPS)throw Error('모듈 중첩 · 배치 수정 필요');}
 const seen=new Set([0]);let changed=true;while(changed){changed=false;for(let i=0;i<plan.modules.length;i++)if(!seen.has(i)&&[...seen].some(j=>connected(plan.modules[i],plan.modules[j]))){seen.add(i);changed=true;}}
 if(seen.size!==plan.modules.length)throw Error('모듈 연결 필요');
 if(!['mono','gable','folded','flat'].includes(plan.roof?.style)||!Number.isFinite(plan.roof.pitch_deg)||plan.roof.pitch_deg<4||plan.roof.pitch_deg>20)throw Error('지붕 형식·경사 확인 필요');
 if(!['ivory','silver','graphite'].includes(plan.facade?.finish)||!Number.isFinite(plan.facade.window_ratio)||plan.facade.window_ratio<.25||plan.facade.window_ratio>.65)throw Error('입면 조건 확인 필요');
 if(!Number.isFinite(plan.circulation?.width_m)||plan.circulation.width_m<1.2||plan.circulation.width_m>3||!Array.isArray(plan.circulation.entries)||!plan.circulation.entries.length)throw Error('출입·통로 조건 확인 필요');
 for(const entry of plan.circulation.entries)if(!ids.has(entry.module_id)||!['north','south','east','west'].includes(entry.side)||!Number.isFinite(entry.position_ratio)||entry.position_ratio<.1||entry.position_ratio>.9)throw Error('출입구 위치 확인 필요');
 const clearances=plan.circulation.entries.map(entry=>{
  const module=plan.modules.find(m=>m.id===entry.module_id);if(module.floor!==0)throw Error('지상층 출입구 필요');
  const b=moduleBounds(module),w=plan.circulation.width_m,alongX=['north','south'].includes(entry.side),low=alongX?b.x0:b.z0,high=alongX?b.x1:b.z1,center=low+(high-low)*entry.position_ratio;
  if(center-w/2<low-EPS||center+w/2>high+EPS)throw Error('출입 통로 폭 확보 필요');
  const clear=entry.side==='north'?{x0:center-w/2,x1:center+w/2,z0:b.z1,z1:b.z1+w}:entry.side==='south'?{x0:center-w/2,x1:center+w/2,z0:b.z0-w,z1:b.z0}:entry.side==='east'?{x0:b.x1,x1:b.x1+w,z0:center-w/2,z1:center+w/2}:{x0:b.x0-w,x1:b.x0,z0:center-w/2,z1:center+w/2};
  for(const other of plan.modules.filter(m=>m.floor===0)){const a=moduleBounds(other);if(overlap(clear.x0,clear.x1,a.x0,a.x1)>EPS&&overlap(clear.z0,clear.z1,a.z0,a.z1)>EPS)throw Error('출입 통로와 모듈 충돌');}
  return clear;
 });
 const metrics=spatialMetrics(plan);
 if(conditions){
  if(Math.max(...plan.modules.map(m=>m.floor))+1>conditions.max_storeys)throw Error('허용 층수 초과');
  if(plan.modules.length!==conditions.module_count)throw Error('계획 모듈 수 불일치');
  const halfX=conditions.site_width_m/2-conditions.setback_m,halfZ=conditions.site_depth_m/2-conditions.setback_m;
  if([...plan.modules.map(moduleBounds),...clearances].some(b=>b.x0 < -halfX-EPS||b.x1>halfX+EPS||b.z0 < -halfZ-EPS||b.z1>halfZ+EPS))throw Error('부지 이격거리 초과');
 }
 return plan;
}
export function spatialMetrics(plan){const rects=plan.modules.map(moduleBounds);return{module_count:plan.modules.length,storeys:Math.max(...plan.modules.map(m=>m.floor))+1,gross_floor_area_m2:36*plan.modules.length,footprint_m2:36*plan.modules.filter(m=>m.floor===0).length,width_m:Math.max(...rects.map(r=>r.x1))-Math.min(...rects.map(r=>r.x0)),depth_m:Math.max(...rects.map(r=>r.z1))-Math.min(...rects.map(r=>r.z0))};}
// Subtract every shared interval. Only the building perimeter receives walls
// and outer screens, including partial joins and rotated L/U compositions.
export function exteriorSegments(plan){
 const output=[];
 for(const m of plan.modules){const r=moduleBounds(m);
  for(const side of ['south','north','west','east']){
   const horizontal=side==='south'||side==='north',line=side==='south'?r.z0:side==='north'?r.z1:side==='west'?r.x0:r.x1;
   let intervals=[[horizontal?r.x0:r.z0,horizontal?r.x1:r.z1]];
   for(const n of plan.modules){if(n===m||n.floor!==m.floor)continue;const b=moduleBounds(n),edge=side==='south'?b.z1:side==='north'?b.z0:side==='west'?b.x1:b.x0;if(Math.abs(edge-line)>EPS)continue;
    const lo=horizontal?b.x0:b.z0,hi=horizontal?b.x1:b.z1;
    intervals=intervals.flatMap(([a,z])=>hi<=a+EPS||lo>=z-EPS?[[a,z]]:[[a,Math.min(z,lo)],[Math.max(a,hi),z]].filter(([x,y])=>y-x>EPS));
   }
   for(const [a,b] of intervals)output.push({module_id:m.id,floor:m.floor,side,length:b-a,start:horizontal?[a,line]:[line,a],end:horizontal?[b,line]:[line,b]});
  }
 }
 return output;
}
