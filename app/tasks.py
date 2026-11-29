import logging,os
from .store import Store
from .engine import analyze
from .reports import Artifacts,report_html
logger=logging.getLogger(__name__)

def run_analysis(job_id,store=None,artifacts=None):
    store=store or Store();artifacts=artifacts or Artifacts()
    if not store.claim(job_id):return
    try:
        job=store.get_job(job_id);project=store.get_project(job['project_id'])
        if not project:raise ValueError('사업을 찾을 수 없습니다.')
        result=analyze(project['input'],job['priority'],lambda stage,pct,msg:store.progress(job_id,stage,pct,msg))
        key=artifacts.put(job_id,report_html(result,job_id));store.finish(job_id,result,key)
    except Exception:
        logger.exception('Analysis failed: %s',job_id)
        store.fail(job_id,'분석 또는 결과 저장에 실패했습니다. 서버 로그를 확인한 뒤 다시 시도하세요.')

from celery import Celery
celery=Celery('campus',broker=os.getenv('REDIS_URL','redis://127.0.0.1:6379/0'))
celery.conf.update(task_serializer='json',accept_content=['json'],result_serializer='json',task_track_started=True,worker_prefetch_multiplier=1,broker_connection_retry_on_startup=True,task_time_limit=600,task_soft_time_limit=540)
@celery.task(name='campus.analyze')
def analyze_task(job_id):run_analysis(job_id)
