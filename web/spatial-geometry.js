import * as THREE from 'three';
import {moduleBounds,exteriorSegments,validateSpatialPlan,spatialMetrics} from './spatial-plan.js';

const materials=()=>({steel:new THREE.MeshStandardMaterial({color:'#34414b',metalness:.65,roughness:.48}),wall:new THREE.MeshStandardMaterial({color:'#e7e9e8',roughness:.82}),floor:new THREE.MeshStandardMaterial({color:'#b6bbbc',roughness:.92}),glass:new THREE.MeshStandardMaterial({color:'#527887',metalness:.22,roughness:.19,transparent:true,opacity:.65}),roof:new THREE.MeshStandardMaterial({color:'#d6dcdd',metalness:.45,roughness:.52}),pv:new THREE.MeshStandardMaterial({color:'#172e46',metalness:.4,roughness:.28}),screen:new THREE.MeshStandardMaterial({color:'#f0ebe1',metalness:.2,roughness:.62}),door:new THREE.MeshStandardMaterial({color:'#465865',roughness:.58})});
function mark(mesh,id,layer,editable=false,moduleId=null){mesh.name=id;mesh.userData={component_id:id,source_name:id,studio_layer:layer,studio_kind:'part',editable,locked:!editable,module_id:moduleId};mesh.castShadow=true;mesh.receiveShadow=true;return mesh;}
function box(parent,id,layer,size,position,material,editable=false,moduleId=null){const mesh=mark(new THREE.Mesh(new THREE.BoxGeometry(...size),material.clone()),id,layer,editable,moduleId);mesh.position.set(...position);parent.add(mesh);return mesh;}
function rod(parent,id,layer,start,end,material,radius=.055){const a=new THREE.Vector3(...start),b=new THREE.Vector3(...end),length=a.distanceTo(b);const mesh=mark(new THREE.Mesh(new THREE.CylinderGeometry(radius,radius,length,8),material.clone()),id,layer);mesh.position.copy(a).add(b).multiplyScalar(.5);mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),b.sub(a).normalize());parent.add(mesh);return mesh;}

export function buildSpatialGeometry(plan){
 validateSpatialPlan(plan);const root=new THREE.Group();root.name='GCL modular AI · 공간 설계';root.userData.gcl_spatial_plan=JSON.parse(JSON.stringify(plan));root.userData.geometry_mode='spatial';root.userData.north_axis='-Z';root.scale.z=-1;const mat=materials(),nodes=new Set();
 mat.screen.color.set({ivory:'#eee8dd',silver:'#bcc4c8',graphite:'#424b55'}[plan.facade.finish]);
 function footing(x,z){const key=`${x.toFixed(4)}/${z.toFixed(4)}`;if(nodes.has(key))return;nodes.add(key);box(root,'foundation/'+key,'base',[.65,.32,.65],[x,.09,z],mat.floor);}
 for(const m of plan.modules){
  const group=new THREE.Group();group.name='모듈 '+m.id;group.userData={module_id:m.id,locked:true,studio_layer:'structure'};group.position.set(m.x_m,.35+m.floor*3.2,m.z_m);group.rotation.y=m.rotation_deg*Math.PI/180;root.add(group);
  box(group,m.id+'/floor','base',[12,.18,3],[0,0,0],mat.floor,false,m.id);
  for(const x of [-6,-2,2,6])for(const z of [-1.5,1.5]){
   box(group,m.id+`/post/${x}/${z}`,'structure',[.16,3.04,.16],[x,1.61,z],mat.steel,false,m.id);
   if(!m.floor){const v=new THREE.Vector3(x,0,z).applyAxisAngle(new THREE.Vector3(0,1,0),group.rotation.y);footing(v.x+m.x_m,v.z+m.z_m);}
  }
  for(const y of [.16,3.08]){
   for(const z of [-1.5,1.5])box(group,m.id+`/edge/${y}/${z}`,'structure',[12,.28,.14],[0,y,z],mat.steel,false,m.id);
   for(const x of [-6,-2,2,6])box(group,m.id+`/cross/${x}/${y}`,'structure',[.14,.22,3],[x,y,0],mat.steel,false,m.id);
  }
  const covered=plan.modules.some(n=>n.floor===m.floor+1&&n.x_m===m.x_m&&n.z_m===m.z_m&&n.rotation_deg===m.rotation_deg);
  if(covered)continue;
  const pitch=plan.roof.style==='flat'?0:Math.tan(plan.roof.pitch_deg*Math.PI/180),count=plan.roof.style==='folded'?4:plan.roof.style==='gable'?2:1;
  for(let i=0;i<count;i++){
   const width=12/count,x0=-6+i*width,x1=x0+width;
   let left=0,right=0;
   if(plan.roof.style==='mono'){left=0;right=12*pitch;}
   if(plan.roof.style==='gable'){left=i===0?0:6*pitch;right=i===0?6*pitch:0;}
   if(plan.roof.style==='folded'){left=i%2===0?0:width*pitch;right=i%2===0?width*pitch:0;}
   const slope=Math.atan2(right-left,width),length=Math.hypot(width,right-left),centerY=3.35+(left+right)/2;
   const panel=box(group,m.id+'/roof/'+i,'roof',[length,.075,3],[(x0+x1)/2,centerY,0],mat.roof,true,m.id);panel.rotation.z=slope;
   for(const z of [-1.4,0,1.4])rod(group,m.id+`/roof-rib/${i}/${z}`,'frame',[x0,3.26+left,z],[x1,3.26+right,z],mat.steel,.045);
   const pv=box(group,m.id+'/pv/'+i,'roof',[Math.max(.5,length*.68),.035,1.8],[(x0+x1)/2,centerY+.09,-.55],mat.pv,true,m.id);pv.rotation.z=slope;
   for(let stripe=0;stripe<5;stripe++){const bar=box(group,m.id+`/pv-cell/${i}/${stripe}`,'roof',[.012,.005,1.8],[(x0+x1)/2+(stripe-2)*length*.11,centerY+.112+(stripe-2)*length*.11*Math.sin(slope),-.55],mat.roof,false,m.id);bar.rotation.z=slope;}
  }
 }
 let index=0;
 for(const edge of exteriorSegments(plan)){
  const dx=edge.end[0]-edge.start[0],dz=edge.end[1]-edge.start[1],alongX=Math.abs(dx)>1e-7,normal=edge.side==='north'?[0,1]:edge.side==='south'?[0,-1]:edge.side==='east'?[1,0]:[-1,0],count=Math.max(1,Math.ceil(edge.length/3));
  for(let i=0;i<count;i++){
   const span=edge.length/count,ratio=(i+.5)/count,x=edge.start[0]+dx*ratio,z=edge.start[1]+dz*ratio,y=.35+edge.floor*3.2;
   const id=edge.module_id+'/facade/'+edge.side+'/'+edge.start.map(v=>v.toFixed(3)).join('_')+'/'+i;index++;
   const frame=new THREE.Group();frame.position.set(x,y,z);if(!alongX)frame.rotation.y=Math.PI/2;root.add(frame);
   const globalDoorIntervals=plan.circulation.entries.filter(entry=>entry.module_id===edge.module_id&&entry.side===edge.side).map(entry=>{const b=moduleBounds(plan.modules.find(m=>m.id===entry.module_id)),coordinate=alongX?b.x0+(b.x1-b.x0)*entry.position_ratio:b.z0+(b.z1-b.z0)*entry.position_ratio;return[coordinate-.575-(alongX?x:z),coordinate+.575-(alongX?x:z)];});
   const doorIntervals=alongX?globalDoorIntervals:globalDoorIntervals.map(([a,b])=>[-b,-a]);
   const doorEntry=doorIntervals.some(([a,b])=>a<span/2&&b>-span/2);
   if(!doorEntry)box(frame,id+'/sill','shell',[span,.85,.14],[0,.53,0],mat.wall,false,edge.module_id);
   box(frame,id+'/head','shell',[span,.6,.14],[0,2.85,0],mat.wall,false,edge.module_id);
   const windowWidth=span*plan.facade.window_ratio;
   if(doorEntry){let solid=[[-span/2,span/2]];for(const [lo,hi]of doorIntervals)solid=solid.flatMap(([a,b])=>hi<=a||lo>=b?[[a,b]]:[[a,Math.min(b,lo)],[Math.max(a,hi),b]].filter(([c,d])=>d-c>1e-7));solid.forEach(([a,b],j)=>box(frame,id+'/door-pier/'+j,'shell',[b-a,2.45,.14],[(a+b)/2,1.3,0],mat.wall,false,edge.module_id));}
   else for(const sign of [-1,1])box(frame,id+'/pier/'+sign,'shell',[(span-windowWidth)/2,1.7,.14],[sign*(span+windowWidth)/4,1.78,0],mat.wall,false,edge.module_id);
   if(!doorEntry)box(frame,id+'/glass','shell',[windowWidth,1.7,.035],[0,1.78,0],mat.glass,true,edge.module_id);
   if(!doorEntry)for(const sign of [-1,1])box(frame,id+'/jamb/'+sign,'shell',[.045,1.74,.06],[sign*windowWidth/2,1.78,.035],mat.steel,false,edge.module_id);
   const screenY=y+2.22,screenX=x+normal[0]*.36,screenZ=z+normal[1]*.36;
   for(let j=0;j<Math.ceil(span/.65);j++){
    const offset=-span/2+(j+.5)*span/Math.ceil(span/.65);if(globalDoorIntervals.some(([a,b])=>offset>a-.3&&offset<b+.3))continue;
    const fin=box(root,id+'/fin/'+j,'skin',[.055,1.22,.4],[screenX+(alongX?offset:0),screenY,screenZ+(!alongX?offset:0)],mat.screen,true,edge.module_id);
    fin.rotation.y=(alongX?0:Math.PI/2)+(.2+(j%3)*.12);
   }
   const cap=box(root,id+'/canopy','skin',alongX?[span,.065,.78]:[.78,.065,span],[x+normal[0]*.32,y+2.98,z+normal[1]*.32],mat.screen,true,edge.module_id);
   cap.userData.studio_kind='spatial-canopy';
  }
 }
 for(const [i,entry] of plan.circulation.entries.entries()){
  const m=plan.modules.find(n=>n.id===entry.module_id),b=moduleBounds(m),northSouth=['north','south'].includes(entry.side),out=entry.side==='north'?[0,1]:entry.side==='south'?[0,-1]:entry.side==='east'?[1,0]:[-1,0];
  const x=northSouth?b.x0+(b.x1-b.x0)*entry.position_ratio:entry.side==='east'?b.x1:b.x0,z=northSouth?(entry.side==='north'?b.z1:b.z0):b.z0+(b.z1-b.z0)*entry.position_ratio,y=.35+m.floor*3.2;
  box(root,'entry/'+i,'stairs',northSouth?[1.1,2.25,.08]:[.08,2.25,1.1],[x+out[0]*.04,y+1.16,z+out[1]*.04],mat.door,true,m.id);
  for(const sign of [-1,1])box(root,'entry-jamb/'+i+'/'+sign,'shell',northSouth?[.04,2.33,.18]:[.18,2.33,.04],[x+(northSouth?sign*.575:0),y+1.205,z+(!northSouth?sign*.575:0)],mat.steel,false,m.id);
  box(root,'entry-lintel/'+i,'shell',northSouth?[1.19,.045,.18]:[.18,.045,1.19],[x,y+2.38,z],mat.steel,false,m.id);
  if(!m.floor)for(let step=0;step<2;step++)box(root,'step/'+i+'/'+step,'stairs',northSouth?[1.8,.17,.45]:[.45,.17,1.8],[x+out[0]*(.35+step*.44),.17-step*.1,z+out[1]*(.35+step*.44)],mat.floor);
  box(root,'entry-cover/'+i,'roof',northSouth?[2.4,.09,plan.circulation.width_m]:[plan.circulation.width_m,.09,2.4],[x+out[0]*plan.circulation.width_m/2,y+2.55,z+out[1]*plan.circulation.width_m/2],mat.roof,true,m.id);
 }
 root.children.forEach(o=>o.userData.basePosition=o.position.clone());root.updateMatrixWorld(true);root.userData.metrics=spatialMetrics(plan);return root;
}

export function installSpatialGeometry(viewer,plan,parameters,placement={}){
 const next=buildSpatialGeometry(plan);next.rotation.y=(180-parameters.azimuth_deg)*Math.PI/180;next.position.set(placement.east_m??0,0,-(placement.north_m??0));next.userData.gcl_parcel_context=JSON.parse(JSON.stringify(placement));viewer.cancelLoad();viewer.clearSelection();if(viewer.root){viewer.scene.remove(viewer.root);viewer.dispose(viewer.root);}viewer.root=next;viewer.scene.add(next);viewer.layout=parameters.layout;viewer.basis={...parameters,azimuth_deg:180};viewer.eaves=[];viewer.envelopes=[];viewer.envelopeKey=null;viewer.parts=[];next.traverse(node=>{if(node.isMesh)viewer.parts.push(node);});viewer.exploded=false;viewer.clipped=false;viewer.hidden.clear();viewer.selectedObject=null;viewer.spatialPlan=JSON.parse(JSON.stringify(plan));viewer.directEditVersion=(viewer.directEditVersion||0)+1;
 const bounds=new THREE.Box3().setFromObject(next),center=bounds.getCenter(new THREE.Vector3()),size=bounds.getSize(new THREE.Vector3()),distance=Math.max(size.x,size.z,16)*1.6;viewer.controls.maxDistance=Math.max(65,distance*2);viewer.camera.far=Math.max(250,distance*4);viewer.camera.updateProjectionMatrix();viewer.camera.position.copy(center).add(new THREE.Vector3(-distance*.7,distance*.5,distance*.8));viewer.controls.target.copy(center);viewer.cameraMove=null;viewer.controls.update();viewer.root.updateMatrixWorld(true);
 if(viewer.ground){viewer.ground.position.x=center.x;viewer.ground.position.z=center.z;}viewer.lightOrigin=center.clone();if(viewer.sun){const span=Math.max(size.x,size.z,22)*.8;Object.assign(viewer.sun.shadow.camera,{left:-span,right:span,top:span,bottom:-span,far:Math.max(100,distance*2)});viewer.sun.shadow.camera.updateProjectionMatrix();viewer.setRenderSettings?.();}
 window.dispatchEvent(new CustomEvent('model-part-selected',{detail:{viewer,object:null}}));window.dispatchEvent(new CustomEvent('geometry-status',{detail:{status:'ready',key:'spatial',count:viewer.parts.length,revision:false}}));return next;
}
