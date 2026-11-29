"""Atomic model-job admission; all callers share an OS lock, including API processes."""
import json,time,uuid
from fastapi import HTTPException
from blender.job_security import atomic_json,exclusive_lock,recover_orphans,validate_job


def submit(parameters,queue,ensure_worker):
 try:
  with exclusive_lock(queue/'.enqueue.lock',timeout=2):
   recover_orphans(queue)
   pending=list(queue.glob('*.request.json'));running=list(queue.glob('*.request.running'))
   if pending or running:
    if pending:ensure_worker()
    raise HTTPException(409,'Blender가 앞선 형상을 검토 중입니다.')
   ident=str(uuid.uuid4());job=validate_job({'id':ident,'parameters':parameters,'open_in_blender':True,'at':time.time(),'managed_request':True})
   atomic_json(queue/(ident+'.request.json'),job)
   try:ready=ensure_worker()
   except Exception:
    (queue/(ident+'.request.json')).unlink(missing_ok=True);raise
   if not ready:
    (queue/(ident+'.request.json')).unlink(missing_ok=True)
    raise HTTPException(503,'모델 생성 워커 실행 불가. 서버 실행 환경 확인 필요.')
   return {'id':ident,'status':'queued'}
 except TimeoutError:raise HTTPException(409,'모델 작업 접수 중. 잠시 후 재시도 필요.')
