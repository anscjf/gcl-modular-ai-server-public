import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
import * as THREE from 'three';
import {prepareEave,applyEave} from './eave-geometry.js';
import {loadFinishContract,applyFinish} from './finish-contract.js';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {serializeBrowserModel} from './browser-model-export.js';
const envelopeMetadata=fetch('/static/models/envelope-metadata.json').then(r=>{if(!r.ok)throw new Error('외피 편집 기준자료 수신 실패');return r.json()});
const openingRatio=value=>Math.abs(value-43.6)<1e-8?.66:Math.sqrt(value/100);
const rad=value=>value*Math.PI/180;

export const layers={structure:'모듈 골조',shell:'단열·기밀 외벽',joints:'모듈 이음부',services:'급배기·열회수 설비',base:'기초·바닥',stairs:'외부 계단',frame:'외곽 경사 골조',skin:'입체 차양 외피',roof:'상부 차양·태양광'};
export class ModelViewer {
 constructor(host,onSelect){
  this.host=host;this.onSelect=onSelect;this.scene=new THREE.Scene();this.scene.background=new THREE.Color('#eceeed');
  this.renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});this.renderer.setPixelRatio(Math.min(devicePixelRatio,1.8));this.renderer.shadowMap.enabled=true;this.renderer.shadowMap.type=THREE.PCFSoftShadowMap;this.renderer.toneMapping=THREE.ACESFilmicToneMapping;this.renderer.toneMappingExposure=1.0;this.renderer.setClearColor('#edf0f2');host.append(this.renderer.domElement);const studioRoom=new RoomEnvironment();const environmentBaker=new THREE.PMREMGenerator(this.renderer);this.environmentTarget=environmentBaker.fromScene(studioRoom,.045);this.scene.environment=this.environmentTarget.texture;this.scene.environmentIntensity=.65;studioRoom.dispose();environmentBaker.dispose();
  this.camera=new THREE.PerspectiveCamera(34,1,.1,250);this.controls=new OrbitControls(this.camera,this.renderer.domElement);this.controls.enableDamping=true;this.controls.minDistance=10;this.controls.maxDistance=65;this.controls.maxPolarAngle=Math.PI*.49;
  this.ambient=new THREE.HemisphereLight(0xffffff,0x7e8a9a,1.15);this.scene.add(this.ambient);const sun=new THREE.DirectionalLight(0xfff7e9,3.0);this.sun=sun;sun.position.set(-12,26,16);sun.castShadow=true;sun.shadow.mapSize.set(2048,2048);sun.shadow.radius=3;Object.assign(sun.shadow.camera,{left:-22,right:22,top:22,bottom:-22,near:1,far:75});sun.shadow.normalBias=.035;sun.shadow.bias=-.00012;this.scene.add(sun);const fill=new THREE.DirectionalLight(0xdbe6f2,.8);this.fill=fill;fill.position.set(15,9,-15);this.scene.add(fill);
  const ground=new THREE.Mesh(new THREE.PlaneGeometry(180,180),new THREE.MeshStandardMaterial({color:0xeceeed,roughness:1}));ground.rotation.x=-Math.PI/2;ground.position.y=-.07;ground.receiveShadow=true;this.ground=ground;this.scene.add(ground);this.renderSettings={lighting:'daylight',direction:35,elevation:48,exposure:1,quality:'standard'};
  this.plane=new THREE.Plane(new THREE.Vector3(0,0,-1),0);this.renderer.localClippingEnabled=true;this.ray=new THREE.Raycaster();this.pointer=new THREE.Vector2();this.hidden=new Set();this.animating=true;this.generation=0;
  let down;host.addEventListener('pointerdown',e=>down=[e.clientX,e.clientY]);host.addEventListener('pointerup',e=>{if(down&&Math.hypot(e.clientX-down[0],e.clientY-down[1])<4)this.pick(e)});
  this.resize=new ResizeObserver(()=>{const {width,height}=host.getBoundingClientRect();if(width<1||height<1)return;this.camera.aspect=width/height;this.camera.updateProjectionMatrix();this.renderer.setSize(width,height)});this.resize.observe(host);this.controls.addEventListener('start',()=>this.cameraMove=null);this.render();
 }
 render(){requestAnimationFrame(()=>this.render());if(!this.host.clientWidth||document.hidden)return;if(this.cameraMove){const m=this.cameraMove,t=Math.min(1,(performance.now()-m.start)/280),q=t*t*(3-2*t);this.camera.position.lerpVectors(m.from,m.to,q);this.controls.target.lerpVectors(m.fromTarget,m.target,q);if(t===1)this.cameraMove=null;}this.controls.update();if(this.root){this.root.children.forEach(o=>{if(!o.userData.basePosition)return;const layer=o.userData.studio_layer;const target=o.userData.basePosition.clone();if(this.exploded){const d={roof:[0,5,0],skin:[0,0,4],frame:[0,0,2],services:[3,0,0],shell:[0,0,-2],joints:[0,.5,0]}[layer]||[0,0,0];target.add(new THREE.Vector3(...d))}o.position.lerp(target,.09)})}this.renderer.render(this.scene,this.camera)}
 cancelLoad(){this.loadAbort?.abort();this.generation++;}
 async load(layout,url=null,basis=null){this.loadAbort?.abort();this.loadAbort=new AbortController();const gen=++this.generation;const loader=new GLTFLoader();const token=sessionStorage.getItem('gyeop-api-key');const address=url||`/static/models/${layout}.glb`;const headers=url&&token?{'X-API-Key':token}:{};const [buffer,allMetadata,finishContract]=await Promise.all([fetch(address,{headers,signal:this.loadAbort.signal}).then(r=>{if(!r.ok)throw Error('모델 파일 수신 실패 · '+r.status);return r.arrayBuffer()}),envelopeMetadata,loadFinishContract()]);if(gen!==this.generation)return;this.finishContract=finishContract;const gltf=await loader.parseAsync(buffer,'');const metadata=allMetadata[layout]||{};if(gen!==this.generation){this.dispose(gltf.scene);return}if(this.root){this.scene.remove(this.root);this.dispose(this.root)}this.layout=layout;this.basis={azimuth_deg:180,projection_m:.85,drop_m:.1,roof_slope_deg:9.62,porosity_pct:43.6,roof_profile:'stepped',facade_pattern:'triangular',...(basis||{})};this.root=gltf.scene;this.root.rotation.y=THREE.MathUtils.degToRad(this.basis.azimuth_deg-180);this.root.updateMatrixWorld(true);this.root.children.forEach(o=>o.userData.basePosition=o.position.clone());this.parts=[];this.eaves=[];this.envelopes=[];this.envelopeKey=null;
  this.root.traverse(o=>{if(!o.isMesh)return;let n=o,meta={};while(n&&n!==this.root){meta={...n.userData,...meta};n=n.parent}Object.assign(o.userData,meta);this.parts.push(o);o.castShadow=true;o.receiveShadow=true;o.material=Array.isArray(o.material)?o.material.map(m=>this.material(m)):this.material(o.material);
   const envelope=meta.envelope_meta?JSON.parse(meta.envelope_meta):metadata[meta.source_name];if(envelope?.roof)envelope.roof={...metadata[meta.source_name]?.roof,...envelope.roof};if(envelope?.roof||envelope?.porosity||envelope?.fin)this.prepareEnvelope(o,envelope);
   if(meta.studio_kind==='eave'){o.geometry=o.geometry.clone();const recipe=envelope?.eave||metadata[meta.source_name]?.eave;if(!recipe)throw Error('차양 편집 기준자료 없음 · 모델 자료 갱신 필요');this.eaves.push(prepareEave(o,recipe,this.basis))}
  });this.lightOrigin=new THREE.Vector3();this.ground.position.x=0;this.ground.position.z=0;this.camera.far=250;this.camera.updateProjectionMatrix();this.controls.maxDistance=65;Object.assign(this.sun.shadow.camera,{left:-22,right:22,top:22,bottom:-22,near:1,far:75});this.sun.shadow.camera.updateProjectionMatrix();this.setRenderSettings();this.scene.add(this.root);this.exploded=false;this.clipped=false;this.hidden.clear();this.view('iso');return this.parts.length;
 }

 prepareEnvelope(mesh,meta){
  mesh.geometry=mesh.geometry.clone();const positions=mesh.geometry.attributes.position.array.slice(),matrix=mesh.matrixWorld.clone(),inverse=matrix.clone().invert();const anchors=[],map=new Int32Array(positions.length/3).fill(-1),grid=new Map(),size=.008;
  // Older generated clerestory plates predate explicit support-plane metadata.
  // Their +X surface normal and offset -1 put the source plane at maximum X.
  if(meta.roof?.support&&meta.roof.support_plane_x===undefined&&mesh.userData.source_name?.includes('_ClerestoryScreen_')){const p=new THREE.Vector3();let x=-Infinity;for(let i=0;i<positions.length;i+=3){p.fromArray(positions,i).applyMatrix4(matrix);x=Math.max(x,p.x);}meta.roof={...meta.roof,support_plane_x:x};}
  const key=(x,y,z)=>`${x},${y},${z}`;
  if(meta.porosity){const ratio=openingRatio(this.basis.porosity_pct);for(const triangle of meta.porosity.triangles){const outer=triangle.map(p=>new THREE.Vector3(p[0],p[2],-p[1]));const normal=outer[1].clone().sub(outer[0]).cross(outer[2].clone().sub(outer[0])).normalize(),center=outer.reduce((sum,v)=>sum.add(v),new THREE.Vector3()).multiplyScalar(1/3);for(const vertex of outer){const direction=vertex.clone().sub(center),position=center.clone().addScaledVector(direction,ratio),index=anchors.length;anchors.push({position,direction,normal});const k=key(Math.floor(position.x/size),Math.floor(position.y/size),Math.floor(position.z/size));if(!grid.has(k))grid.set(k,[]);grid.get(k).push(index)}}
   const v=new THREE.Vector3();for(let i=0;i<map.length;i++){v.fromArray(positions,i*3).applyMatrix4(matrix);const cell=[Math.floor(v.x/size),Math.floor(v.y/size),Math.floor(v.z/size)];let best=.006**2;for(let x=-1;x<=1;x++)for(let y=-1;y<=1;y++)for(let z=-1;z<=1;z++){for(const index of grid.get(key(cell[0]+x,cell[1]+y,cell[2]+z))||[]){const anchor=anchors[index],offset=v.clone().sub(anchor.position),normalDistance=offset.dot(anchor.normal),distance=offset.lengthSq();if(distance-normalDistance*normalDistance<1e-8&&distance<best){best=distance;map[i]=index}}}}
  }
  this.envelopes.push({mesh,meta,positions,matrix,inverse,anchors,map});
 }
 applyEnvelope(p){
  const key=`${p.roof_slope_deg??9.62}/${p.porosity_pct??43.6}`;if(this.envelopeKey===key)return;this.envelopeKey=key;
  const slope=p.roof_slope_deg??9.62,porosity=p.porosity_pct??43.6,delta=Math.tan(rad(slope))-Math.tan(rad(this.basis.roof_slope_deg)),openingDelta=openingRatio(porosity)-openingRatio(this.basis.porosity_pct),v=new THREE.Vector3();
  for(const item of this.envelopes||[]){const {mesh,meta,positions,matrix,inverse,anchors,map}=item,attr=mesh.geometry.attributes.position;for(let i=0;i<attr.count;i++){v.fromArray(positions,i*3).applyMatrix4(matrix);if(meta.roof){const r=meta.roof,sign=r.direction??1,roofX=r.support_plane_x??v.x;let weight=1;if(r.support){const currentTop=r.top_z+(roofX-r.left_x)*sign*(Math.tan(rad(this.basis.roof_slope_deg))-Math.tan(rad(9.62)));weight=Math.max(0,Math.min(1,(v.y-r.bottom_z)/Math.max(.000001,currentTop-r.bottom_z)))}if(r.surface_z_left!==undefined){const before=Math.atan(sign*Math.tan(rad(this.basis.roof_slope_deg))),after=Math.atan(sign*Math.tan(rad(slope))),distance=(v.y-r.surface_z_left-(v.x-r.left_x)*Math.tan(before))*Math.cos(before),surfaceX=v.x+distance*Math.sin(before),surfaceY=v.y-distance*Math.cos(before);v.x=surfaceX-distance*Math.sin(after);v.y=surfaceY+(surfaceX-r.left_x)*sign*delta+distance*Math.cos(after)}else v.y+=(roofX-r.left_x)*sign*delta*weight}if(meta.fin){const fin=meta.fin,center=new THREE.Vector3(fin.center[0],fin.center[2],-fin.center[1]),direction=new THREE.Vector3(fin.direction[0],fin.direction[2],-fin.direction[1]),side=Math.sign(v.x-center.x);v.addScaledVector(direction,side*fin.pitch*(this.basis.porosity_pct-porosity)/200)}if(map[i]>=0)v.addScaledVector(anchors[map[i]].direction,openingDelta);v.applyMatrix4(inverse);attr.setXYZ(i,v.x,v.y,v.z)}attr.needsUpdate=true;mesh.geometry.computeVertexNormals();mesh.geometry.computeBoundingSphere();mesh.geometry.computeBoundingBox()}
 }
 material(m){
  const material=m.clone();material.side=THREE.DoubleSide;
  if(material.isMeshStandardMaterial){
   material.envMapIntensity=.8;
   material.roughness=Math.max(.22,Math.min(.9,material.roughness));
   if(material.opacity<.9){material.opacity=.72;material.transparent=true;material.depthWrite=false;material.roughness=.17;material.envMapIntensity=1.1;}
  }
  return material;
 }
 setFinish(finish='original'){
  const result=applyFinish(this.parts||[],this.finishContract,finish);if(finish!==this.currentFinish)this.finishRevision=(this.finishRevision??0)+1;this.currentFinish=finish;return result;
 }
 exportStateKey(){return `${this.generation}/${this.root?.uuid??''}/${this.currentFinish??'original'}/${this.finishRevision??0}/${this.directEditVersion??0}`;}
 exportGLB(metadata){return serializeBrowserModel(this.root,metadata);}
 setRenderSettings(changes={}){
  this.renderSettings={...this.renderSettings,...changes};const s=this.renderSettings;
  const a=THREE.MathUtils.degToRad(s.direction),h=THREE.MathUtils.degToRad(s.elevation);
  this.sun.position.set(32*Math.cos(h)*Math.sin(a),32*Math.sin(h),32*Math.cos(h)*Math.cos(a)).add(this.lightOrigin||new THREE.Vector3());
  if(this.lightOrigin){this.sun.target.position.copy(this.lightOrigin);if(!this.sun.target.parent)this.scene.add(this.sun.target);this.sun.target.updateMatrixWorld();}
  this.renderer.toneMappingExposure=s.exposure;
  this.sun.intensity=s.lighting==='studio'?1.8:3;
  this.ambient.intensity=s.lighting==='studio'?1.6:1.15;
  this.scene.environmentIntensity=s.lighting==='studio'?.9:.65;
  this.sun.color.set(s.lighting==='warm'?'#ffe1b2':'#fff7e9');
  const shade=s.lighting==='studio'?'#e9edf0':'#eceeed';this.scene.background.set(shade);this.ground.material.color.set(shade);
  this.renderer.setPixelRatio(Math.min(devicePixelRatio,s.quality==='high'?2:1.35));
  const shadowSize=s.quality==='high'?4096:2048;
  if(this.sun.shadow.mapSize.x!==shadowSize){this.sun.shadow.mapSize.set(shadowSize,shadowSize);if(this.sun.shadow.map){this.sun.shadow.map.dispose();this.sun.shadow.map=null;}}
 }
 dispose(root){root.traverse(o=>{if(o.isMesh){o.geometry.dispose();(Array.isArray(o.material)?o.material:[o.material]).forEach(m=>m.dispose())}})}
 geometryNeedsRebuild(p){if(this.root?.userData.geometry_mode==='spatial')return false;return (p.roof_profile??'stepped')!==(this.basis?.roof_profile??'stepped')||(p.facade_pattern??'triangular')!==(this.basis?.facade_pattern??'triangular')}
 apply(p){if(!this.root)return;if(this.root.userData.geometry_mode==='spatial'){this.root.rotation.y=THREE.MathUtils.degToRad(180-p.azimuth_deg);this.root.updateMatrixWorld(true);return true;}if(this.geometryNeedsRebuild(p))return false;this.applyEnvelope(p);this.root.rotation.y=THREE.MathUtils.degToRad(this.basis.azimuth_deg-p.azimuth_deg);this.eaves.forEach(item=>applyEave(item,p));this.root.updateMatrixWorld(true)}
 view(mode){const y=this.layout==='eight'?3.1:1.7;let target=new THREE.Vector3(0,y,0),pos=mode==='top'?new THREE.Vector3(0,35,.01):mode==='front'?new THREE.Vector3(0,y+1,32):new THREE.Vector3(-20,14,23);if(this.root?.userData.geometry_mode==='spatial'){const bounds=new THREE.Box3().setFromObject(this.root),size=bounds.getSize(new THREE.Vector3()),distance=Math.max(size.x,size.z,size.y*2,12)*1.7;target=bounds.getCenter(new THREE.Vector3());pos=target.clone().add(mode==='top'?new THREE.Vector3(0,distance,.01):mode==='front'?new THREE.Vector3(0,1,distance):new THREE.Vector3(-distance*.7,distance*.5,distance*.8));}else if(this.layout==='eight')pos.multiplyScalar(1.15);if(this.root&&this.camera.position.lengthSq()>1&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches){this.cameraMove={from:this.camera.position.clone(),to:pos,fromTarget:this.controls.target.clone(),target,start:performance.now()};}else{this.camera.position.copy(pos);this.controls.target.copy(target);this.controls.update();}this.camera.clearViewOffset();this.camera.updateProjectionMatrix()}
 toggleLayer(layer,visible){if(visible)this.hidden.delete(layer);else this.hidden.add(layer);this.parts.forEach(o=>{o.visible=!this.hidden.has(o.userData.studio_layer)})}
 section(on){this.clipped=on;this.parts.forEach(o=>(Array.isArray(o.material)?o.material:[o.material]).forEach(m=>{m.clippingPlanes=on?[this.plane]:[];m.needsUpdate=true}))}
 highlight(layer){this.clearSelection();this.parts.filter(o=>o.userData.studio_layer===layer).forEach(o=>this.tint(o));}
 tint(o){(Array.isArray(o.material)?o.material:[o.material]).forEach(m=>{if(m.emissive){m.userData.oldEmissive=m.emissive.clone();m.userData.oldEmissiveIntensity=m.emissiveIntensity;m.emissive.set(0x315ee8);m.emissiveIntensity=.3}})}
 clearSelection(){this.parts?.forEach(o=>(Array.isArray(o.material)?o.material:[o.material]).forEach(m=>{if(m.userData.oldEmissive){m.emissive.copy(m.userData.oldEmissive);m.emissiveIntensity=m.userData.oldEmissiveIntensity;delete m.userData.oldEmissive;delete m.userData.oldEmissiveIntensity}}))}
 pick(e){if(!this.root||this.transformEditing||this.transformDragging)return;const r=this.host.getBoundingClientRect();this.pointer.set((e.clientX-r.left)/r.width*2-1,-(e.clientY-r.top)/r.height*2+1);this.ray.setFromCamera(this.pointer,this.camera);const hit=this.ray.intersectObjects(this.parts).find(h=>h.object.visible&&(!this.clipped||this.plane.distanceToPoint(h.point)>=0));this.clearSelection();this.selectedObject=hit?.object??null;if(hit){this.tint(hit.object);this.onSelect({...hit.object.userData,world_dimensions:new THREE.Box3().setFromObject(hit.object).getSize(new THREE.Vector3()).toArray()})}else this.onSelect(null);window.dispatchEvent(new CustomEvent('model-part-selected',{detail:{viewer:this,object:this.selectedObject}}));}
 cameraSnapshot(){
  if(!this.root)throw Error('모델 로딩 완료 후 시점 저장 가능');
  if(this.exploded||this.clipped||this.hidden.size)throw Error('분해·단면·레이어 숨김 해제 후 시점 저장 가능');
  const round=v=>Math.round(v*1e6)/1e6;
  const view={position:this.camera.position.toArray().map(round),target:this.controls.target.toArray().map(round),up:this.camera.up.toArray().map(round),fov_deg:round(this.camera.getEffectiveFOV()),aspect:round(this.camera.aspect)};
  if(![...view.position,...view.target,...view.up,view.fov_deg,view.aspect].every(Number.isFinite)||view.aspect<.5||view.aspect>3)throw Error('출력 화면 비율은 1:2~3:1 범위 필요');
  return view;
 }
 settleCameraForCapture(){
  if(this.transformDragging)throw Error('부재 이동 완료 후 이미지 생성 가능');
  const damping=this.controls.enableDamping,autoRotate=this.controls.autoRotate;
  try{
   if(this.cameraMove){this.camera.position.copy(this.cameraMove.to);this.controls.target.copy(this.cameraMove.target);this.cameraMove=null;}
   // Apply the remaining orbit/pan delta and distance/angle clamps once. With
   // damping disabled, OrbitControls clears its delta instead of decaying it
   // after the PNG has already been captured.
   this.controls.enableDamping=false;this.controls.autoRotate=false;this.controls.update();
   this.camera.updateMatrixWorld(true);
  }finally{this.controls.enableDamping=damping;this.controls.autoRotate=autoRotate;}
  return this.cameraSnapshot();
 }
 capture(width=2048){
  const oldSize=this.renderer.getSize(new THREE.Vector2()),pixelRatio=this.renderer.getPixelRatio(),aspect=this.camera.aspect;
  const helpers=[];this.scene.traverse(node=>{if(node.userData?.presentation_only){helpers.push([node,node.visible]);node.visible=false;}});
  const selection=[];for(const part of this.parts||[])for(const material of Array.isArray(part.material)?part.material:[part.material])if(material.userData?.oldEmissive){selection.push([material,material.emissive.clone(),material.emissiveIntensity]);material.emissive.copy(material.userData.oldEmissive);material.emissiveIntensity=material.userData.oldEmissiveIntensity;}
  try{const height=Math.round(width/aspect);this.renderer.setPixelRatio(1);this.renderer.setSize(width,height,false);this.camera.aspect=width/height;this.camera.updateProjectionMatrix();this.renderer.render(this.scene,this.camera);return this.renderer.domElement.toDataURL('image/png');}
  finally{for(const [node,visible]of helpers)node.visible=visible;for(const [material,color,intensity]of selection){material.emissive.copy(color);material.emissiveIntensity=intensity;}this.renderer.setPixelRatio(pixelRatio);this.renderer.setSize(oldSize.x,oldSize.y,false);this.camera.aspect=aspect;this.camera.updateProjectionMatrix();}
 }

}

