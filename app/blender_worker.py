"""Fixed local worker command. Request bodies can never specify executable/code/path."""
import os,json,time,subprocess,threading
from .design_ai import ROOT
lock=threading.Lock()
process=None
launch_thread=None

def ensure_worker():
    global process,launch_thread
    with lock:
        from blender.job_security import worker_alive,launcher_alive
        if worker_alive(ROOT/'data/bridge') or launcher_alive(ROOT/'data/bridge'):return True
        if process is not None and process.poll() is None:return True
        if launch_thread is not None and launch_thread.is_alive():return True
        config=ROOT/'resources/blender/runtime.json'
        try:settings=json.loads(config.read_text(encoding='utf8'))
        except (OSError,ValueError):settings={}
        binary=os.getenv('BLENDER_EXECUTABLE',settings.get('executable',''))
        from pathlib import Path
        master=ROOT/'resources/blender/master.blend'
        if not Path(binary).is_file() or not master.is_file():return False
        from .blender_resource import low_memory_enabled
        if low_memory_enabled():
            launch_thread=threading.Thread(target=run_low_memory_worker,args=(binary,),name='blender-one-shot-launch',daemon=True)
            launch_thread.start();return True
        logs=ROOT/'logs';logs.mkdir(exist_ok=True)
        stream=open(logs/'blender-worker.log','ab')
        try:
            process=subprocess.Popen([binary,'--background','--disable-autoexec',str(master),'--python',str(ROOT/'blender/worker.py')],cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        finally:stream.close()
        threading.Thread(target=monitor_owned_process,args=(process,ROOT/'data/bridge'),name='blender-process-watchdog',daemon=True).start()
        return True


def run_low_memory_worker(binary):
    """Hold the shared resource slot until our own child has actually exited."""
    global process,launch_thread
    from .blender_resource import blender_slot
    from blender.job_security import exclusive_lock
    owned=None;failed=False
    try:
        with exclusive_lock(ROOT/'data/bridge/.launch.lock'),blender_slot(ROOT):
            logs=ROOT/'logs';logs.mkdir(exist_ok=True)
            with (logs/'blender-worker.log').open('ab') as stream:
                owned=subprocess.Popen([binary,'--background','--factory-startup','--disable-autoexec','--threads','2','--python',str(ROOT/'blender/worker.py')],cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            process=owned
            monitor_owned_process(owned,ROOT/'data/bridge')
            owned.wait()
    except Exception as exc:
        failed=True
        import logging
        logging.getLogger(__name__).error('One-shot Blender launch failed: %s',type(exc).__name__)
    finally:
        if owned is not None and owned.poll() is None:
            owned.terminate()
            try:owned.wait(timeout=5)
            except subprocess.TimeoutExpired:owned.kill();owned.wait(timeout=5)
        with lock:
            if process is owned:process=None
            launch_thread=None
            if not failed and any((ROOT/'data/bridge').glob('*.request.json')):
                launch_thread=threading.Thread(target=run_low_memory_worker,args=(binary,),name='blender-one-shot-launch',daemon=True)
                launch_thread.start()


def timeout_seconds():
    try:return max(30,min(900,int(os.getenv('BLENDER_JOB_TIMEOUT_SECONDS','300'))))
    except ValueError:return 300


def enforce_owned_timeout(owned_process,queue,limit):
    """Use only our Popen handle, never a PID from untrusted JSON or a GUI process."""
    from blender.job_security import atomic_json
    for path in queue.glob('*.request.running'):
        try:
            record=json.loads(path.read_text(encoding='utf8'))
            if record.get('_managed_worker') is not True or record.get('_worker_pid')!=owned_process.pid:continue
            import uuid
            ident=str(uuid.UUID(record['id']))
            if path.name!=ident+'.request.running' or time.time()-float(record['_started_at'])<limit:continue
            result_path=queue/(ident+'.result.json')
            if result_path.exists():continue
            owned_process.terminate()
            try:owned_process.wait(timeout=5)
            except subprocess.TimeoutExpired:owned_process.kill();owned_process.wait(timeout=5)
            if not result_path.exists():atomic_json(result_path,{'id':ident,'status':'failed','error_code':'job_timeout','error':'모델 생성 제한시간 초과. 조건 확인 후 재시도 필요.','timeout_seconds':limit})
            path.unlink(missing_ok=True)
            return True
        except (OSError,ValueError,TypeError,KeyError):continue
    return False


def monitor_owned_process(owned_process,queue):
    limit=timeout_seconds()
    while owned_process.poll() is None:
        time.sleep(1)
        try:
            if enforce_owned_timeout(owned_process,queue,limit):return
        except Exception as exc:
            import logging
            logging.getLogger(__name__).error('Blender timeout monitor error: %s',type(exc).__name__)
