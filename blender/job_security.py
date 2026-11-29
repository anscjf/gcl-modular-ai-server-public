"""Stdlib-only queue boundary and process locks, shared with Blender's Python."""
import contextlib,json,math,os,time,uuid
from pathlib import Path

RANGES={
 'azimuth_deg':(90,270),'projection_m':(.65,1.4),'drop_m':(.05,.4),
 'roof_slope_deg':(6,16),'porosity_pct':(25,65),'erv_efficiency':(.45,.85),
 'site_width_m':(8,200),'site_depth_m':(8,200),'setback_m':(0,20),
 'latitude':(33,39),'longitude':(124,132),'occupants_per_classroom':(10,60),
 'wall_u':(.15,1.2),'window_shgc':(.2,.7),'obstruction_altitude_deg':(0,45),
 'budget_krw':(0,100000000000),'wind_speed_m_s':(0,60),'wind_from_deg':(0,360),
}
FIELDS=set(RANGES)|{'layout','goal','prompt','roof_profile','facade_pattern'}


def validate_job(job):
 if not isinstance(job,dict) or set(job)-{'id','parameters','open_in_blender','at','managed_request'}:raise ValueError('Unsupported job fields')
 ident=job.get('id')
 if not isinstance(ident,str):raise ValueError('Canonical UUID required')
 canonical=str(uuid.UUID(ident))
 if canonical!=ident:raise ValueError('Canonical UUID required')
 p=job.get('parameters')
 if not isinstance(p,dict) or set(p)-FIELDS:raise ValueError('Unsupported design fields')
 if not {'layout','azimuth_deg','projection_m','drop_m'}<=set(p):raise ValueError('Missing geometry fields')
 if p.get('roof_profile','stepped') not in ('stepped','mono','butterfly','sawtooth'):raise ValueError('Unsupported roof profile')
 if p.get('facade_pattern','triangular') not in ('triangular','vertical_fins'):raise ValueError('Unsupported facade pattern')
 if p['layout'] not in ('two','eight'):raise ValueError('Unsupported layout')
 if p.get('goal','balanced') not in ('balanced','cooling','winter','material'):raise ValueError('Unsupported goal')
 if not isinstance(p.get('prompt',''),str) or len(p.get('prompt',''))>1000:raise ValueError('Invalid prompt')
 for key,(low,high) in RANGES.items():
  if key not in p:continue
  value=p[key]
  if key=='budget_krw' and value is None:continue
  if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not low<=value<=high:raise ValueError('Invalid numeric design value: '+key)
  if key=='wind_from_deg' and value==360:raise ValueError('Invalid wind direction')
  if key=='occupants_per_classroom' and int(value)!=value:raise ValueError('Integer occupant count required')
 if 'managed_request' in job and not isinstance(job['managed_request'],bool):raise ValueError('Invalid managed flag')
 if 'open_in_blender' in job and not isinstance(job['open_in_blender'],bool):raise ValueError('Invalid open flag')
 if 'at' in job and (isinstance(job['at'],bool) or not isinstance(job['at'],(int,float)) or not math.isfinite(job['at']) or job['at']<0):raise ValueError('Invalid timestamp')
 return {**job,'id':canonical,'parameters':dict(p)}


def atomic_json(path,data):
 path=Path(path);temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
 try:
  with temporary.open('x',encoding='utf8') as stream:
   json.dump(data,stream,ensure_ascii=False,allow_nan=False);stream.flush();os.fsync(stream.fileno())
  temporary.replace(path)
 finally:temporary.unlink(missing_ok=True)


@contextlib.contextmanager
def exclusive_lock(path,timeout=0):
 """Kernel-released lock: a crashed process cannot leave a stale lock file."""
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);stream=path.open('a+b')
 try:
  if stream.seek(0,2)==0:stream.write(b'0');stream.flush()
  deadline=time.monotonic()+timeout
  while True:
   try:
    stream.seek(0)
    if os.name=='nt':
     import msvcrt;msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
    else:
     import fcntl;fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    break
   except OSError:
    if time.monotonic()>=deadline:raise TimeoutError('Model queue lock busy')
    time.sleep(.025)
  try:yield
  finally:
   stream.seek(0)
   if os.name=='nt':
    import msvcrt;msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
   else:
    import fcntl;fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
 finally:stream.close()


def worker_alive(queue):
 try:
  with exclusive_lock(Path(queue)/'.worker.lock'):return False
 except TimeoutError:return True


def launcher_alive(queue):
 """A lightweight parent may be waiting for another Blender to finish."""
 try:
  with exclusive_lock(Path(queue)/'.launch.lock'):return False
 except TimeoutError:return True


def recover_orphans(queue,own_worker_lock=False):
 """Recover only jobs explicitly claimed by a managed worker; never GUI jobs."""
 queue=Path(queue);recovered=[]
 if not own_worker_lock and (worker_alive(queue) or launcher_alive(queue)):return recovered
 for path in queue.glob('*.request.running'):
  try:
   record=json.loads(path.read_text(encoding='utf8'))
   if record.get('_managed_worker') is not True:continue
   ident=str(uuid.UUID(record['id']))
   if path.name!=ident+'.request.running':continue
   result=queue/(ident+'.result.json')
   if not result.exists():atomic_json(result,{'id':ident,'status':'failed','error_code':'worker_interrupted','error':'모델 작업 중 워커 중단. 다시 생성 필요.'})
   path.unlink(missing_ok=True);(queue/(ident+'.request.json')).unlink(missing_ok=True);recovered.append(ident)
  except (OSError,ValueError,TypeError,KeyError):continue
 if not own_worker_lock:
  for path in queue.glob('*.request.json'):
   try:
    record=json.loads(path.read_text(encoding='utf8'));ident=str(uuid.UUID(record['id']))
    if record.get('managed_request') is not True or path.name!=ident+'.request.json' or time.time()-float(record['at'])<60:continue
    result=queue/(ident+'.result.json')
    if not result.exists():atomic_json(result,{'id':ident,'status':'failed','error_code':'worker_start_failed','error':'모델 워커 시작시간 초과. 서버 실행 환경 확인 필요.'})
    path.unlink(missing_ok=True);recovered.append(ident)
   except (OSError,ValueError,TypeError,KeyError):continue
 return recovered


def watchdog_step(queue,state,timeout,exit_process=os._exit):
 """No bpy calls: only the managed worker may invoke this self-termination guard."""
 if not state.get('managed'):return
 with state['lock']:
  active=state.get('active')
  if active and time.monotonic()-active['started']>=timeout:
   ident=active['id'];state['timed_out']=True
   try:
    atomic_json(Path(queue)/(ident+'.result.json'),{'id':ident,'status':'failed','error_code':'job_timeout','error':'모델 생성 제한시간 초과. 조건 확인 후 재시도 필요.','timeout_seconds':timeout})
    (Path(queue)/(ident+'.request.running')).unlink(missing_ok=True)
   finally:exit_process(124)
 atomic_json(Path(queue)/'heartbeat.json',{'at':time.time(),'pid':state['pid'],'worker_id':state['worker_id'],'managed':True,'blender':state['version']})
