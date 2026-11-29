import {apiOrigin} from './api-transport.js';

const STORAGE_KEY='gyeop-api-key';
let activeController=null;

/** A read-only check outside the intercepted transport avoids recursive prompts. */
export function accessKeyValidator(nativeFetch,{pageOrigin,backendOrigin=''}){
 const target=(apiOrigin(backendOrigin)||pageOrigin)+'/api/studio/status';
 return async (key,{signal}={})=>{
  let response;
  try{response=await nativeFetch(target,{method:'GET',headers:{'X-API-Key':key,'X-Gyeop-Mode':'demo'},cache:'no-store',credentials:'omit',signal});}
  catch(error){if(signal?.aborted)throw error;throw Error('서버 연결 확인 필요');}
  if(response.status===401||response.status===403)throw Error('접근 키 확인 필요');
  if(!response.ok)throw Error('서버 연결 확인 필요');
 };
}

export function connectAccessKey(value){
 if(!activeController)throw Error('접근 키 연결 화면 준비 중');
 return activeController.connect(value);
}

export function mountAccessKeyDialog({validate,storage=globalThis.sessionStorage,document=globalThis.document}={}){
 const element=(tag,text,attrs={})=>{
  const node=document.createElement(tag);if(text)node.textContent=text;
  for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
  return node;
 };
 const dialog=element('dialog',null,{id:'access-key-dialog','aria-labelledby':'access-key-heading'});
 const form=element('form',null,{class:'access-key-form'});
 const heading=element('h2','서비스 연결',{id:'access-key-heading'});
 const label=element('label','접근 키',{for:'dialog-access-key'});
 const input=element('input',null,{id:'dialog-access-key',name:'access-key',type:'password',autocomplete:'off',autofocus:'',required:'','aria-describedby':'access-key-feedback'});
 const feedback=element('p',null,{id:'access-key-feedback',role:'status','aria-live':'polite'});feedback.hidden=true;
 const actions=element('div',null,{class:'access-key-actions'});
 const close=element('button','닫기',{type:'button',class:'secondary'});
 const submit=element('button','연결',{type:'submit',class:'primary'});
 actions.append(close,submit);form.append(heading,label,input,feedback,actions);dialog.append(form);document.body.append(dialog);
 let pending=null,dismissed=false,returnFocus=null,attempt=null,generation=0;
 const getKey=()=>{try{return storage.getItem(STORAGE_KEY)||'';}catch{return '';}};
 const busy=value=>{submit.disabled=value;input.disabled=value;submit.textContent=value?'연결 중':'연결';form.setAttribute('aria-busy',String(value));};
 function finish(key){
  generation++;attempt?.abort();attempt=null;
  const resolve=pending?.resolve;pending=null;
  input.value='';busy(false);feedback.textContent='';feedback.hidden=true;input.setAttribute('aria-invalid','false');
  if(dialog.open)dialog.close();
  if(returnFocus?.isConnected!==false)returnFocus?.focus?.({preventScroll:true});returnFocus=null;
  resolve?.(key);
 }
 function cancel(){dismissed=true;finish(null);}
 async function verify(value,signal){
  const key=String(value??'').trim();if(!key)throw Error('접근 키 입력 필요');
  await validate(key,{signal});if(signal?.aborted)throw new DOMException('Aborted','AbortError');
  try{storage.setItem(STORAGE_KEY,key);}catch{throw Error('이 탭에 접근 키 저장 불가');}
  return key;
 }
 function requestAccess({requestKey='',signal}={}){
  if(signal?.aborted)return Promise.resolve(null);
  const current=getKey();if(current&&current!==requestKey)return Promise.resolve(current);
  if(pending)return pending.promise;
  if(dismissed)return Promise.resolve(null);
  let resolve;const promise=new Promise(done=>{resolve=done;});pending={promise,resolve};
  returnFocus=document.activeElement;feedback.hidden=true;input.value='';dialog.showModal();input.focus();
  return promise;
 }
 async function connect(value){
  const key=await verify(value);dismissed=false;if(pending)finish(key);return key;
 }
 form.addEventListener('submit',async event=>{
  event.preventDefault();if(attempt)return;
  attempt=new AbortController();const controller=attempt,version=++generation;
  busy(true);feedback.hidden=true;input.setAttribute('aria-invalid','false');
  try{const key=await verify(input.value,controller.signal);if(version===generation){dismissed=false;finish(key);}}
  catch(error){if(version!==generation)return;feedback.textContent=error.message;feedback.hidden=false;input.setAttribute('aria-invalid','true');}
  finally{if(version===generation){attempt=null;busy(false);input.focus();}}
 });
 close.addEventListener('click',cancel);
 dialog.addEventListener('cancel',event=>{event.preventDefault();cancel();});
 dialog.addEventListener('close',()=>{if(pending)cancel();});
 const controller={requestAccess,connect,getKey,dialog,dispose(){cancel();dialog.remove();if(activeController===controller)activeController=null;}};
 activeController=controller;return controller;
}
