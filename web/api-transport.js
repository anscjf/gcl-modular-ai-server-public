/** Route API calls and generated-model fetches to the configured server only. */
export function apiOrigin(value){
 if(value==='')return '';
 const url=new URL(value);
 if(url.protocol!=='https:'||url.username||url.password||url.search||url.hash||url.pathname!=='/')throw Error('API 주소는 HTTPS 서버의 기본 주소 필요');
 if(['localhost','127.0.0.1','[::1]'].includes(url.hostname))throw Error('공개 서비스에 로컬 API 주소 사용 불가');
 return url.origin;
}
function waitForAccess(promise,signal){
 return new Promise((resolve,reject)=>{
  const abort=()=>{signal.removeEventListener('abort',abort);reject(signal.reason||new DOMException('Aborted','AbortError'));};
  if(signal.aborted){abort();return;}
  signal.addEventListener('abort',abort,{once:true});
  Promise.resolve(promise).then(value=>{signal.removeEventListener('abort',abort);resolve(value);},error=>{signal.removeEventListener('abort',abort);reject(error);});
 });
}
export function createApiTransport(nativeFetch,{pageOrigin,backendOrigin='',getKey=()=>'',onUnauthorized=null}){
 const backend=apiOrigin(backendOrigin);
 return async function(input,init){
  const incoming=input instanceof Request?input.url:String(input),url=new URL(incoming,pageOrigin);
  const servicePath=url.pathname==='/health'||url.pathname.startsWith('/api/');
  if(!servicePath||![pageOrigin,backend||pageOrigin].includes(url.origin))return nativeFetch(input,init);
  const target=(backend||pageOrigin)+url.pathname+url.search;
  let request=input instanceof Request?new Request(target,new Request(input,init)):new Request(target,init);
  const headers=new Headers(request.headers),key=getKey();if(key&&!headers.has('X-API-Key'))headers.set('X-API-Key',key);
  request=new Request(request,{headers,...(backend&&backend!==pageOrigin?{mode:'cors',credentials:'omit'}:{})});
  const retry=onUnauthorized?request.clone():null;
  const response=await nativeFetch(request);
  if(response.status!==401||!onUnauthorized||request.signal.aborted)return response;
  const replacement=await waitForAccess(onUnauthorized({requestKey:headers.get('X-API-Key')||'',signal:request.signal}),request.signal);
  if(!replacement||request.signal.aborted)return response;
  const retryHeaders=new Headers(retry.headers);retryHeaders.set('X-API-Key',replacement);
  // Only an authentication rejection is retried, once; no network/server retries.
  return nativeFetch(new Request(retry,{headers:retryHeaders}));
 };
}
