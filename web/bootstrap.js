import {apiOrigin,createApiTransport} from './api-transport.js';
import {mountAccessKeyDialog,accessKeyValidator} from './access-key.js';
try{
 const response=await fetch('/static/runtime-config.json',{cache:'no-store'});
 if(!response.ok)throw Error('서비스 연결 설정을 불러오지 못했습니다.');
 const config=await response.json();if(typeof config.api_base_url!=='string')throw Error('서비스 API 주소 설정 필요');
 const origin=apiOrigin(config.api_base_url);
 document.documentElement.dataset.apiDeployment=origin?'remote':'same-origin';
 const nativeFetch=window.fetch.bind(window),access=mountAccessKeyDialog({validate:accessKeyValidator(nativeFetch,{pageOrigin:location.origin,backendOrigin:origin})});
 let capabilities=null;
 const applyCapabilities=value=>{capabilities=value||{public_demo:false};window.gclServiceCapabilities=capabilities;};
 window.addEventListener('service-capabilities',event=>applyCapabilities(event.detail));
 // Determine the server's access policy before any workspace startup request.
 // This probe never opens an authentication dialog or changes the user's mode.
 const probes=new Set();let closed=false,pendingKeyValidation='',keyRecoveryStarted=false;
 window.addEventListener('pagehide',()=>{closed=true;for(const probe of probes)probe.abort();});
 async function validateCachedKey(cachedKey,signal){
  pendingKeyValidation=cachedKey;
  const checked=await nativeFetch((origin||location.origin)+'/api/studio/status',{headers:{'X-Gyeop-Mode':'demo','X-API-Key':cachedKey},cache:'no-store',credentials:'omit',signal});
  // Do not clear a replacement entered while this exact key was being checked.
  if(access.getKey()!==cachedKey){pendingKeyValidation='';return;}
  if([401,403].includes(checked.status))sessionStorage.removeItem('gyeop-api-key');
  if(checked.ok||[401,403].includes(checked.status))pendingKeyValidation='';
 }
 function recoverCachedKey(){
  if(closed||keyRecoveryStarted||capabilities?.public_demo!==true||!pendingKeyValidation||access.getKey()!==pendingKeyValidation)return;
  keyRecoveryStarted=true;
  const cachedKey=pendingKeyValidation,controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),25000);probes.add(controller);
  // Independent deadline: the anonymous probe may have consumed its entire
  // budget before checking a cached credential. Never replay a user operation.
  void validateCachedKey(cachedKey,controller.signal).catch(()=>{}).finally(()=>{
   clearTimeout(timeout);probes.delete(controller);
   if(!closed&&!pendingKeyValidation)window.dispatchEvent(new CustomEvent('service-capabilities',{detail:capabilities}));
  });
 }
 async function probeCapabilities(timeoutMs){
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),timeoutMs);probes.add(controller);let confirmed=false;
  try{
   const headers={'X-Gyeop-Mode':'demo'};
   const status=await nativeFetch((origin||location.origin)+'/api/studio/status',{headers,cache:'no-store',credentials:'omit',signal:controller.signal});
   if(status.ok){
    const data=await status.json();applyCapabilities(data.capabilities);confirmed=true;
    const cachedKey=access.getKey();
    if(capabilities?.public_demo===true&&cachedKey){
     // Only a confirmed rejection clears this tab's key. Network failures and
     // a key replaced while the check was pending must preserve the session.
     await validateCachedKey(cachedKey,controller.signal);
    }
   }
   else if(status.status===401){applyCapabilities({public_demo:false});confirmed=true;}
  }catch{}finally{clearTimeout(timeout);probes.delete(controller);}
  return confirmed;
 }
 await probeCapabilities(15000);
 window.gclServiceCapabilities=capabilities;
 window.fetch=createApiTransport(nativeFetch,{pageOrigin:location.origin,backendOrigin:origin,getKey:access.getKey,onUnauthorized:challenge=>capabilities?.public_demo===false?access.requestAccess(challenge):null});
 await import('./studio.js');
 recoverCachedKey();
 if(capabilities===null&&!closed){
  // One bounded recovery request covers a sleeping free server without keeping
  // the interface blocked. Only observed status responses establish the policy.
  void probeCapabilities(75000).then(confirmed=>{
   if(confirmed&&!closed)window.dispatchEvent(new CustomEvent('service-capabilities',{detail:capabilities}));
   recoverCachedKey();
  });
 }
}catch(error){
 const message=document.createElement('p');message.setAttribute('role','alert');message.style.cssText='padding:24px;font:14px/1.7 sans-serif;color:#a54c46;background:#fff5f4';
 message.textContent='서비스 초기화 실패 · '+error.message;document.body.prepend(message);
}
