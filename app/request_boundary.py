"""Local-service request boundary; bounded input before JSON decoding or API work."""
import asyncio
import os
import time
from urllib.parse import urlsplit
from starlette.responses import JSONResponse


class RequestBoundary:
    def __init__(self, app, max_bytes=1_000_000, timeout_seconds=30):
        self.app=app;self.max_bytes=max_bytes;self.timeout_seconds=timeout_seconds
        self.hosts={x.strip().lower() for x in os.getenv('MODULAR_ALLOWED_HOSTS','127.0.0.1,localhost,::1,testserver').split(',') if x.strip()}
        self.origins={x.strip().rstrip('/') for x in os.getenv('MODULAR_ALLOWED_ORIGINS','').split(',') if x.strip()}

    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        original_send=send
        async def protected_send(message):
            if message['type']=='http.response.start':
                response_headers=list(message.get('headers',[]))
                content_type=next((v.lower() for k,v in response_headers if k.lower()==b'content-type'),b'')
                if content_type.startswith(b'text/html'):
                    # Same-origin report frames and blob PDF previews remain usable.
                    # frame-ancestors controls who embeds this page, not its children.
                    response_headers.append((b'content-security-policy',b"frame-ancestors 'self'"))
                    response_headers.append((b'x-frame-options',b'SAMEORIGIN'))
                path=scope.get('path','')
                if path in {'/','/classic'} or (path.startswith('/static/') and path.endswith(('.js','.mjs','.css','.html'))):
                    # Revalidate mutable application code across deployments.
                    # Catalog GLB/texture assets keep normal browser caching.
                    response_headers=[(k,v) for k,v in response_headers if k.lower()!=b'cache-control']
                    response_headers.append((b'cache-control',b'no-cache'))
                if scope.get('path','').startswith('/api/'):
                    response_headers.append((b'vary',b'Origin, Sec-Fetch-Site'))
                message={**message,'headers':response_headers}
            await original_send(message)
        send=protected_send
        headers={key.lower():value.decode('latin1') for key,value in scope.get('headers',[])}
        host=headers.get(b'host','')
        try:hostname=urlsplit('//'+host).hostname
        except ValueError:hostname=None
        async def reject(status,message):
            await JSONResponse({'detail':message},status_code=status)(scope,receive,send)
        if not hostname or hostname.lower() not in self.hosts:
            return await reject(400,'허용되지 않은 서비스 호스트')
        if not scope.get('path','').startswith('/api/'):
            return await self.app(scope,receive,send)
        origin=headers.get(b'origin')
        same_origin=scope.get('scheme','http')+'://'+host
        if origin and origin!=same_origin and origin.rstrip('/') not in self.origins:
            return await reject(403,'다른 사이트에서 시작한 API 요청은 허용되지 않습니다.')
        # Browsers may omit Origin on images/navigation/GET requests. Do not
        # execute expensive GET APIs merely because CORS prevents reading them.
        # Explicit trusted deployment origins retain their existing exemption;
        # native clients without Fetch Metadata retain the CLI contract.
        fetch_site=headers.get(b'sec-fetch-site','').strip().lower()
        trusted_origin=bool(origin and (origin==same_origin or origin.rstrip('/') in self.origins))
        if fetch_site in {'cross-site','same-site'} and not trusted_origin:
            return await reject(403,'외부 페이지에서 시작한 API 요청은 허용되지 않습니다.')
        length=headers.get(b'content-length')
        if length is not None and (not length.isdigit() or int(length)>self.max_bytes):
            return await reject(413,'요청 크기는 1 MB 이하로 제한됩니다.')
        if scope.get('method','GET') not in {'POST','PUT','PATCH','DELETE'}:
            return await self.app(scope,receive,send)
        chunks=[];total=0;deadline=time.monotonic()+self.timeout_seconds
        while True:
            try:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise asyncio.TimeoutError()
                message=await asyncio.wait_for(receive(),timeout=remaining)
            except asyncio.TimeoutError:
                return await reject(408,'요청 전송 시간 초과 · 다시 실행 필요')
            if message['type']=='http.disconnect':return
            if message['type']!='http.request':continue
            chunk=message.get('body',b'');total+=len(chunk)
            if total>self.max_bytes:return await reject(413,'요청 크기는 1 MB 이하로 제한됩니다.')
            chunks.append(chunk)
            if not message.get('more_body',False):break
        delivered=False
        async def bounded_receive():
            nonlocal delivered
            if not delivered:
                delivered=True
                return {'type':'http.request','body':b''.join(chunks),'more_body':False}
            return await receive()
        await self.app(scope,bounded_receive,send)
