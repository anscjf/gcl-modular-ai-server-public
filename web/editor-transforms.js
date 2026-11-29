/** Serializable local transforms and bounded undo history, independent of WebGL. */
export const IDENTITY_TRANSFORM=Object.freeze({position:[0,0,0],rotation:[0,0,0],scale:[1,1,1]});
const clone=value=>JSON.parse(JSON.stringify(value));
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
export function normalizeTransform(value={}){
 const result={};
 for(const [key,low,high,fallback]of[['position',-100,100,[0,0,0]],['rotation',-36000,36000,[0,0,0]],['scale',.1,10,[1,1,1]]]){
  const values=value[key]??fallback;
  if(!Array.isArray(values)||values.length!==3||values.some(x=>typeof x!=='number'||!Number.isFinite(x)||x<low||x>high))throw Error('변형 수치 범위 확인 필요');
  result[key]=values.map(x=>Math.abs(x)<1e-10?0:Number(x.toFixed(9)));
 }
 return result;
}
export function isIdentity(value){const p=normalizeTransform(value);return ['position','rotation','scale'].every(k=>p[k].every((n,i)=>Math.abs(n-IDENTITY_TRANSFORM[k][i])<1e-8));}
export function editableObject(object){
 const data=object?.userData||{};
 if(data.locked===true||data.editor_locked===true)return false;
 if(data.editable===true)return true;
 if(data.studio_layer==='skin')return true;
 return data.studio_layer==='roof'&&!/support|post|column|beam|brace|frame|bracket|rail/i.test(data.source_name||object?.name||'');
}
export function objectIdentity(object){
 const data=object?.userData||{};
 return String(data.editor_id||data.source_name||data.component_id||object?.name||'');
}
export function transformModes(object){
 if(!editableObject(object))return [];
 const explicit=object.userData?.editor_modes;
 if(Array.isArray(explicit))return ['translate','rotate','scale'].filter(mode=>explicit.includes(mode));
 return object.userData?.editor_type==='module'?['translate','rotate']:['translate','rotate','scale'];
}
export function validateObjectTransform(object,value){
 const next=normalizeTransform(value),modes=transformModes(object);
 for(const [key,mode]of[['position','translate'],['rotation','rotate'],['scale','scale']])if(!modes.includes(mode)&&next[key].some((n,i)=>Math.abs(n-IDENTITY_TRANSFORM[key][i])>1e-8))throw Error('고정된 부재 치수·방향은 변경 불가');
 return next;
}

export class TransformHistory{
 constructor(limit=100){this.limit=limit;this.values=new Map();this.past=[];this.future=[];this.transaction=null;}
 get(id){return clone(this.values.get(id)||IDENTITY_TRANSFORM);}
 snapshot(){return [...this.values].sort(([a],[b])=>a.localeCompare(b)).map(([id,transform])=>({id,...clone(transform)}));}
 get canUndo(){return this.past.length>0;}
 get canRedo(){return this.future.length>0;}
 get dirty(){return this.values.size>0;}
 _put(id,value){if(typeof id!=='string'||!id||id.length>220)throw Error('부재 식별자 확인 필요');const next=normalizeTransform(value);if(isIdentity(next))this.values.delete(id);else this.values.set(id,next);}
 _record(changes){if(!changes.length)return false;this.past.push(changes);if(this.past.length>this.limit)this.past.shift();this.future=[];return true;}
 set(id,value){if(this.transaction)throw Error('현재 변형 종료 후 수정 가능');const before=this.get(id);this._put(id,value);const after=this.get(id);return this._record(equal(before,after)?[]:[{id,before,after}]);}
 begin(id){if(this.transaction)throw Error('변형 작업 진행 중');this.transaction={id,before:this.get(id)};}
 preview(value){if(!this.transaction)throw Error('변형 작업 없음');this._put(this.transaction.id,value);}
 commit(){if(!this.transaction)return false;const {id,before}=this.transaction;this.transaction=null;const after=this.get(id);return this._record(equal(before,after)?[]:[{id,before,after}]);}
 cancel(){if(!this.transaction)return false;const {id,before}=this.transaction;this.transaction=null;this._put(id,before);return true;}
 undo(){if(this.transaction)this.cancel();const changes=this.past.pop();if(!changes)return false;for(const {id,before}of changes)this._put(id,before);this.future.push(changes);return true;}
 redo(){if(this.transaction)this.cancel();const changes=this.future.pop();if(!changes)return false;for(const {id,after}of changes)this._put(id,after);this.past.push(changes);return true;}
 reset(id){return this.set(id,IDENTITY_TRANSFORM);}
 resetAll(){if(this.transaction)this.cancel();const changes=[...this.values].map(([id,before])=>({id,before:clone(before),after:clone(IDENTITY_TRANSFORM)}));this.values.clear();return this._record(changes);}
 restore(patches){
  if(!Array.isArray(patches)||patches.length>4000)throw Error('편집 기록 형식 확인 필요');
  const next=new Map();for(const item of patches){if(!item||typeof item.id!=='string'||!item.id||item.id.length>220||next.has(item.id))throw Error('편집 기록 부재 식별자 오류');next.set(item.id,normalizeTransform(item));}
  this.values=new Map([...next].filter(([,value])=>!isIdentity(value)));this.past=[];this.future=[];this.transaction=null;
 }
}
