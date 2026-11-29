"""Managed Blender worker: one process per project, bounded job time, no GUI control."""
import bpy,runpy,time,threading,os
from pathlib import Path
root=Path(__file__).resolve().parents[1]
low_memory=os.getenv('MODULAR_LOW_MEMORY','').strip()=='1'
if low_memory:bpy.ops.wm.read_factory_settings(use_empty=True)
security=runpy.run_path(str(root/'blender/job_security.py'));queue=root/'data/bridge'
try:
 with security['exclusive_lock'](queue/'.worker.lock'):
  security['recover_orphans'](queue,own_worker_lock=True)
  scope=runpy.run_path(str(root/'blender/studio_bridge.py'));tick=scope['tick'];state=scope['worker_state'];state['managed']=True
  if bpy.app.timers.is_registered(tick):bpy.app.timers.unregister(tick)
  try:timeout=max(30,min(900,int(os.getenv('BLENDER_JOB_TIMEOUT_SECONDS','300'))))
  except ValueError:timeout=300
  stop=threading.Event()
  def monitor():
   while not stop.is_set():
    try:security['watchdog_step'](queue,state,timeout)
    except Exception as exc:print('WORKER_MONITOR_ERROR',type(exc).__name__,flush=True)
    stop.wait(1)
  watcher=threading.Thread(target=monitor,name='model-job-watchdog',daemon=True);watcher.start()
  try:
   startup=time.monotonic()
   while True:
    had_request=any(queue.glob('*.request.json'))
    tick()
    # One admitted job per process. The Python launcher retains the shared
    # resource lock until Blender has exited, including its shutdown tail.
    if low_memory and (had_request or time.monotonic()-startup>20):break
    time.sleep(.2 if low_memory else 1)
  finally:stop.set();watcher.join(timeout=2)
except TimeoutError:print('MODEL_WORKER_ALREADY_RUNNING',flush=True)
