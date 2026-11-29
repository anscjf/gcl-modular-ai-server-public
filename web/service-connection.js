/** Persistent offline feedback; never retries a paid call or model submission. */
export function mountServiceConnection({onReconnect=()=>{},request=fetch}={}){
 const banner=document.createElement('aside');banner.className='service-connection';banner.hidden=true;banner.setAttribute('aria-label','서비스 연결');
 banner.innerHTML='<div><strong>서버 연결 끊김</strong><p id="connection-description">프로젝트의 run.cmd 실행 후 다시 연결. 현재 입력 유지.</p></div><button id="connection-retry" type="button">다시 연결</button><span id="connection-status" role="status"></span>';
 if(document.documentElement?.dataset.apiDeployment==='remote')banner.querySelector('#connection-description').textContent='서비스 서버 응답 대기. 잠시 후 다시 연결하거나 운영자에게 문의. 현재 입력 유지.';
 document.querySelector('main').before(banner);
 let pending=false,offline=false,timer=null,stopped=false;
 const button=banner.querySelector('#connection-retry'),status=banner.querySelector('#connection-status');
 async function check(){
  if(pending||stopped)return;pending=true;button.disabled=true;
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),5000);
  try{
   const r=await request('/health',{cache:'no-store',signal:controller.signal});if(!r.ok)throw Error('unavailable');
   const data=await r.json();if(data.status!=='ok'||typeof data.engine_version!=='string')throw Error('invalid health');
   const restored=offline;offline=false;banner.hidden=true;status.textContent='';
   // A protected API can return 401 after recovery. Authentication feedback
   // belongs to its caller and does not mean the server is offline.
   if(restored)Promise.resolve().then(onReconnect).catch(()=>{});
  }catch{
   offline=true;banner.hidden=false;status.textContent='연결 확인 필요';
  }finally{clearTimeout(timeout);pending=false;button.disabled=false;}
 }
 async function tick(){await check();if(!stopped)timer=setTimeout(tick,15000);}
 button.addEventListener('click',check);
 const stop=()=>{stopped=true;clearTimeout(timer);};window.addEventListener('pagehide',stop);
 tick();return{check,stop};
}
