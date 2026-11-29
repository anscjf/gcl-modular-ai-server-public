import * as THREE from 'three';
// Blender source: 25 x 13 quadrilateral shell, Solidify (offset -1, even off).
// Surface vertex normals are corner-angle weighted, before triangulated export.
export function eaveVertices(recipe,parameters){
 const qn=recipe.segments_q,rows=recipe.x_rows.length,sign=recipe.face==='S'?-1:1;
 const surface=[],normals=[];
 for(let i=0;i<rows;i++)for(let j=0;j<=qn;j++){
  const t=-1+2*i/(rows-1),q=j/qn;
  surface.push(new THREE.Vector3(Math.fround(recipe.x_rows[i]),Math.fround(3.4+(recipe.floor-1)*3.3-parameters.drop_m*q+.025*(1-t*t)*Math.sin(q*Math.PI)),-Math.fround(sign*(recipe.depth/2+.48+(parameters.projection_m-.48-.12*t*t)*q))));
  normals.push(new THREE.Vector3());
 }
 for(let i=0;i<rows-1;i++)for(let j=0;j<qn;j++){
  const start=i*(qn+1)+j,indices=recipe.quad_order.map(n=>start+n),points=indices.map(n=>surface[n]),normal=new THREE.Vector3();
  for(let k=0;k<4;k++)normal.add(new THREE.Vector3().crossVectors(points[k],points[(k+1)%4]));normal.normalize();
  for(let k=0;k<4;k++){const before=points[(k+3)%4].clone().sub(points[k]).normalize(),after=points[(k+1)%4].clone().sub(points[k]).normalize(),angle=Math.acos(THREE.MathUtils.clamp(before.dot(after),-1,1));normals[indices[k]].addScaledVector(normal,angle);}
 }
 return surface.concat(surface.map((p,i)=>p.clone().addScaledVector(normals[i].normalize(),-recipe.thickness)));
}
export function prepareEave(mesh,recipe,basis){
 const matrix=mesh.matrixWorld.clone(),inverse=matrix.clone().invert(),positions=mesh.geometry.attributes.position.array.slice(),samples=eaveVertices(recipe,basis),mapping=new Uint16Array(positions.length/3),residuals=new Float64Array(positions.length),v=new THREE.Vector3();let mappingError=0;
 for(let i=0;i<mapping.length;i++){v.fromArray(positions,i*3).applyMatrix4(matrix);let nearest=Infinity,index=0;for(let j=0;j<samples.length;j++){const distance=v.distanceToSquared(samples[j]);if(distance<nearest){nearest=distance;index=j;}}mapping[i]=index;mappingError=Math.max(mappingError,Math.sqrt(nearest));v.sub(samples[index]).toArray(residuals,i*3);}
 if(mappingError>.001)throw Error('차양 편집 기준 메쉬 불일치 · 모델 재생성 필요');
 return{mesh,recipe,matrix,inverse,positions,mapping,residuals,mappingError};
}
export function applyEave(item,parameters){
 const samples=eaveVertices(item.recipe,parameters),attr=item.mesh.geometry.attributes.position,v=new THREE.Vector3(),offset=new THREE.Vector3();
 for(let i=0;i<attr.count;i++){v.copy(samples[item.mapping[i]]).add(offset.fromArray(item.residuals,i*3)).applyMatrix4(item.inverse);attr.setXYZ(i,v.x,v.y,v.z);}
 attr.needsUpdate=true;item.mesh.geometry.computeVertexNormals();item.mesh.geometry.computeBoundingSphere();item.mesh.geometry.computeBoundingBox();
}
