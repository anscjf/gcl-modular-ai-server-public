// JSON components are linear sRGB values, not CSS/sRGB display hex values.
// Three Color.setRGB's default working color space is linear sRGB; explicitly
// name it here so a future application color-management change cannot reinterpret it.
const LINEAR_SRGB='srgb-linear';
let pending;
export function validateFinishContract(value){
 const unit=x=>Number.isFinite(x)&&x>=0&&x<=1;
 if(value?.version!==1||value.color_space!=='linear-srgb'||value.scope?.layer!=='skin'||!Array.isArray(value.scope.exclude_source_name_contains)||value.scope.exclude_source_name_contains.some(x=>typeof x!=='string'||!x.length))throw Error('외피 마감 기준자료 형식 확인 필요');
 for(const name of ['ivory','silver','graphite']){const f=value.finishes?.[name];if(!f||!Array.isArray(f.base_color_linear)||f.base_color_linear.length!==3||!f.base_color_linear.every(unit)||!unit(f.roughness)||!unit(f.metalness))throw Error('외피 마감 수치 확인 필요');}
 return value;
}
export function loadFinishContract(){
 if(!pending)pending=fetch('/static/assets/materials/finish-contract.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('외피 마감 기준자료 수신 실패 · 다시 불러오기 필요');return r.json();}).then(validateFinishContract).catch(error=>{pending=null;throw error;});
 return pending;
}
export function isFinishTarget(metadata,contract){return metadata?.studio_layer===contract.scope.layer&&!contract.scope.exclude_source_name_contains.some(token=>String(metadata.source_name||'').includes(token));}
export function applyFinish(parts,contract,finish='original'){
 if(!parts?.length)return 0;
 if(!contract)throw Error('외피 마감 기준자료 로딩 완료 후 변경 가능');
 const selected=contract.finishes[finish];if(finish!=='original'&&!selected)throw Error('지원하지 않는 외피 마감');let changed=0;
 for(const part of parts){if(!isFinishTarget(part.userData,contract))continue;let applied=false;
  for(const material of Array.isArray(part.material)?part.material:[part.material]){
   if(!material.isMeshStandardMaterial)continue;
   if(!material.userData.renderOriginal)material.userData.renderOriginal={color:material.color.clone(),roughness:material.roughness,metalness:material.metalness};
   if(finish==='original'){const original=material.userData.renderOriginal;material.color.copy(original.color);material.roughness=original.roughness;material.metalness=original.metalness;}
   else{material.color.setRGB(...selected.base_color_linear,LINEAR_SRGB);material.roughness=selected.roughness;material.metalness=selected.metalness;}
   applied=true;
  }if(applied)changed++;
 }return changed;
}
