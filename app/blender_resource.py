"""One headless Blender at a time in an explicitly constrained deployment."""
import contextlib,os,time
from blender.job_security import exclusive_lock


def low_memory_enabled():
    return os.getenv('MODULAR_LOW_MEMORY','').strip()=='1'


def process_flags():
    return ['--threads','2'] if low_memory_enabled() else []


@contextlib.contextmanager
def blender_slot(root,cancel=None,timeout=900):
    if not low_memory_enabled():
        yield;return
    deadline=time.monotonic()+timeout
    while True:
        if cancel is not None and cancel.is_set():raise InterruptedError('Blender wait cancelled')
        lock=exclusive_lock(root/'data/bridge/.blender-resource.lock')
        try:lock.__enter__();break
        except TimeoutError:
            if time.monotonic()>=deadline:raise TimeoutError('Blender resource wait timeout')
            time.sleep(.1)
    try:
        if cancel is not None and cancel.is_set():raise InterruptedError('Blender wait cancelled')
        yield
    finally:lock.__exit__(None,None,None)
