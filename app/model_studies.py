"""Sequential, server-owned model -> 8760h solar -> comparison studies.

No LLM or remote paid API. An OS lock is held for the complete study; a process
restart never replays child submission. Cancelling waits for an owned child to
finish, then stops before the next submission.
"""
import hashlib
import json
import math
import logging
from pathlib import Path
import threading
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field, model_validator

from blender.job_security import atomic_json, exclusive_lock
from .costing import UnitRates
from .design_ai import DesignInput, ROOT
from .schemas import StrictModel
from .studio_api import SavedParcel
from .climate_scenarios import ClimateConditions, conditions_for_design
from .report_pdf import ManualTelemetry
from .site_evidence import SiteEvidenceRef, checked_site_report, load_context

router = APIRouter(prefix='/api/studio/model-studies', tags=['model-based-studies'])
JOBS = ROOT / 'data/model_studies'
ACTIVE = {'queued', 'running', 'cancelling'}
POLL_SECONDS = 3.
BUSY_SECONDS = 180.
MODEL_SECONDS = 1000.
SOLAR_SECONDS = 2400.
RENDER_SECONDS = 1200.
MAX_REQUEST_BYTES = 256_000
MAX_STATE_BYTES = 4_000_000
WRITE_RETRY_SECONDS = 2.
LOGGER = logging.getLogger(__name__)
TERMINAL = {'succeeded', 'partial', 'failed', 'cancelled', 'interrupted'}


class ShapeVariant(StrictModel):
    roof_profile: Literal['stepped', 'mono', 'butterfly', 'sawtooth']
    facade_pattern: Literal['triangular', 'vertical_fins']
    azimuth_deg: float | None = Field(default=None, ge=90, le=270)
    projection_m: float | None = Field(default=None, ge=.65, le=1.4)
    drop_m: float | None = Field(default=None, ge=.05, le=.4)
    roof_slope_deg: float | None = Field(default=None, ge=6, le=16)
    porosity_pct: float | None = Field(default=None, ge=25, le=65)


class ModelStudyInput(StrictModel):
    parameters: DesignInput
    parcel_context: SavedParcel | None = None
    alternatives: list[ShapeVariant] = Field(min_length=1, max_length=3)
    goal: Literal['balanced', 'summer_shade', 'winter_sun'] = 'balanced'
    grid_n: Literal[4, 6, 12] = 6
    rates: UnitRates = Field(default_factory=UnitRates)
    render_images: bool = True
    # Retained workspace metadata, not inputs to the mesh direct-solar engine.
    environment_conditions: ClimateConditions | None = None
    telemetry: ManualTelemetry | None = None
    site_evidence: SiteEvidenceRef | None = None
    site_report_id: UUID | None = None
    site_report_sha256: str | None = Field(default=None,pattern=r'^[0-9a-f]{64}$')

    @model_validator(mode='after')
    def distinct_variants(self):
        if self.environment_conditions is not None:
            self.environment_conditions = conditions_for_design(self.parameters, self.environment_conditions)
        parameters = variant_parameters(self)
        keys = [canonical(p.model_dump(mode='json')) for p in parameters]
        if len(set(keys)) != len(keys):
            raise ValueError('기준안과 서로 다른 대안만 접수 가능 · 중복 형상 제외 필요')
        if len(json.dumps(self.model_dump(mode='json'), ensure_ascii=False, allow_nan=False).encode()) > MAX_REQUEST_BYTES:
            raise ValueError('대안 검토 입력은 256 KB 이하 필요')
        return self


def canonical(value):
    # JSON defaults may serialize 180 as int and a supplied value as 180.0.
    def normalize(v):
        if isinstance(v, dict): return {k: normalize(x) for k, x in v.items()}
        if isinstance(v, list): return [normalize(x) for x in v]
        if isinstance(v, (int, float)) and not isinstance(v, bool): return float(v)
        return v
    return json.dumps(normalize(value), sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def variant_parameters(req):
    return [req.parameters] + [DesignInput.model_validate({**req.parameters.model_dump(), **x.model_dump(exclude_none=True)}) for x in req.alternatives]


def folder_for(identity):
    folder = JOBS / str(UUID(str(identity)))
    if folder.is_symlink(): raise HTTPException(409, '잘못된 대안 검토 기록 경로')
    return folder


def read_file(path, limit=MAX_STATE_BYTES):
    if path.is_symlink() or not path.is_file(): raise HTTPException(404, '대안 검토 기록 없음')
    try:
        with path.open('rb') as stream: raw = stream.read(limit + 1)
        if len(raw) > limit: raise HTTPException(409, '대안 검토 기록 크기 한도 초과')
        value = json.loads(raw.decode('utf8'))
        if not isinstance(value, dict): raise ValueError('object required')
        return value
    except (ValueError, OSError, RecursionError) as exc: raise HTTPException(409, '대안 검토 기록 손상') from exc


def read_status(folder):
    """Validate display/apply snapshots too, not just the worker's initial request."""
    row = read_file(folder / 'status.json')
    try:
        checksum = row.get('state_sha256')
        if checksum is not None:
            actual = hashlib.sha256(canonical({k: v for k, v in row.items() if k != 'state_sha256'}).encode()).hexdigest()
            if checksum != actual: raise ValueError('state checksum')
        raw = read_file(folder / 'request.json', MAX_REQUEST_BYTES)
        if hashlib.sha256(canonical(raw).encode()).hexdigest() != row['request_fingerprint']:
            raise ValueError('request fingerprint')
        if canonical(row['request']) != canonical(raw): raise ValueError('display request')
        req = ModelStudyInput.model_validate(raw)
        expected = variant_parameters(req)
        if row['id'] != folder.name or row['status'] not in ACTIVE | TERMINAL or len(row['rows']) != len(expected):
            raise ValueError('state identity/shape')
        if row['stage'] not in {'queued', 'model', 'solar', 'render', 'compare', 'complete'}: raise ValueError('stage')
        for key in ('created_at', 'updated_at'):
            value = row[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1e12:
                raise ValueError('timestamp')
        for index, (candidate, parameters) in enumerate(zip(row['rows'], expected)):
            if candidate['index'] != index or DesignInput.model_validate(candidate['parameters']) != parameters:
                raise ValueError('candidate snapshot')
            if candidate['status'] not in {'queued', 'model_running', 'model_completed', 'solar_running', 'succeeded', 'failed'}:
                raise ValueError('candidate status')
            for key in ('model_job_id', 'revision_id', 'mesh_solar_result_id', 'render_job_id'):
                value = candidate.get(key)
                if value is not None and str(UUID(value)) != value: raise ValueError('child UUID')
            if candidate.get('image_url') is not None and candidate['image_url'] != f"/api/render/jobs/{candidate.get('render_job_id')}/image.png":
                raise ValueError('image path')
        expected_counts = {'total': len(row['rows']),
                           'models_completed': sum(bool(x.get('revision_id')) for x in row['rows']),
                           'solar_completed': sum(x['status'] == 'succeeded' for x in row['rows']),
                           'renders_completed': sum(x.get('render_status') == 'succeeded' for x in row['rows']),
                           'failed': sum(x['status'] == 'failed' for x in row['rows'])}
        if row.get('counts') != expected_counts: raise ValueError('counts')
        return row
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise HTTPException(409, '대안 검토 입력·후보·상태 기록 불일치 · 새 검토 필요') from exc


def status_paths():
    """Ignore non-record folders and links; retain corrupt UUID records for reporting."""
    records = []
    for path in JOBS.glob('*/status.json'):
        try:
            if path.parent.is_symlink() or str(UUID(path.parent.name)) != path.parent.name: continue
            records.append((path.stat().st_mtime, path))
        except (ValueError, OSError): continue
    return [path for _, path in sorted(records, key=lambda x: x[0], reverse=True)]


def cancelled(folder): return (folder / 'cancel.json').is_file()


def log_failure(identity, stage, operation, exc):
    # Deliberately omit exception messages, request data and tracebacks.
    LOGGER.error('model_study_error id=%s stage=%s operation=%s exception_type=%s',
                 identity, stage, operation, type(exc).__name__)


def write_record(path, data):
    """Windows readers can briefly deny os.replace; retry only access conflicts.

    Every attempt remains an fsync + atomic replacement. Never truncate the live
    state file, and never retry submission of a child to handle a write failure.
    """
    deadline = time.monotonic() + WRITE_RETRY_SECONDS
    attempts = 0
    while True:
        try:
            atomic_json(path, data)
            return
        except PermissionError as exc:
            attempts += 1
            if time.monotonic() >= deadline:
                log_failure(path.parent.name, data.get('stage', 'record'), 'atomic_write', exc)
                raise
            time.sleep(min(.01 * attempts, .1, max(0, deadline - time.monotonic())))


def persist(folder, row):
    row['updated_at'] = time.time()
    row['cancel_requested'] = cancelled(folder)
    row['counts'] = {'total': len(row['rows']),
                     'models_completed': sum(bool(x.get('revision_id')) for x in row['rows']),
                     'solar_completed': sum(x['status'] == 'succeeded' for x in row['rows']),
                     'renders_completed': sum(x.get('render_status') == 'succeeded' for x in row['rows']),
                     'failed': sum(x['status'] == 'failed' for x in row['rows'])}
    row.pop('state_sha256', None)
    payload = canonical(row).encode()
    row['state_sha256'] = hashlib.sha256(payload).hexdigest()
    if len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode()) > MAX_STATE_BYTES:
        raise HTTPException(409, '대안 검토 상태 크기 한도 초과')
    write_record(folder / 'status.json', row)


def persist_accepted(folder, row, child_id):
    try:
        persist(folder, row)
    except OSError as exc:
        log_failure(row['id'], row['stage'], 'accepted_child_state', exc)
        LOGGER.error('model_study_accepted_child id=%s stage=%s child_id=%s', row['id'], row['stage'], child_id)
        raise ChildUncertain('접수된 자식 작업 기록 저장 실패 · 작업 ID 확인 필요 · ' + child_id) from exc


def recover_interrupted_locked():
    """Caller owns global worker lock: no orchestrator can still be running."""
    for path in status_paths():
        try:
            row = read_status(path.parent)
            if row.get('status') in ACTIVE:
                row.update(status='interrupted', error='작업 감시 중단 · 자식 작업 상태 확인 후 새 검토 필요',
                           child_may_still_run=True, finished_at=time.time())
                persist(path.parent, row)
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            # Keep damaged evidence unchanged; one corrupt old record cannot block admission.
            continue


def recover_interrupted():
    try:
        with exclusive_lock(JOBS / '.worker.lock', timeout=0): recover_interrupted_locked()
    except TimeoutError: pass


class StopRequested(Exception): pass
class ChildUncertain(Exception): pass


def check_cancel(folder):
    if cancelled(folder): raise StopRequested()


def busy_submit(folder, operation):
    deadline = time.monotonic() + BUSY_SECONDS
    while True:
        try:
            # Serialize cancellation acknowledgement with the next child submission.
            with exclusive_lock(folder / '.submission.lock', timeout=5):
                check_cancel(folder)
                return operation()
        except HTTPException as exc:
            # Only existing queue admission responses are retryable; stale geometry is not.
            busy = exc.status_code == 409 and any(term in str(exc.detail) for term in ('진행 중', '접수 중', '검토 중'))
            if not busy or time.monotonic() >= deadline: raise
            time.sleep(POLL_SECONDS)


def wait_child(folder, identity, poll, timeout):
    deadline = time.monotonic() + timeout
    while True:
        try: result = poll(identity)
        except (HTTPException, OSError, ValueError, KeyError, TypeError) as exc:
            # Missing/invalid acknowledged child is uncertain, never replay its submission.
            log_failure(folder.name, 'child_poll', 'poll', exc)
            raise ChildUncertain('접수된 자식 작업 조회 실패 · 작업 ID로 상태 확인 필요') from exc
        if not isinstance(result, dict) or result.get('status') not in ('queued', 'running', 'cancelling', 'succeeded', 'failed', 'cancelled', 'verification_failed'):
            raise ChildUncertain('접수된 자식 작업 상태 기록 불완전 · 작업 ID로 확인 필요')
        if result.get('status') not in ('queued', 'running', 'cancelling'):
            return result
        if time.monotonic() >= deadline:
            raise ChildUncertain('자식 작업 감시 제한시간 초과 · 실행 종료 여부 확인 필요')
        # Cancellation does not terminate or abandon an already accepted child.
        time.sleep(POLL_SECONDS)


def _model_submit(parameters, context):
    from .studio_api import send_parcel_model, ParcelModelInput
    return send_parcel_model(ParcelModelInput(parameters=parameters, parcel_context=context or SavedParcel()))


def _model_poll(identity):
    from .studio_api import blender_result
    return blender_result(str(identity))


def _solar_submit(parameters, revision, grid):
    from .mesh_solar import submit, MeshSolarInput
    return submit(MeshSolarInput(parameters=parameters, revision_id=revision, grid_n=grid))


def _solar_poll(identity):
    from .mesh_solar import poll
    return poll(UUID(str(identity)))


def _cost(parameters, revision, rates):
    from .costing import CostInput, estimate
    from .studio_api import ROOT as artifact_root
    return estimate(CostInput(parameters=parameters, revision_id=revision, rates=rates), artifact_root=artifact_root)


def _quality(parameters, revision):
    from .studio_api import ROOT as artifact_root
    folder = artifact_root / 'data/revisions' / str(UUID(revision))
    if folder.is_symlink(): raise HTTPException(409, '잘못된 모델 품질 기록 경로')
    quality = read_file(folder / 'model-quality.json', limit=2_000_000)
    if DesignInput.model_validate(quality['parameters']) != parameters:
        raise HTTPException(409, '모델 품질 기록과 대안 조건 불일치')
    checks = quality.get('checks', [])
    critical = {item.get('id'): item.get('status') for item in checks}
    passed = all(critical.get(key) == 'pass' for key in ('component_identity', 'internal_skin', 'geometry')) and not any(item.get('status') == 'fail' for item in checks)
    return {'checks': checks, 'passed': passed, 'components': quality.get('components'),
            'scope': '부재 ID·외피 중심점·메시 유효성 검사. 전체 3D 충돌·접합 공차·구조 안전 보증 제외'}


def _compare(ids, req):
    from .solar_comparison import SolarComparisonInput, compare
    return compare(SolarComparisonInput(job_ids=ids, goal=req.goal, rates=req.rates,site_evidence=req.site_evidence,site_report_id=req.site_report_id,site_report_sha256=req.site_report_sha256))


def _render_submit(parameters, revision):
    from .render_jobs import submit, RenderInput
    return submit(RenderInput(parameters=parameters, revision_id=revision, camera='hero', lighting='day', skin_finish='ivory', resolution=1280))


def _render_poll(identity):
    from .render_jobs import poll
    return poll(UUID(str(identity)))


def run_study(identity, worker_lock):
    folder = None
    row = None
    try:
        folder = folder_for(identity)
        row = read_status(folder)
        raw = read_file(folder / 'request.json', MAX_REQUEST_BYTES)
        if hashlib.sha256(canonical(raw).encode()).hexdigest() != row['request_fingerprint']:
            raise ValueError('request fingerprint')
        req = ModelStudyInput.model_validate(raw)
        row.update(status='running', started_at=time.time()); persist(folder, row)
        for candidate, parameters in zip(row['rows'], variant_parameters(req)):
            check_cancel(folder)
            try:
                row['stage'] = 'model'; candidate['status'] = 'model_running'; persist(folder, row)
                accepted = busy_submit(folder, lambda: _model_submit(parameters, req.parcel_context))
                candidate['parcel_check'] = accepted.get('parcel_check')
                candidate['model_job_id'] = str(UUID(accepted['id'])); persist_accepted(folder, row, candidate['model_job_id'])
                result = wait_child(folder, candidate['model_job_id'], _model_poll, MODEL_SECONDS)
                if result.get('status') != 'succeeded':
                    raise HTTPException(409, result.get('error', '모델 생성 실패'))
                # Existing generator uses the model job ID as revision ID. Never accept another job's output.
                if str(result.get('id')) != candidate['model_job_id'] or DesignInput.model_validate(result['parameters']) != parameters:
                    raise ChildUncertain('모델 작업 ID·설계 조건 불일치')
                candidate['revision_id'] = candidate['model_job_id']
                candidate['status'] = 'model_completed'
                candidate['model_quality'] = _quality(parameters, candidate['revision_id'])
                if not candidate['model_quality']['passed']:
                    raise HTTPException(409, '모델 품질 검사 미통과 · 비교 제외')
                candidate['cost'] = _cost(parameters, candidate['revision_id'], req.rates)
                persist(folder, row); check_cancel(folder)
                row['stage'] = 'solar'; candidate['status'] = 'solar_running'; persist(folder, row)
                accepted = busy_submit(folder, lambda: _solar_submit(parameters, candidate['revision_id'], req.grid_n))
                candidate['mesh_solar_result_id'] = str(UUID(accepted['id'])); persist_accepted(folder, row, candidate['mesh_solar_result_id'])
                solar = wait_child(folder, candidate['mesh_solar_result_id'], _solar_poll, SOLAR_SECONDS)
                if solar.get('status') != 'succeeded' or not solar.get('result'):
                    raise HTTPException(409, solar.get('error', '창면 일사 계산·검증 미완료'))
                result = solar['result']
                if solar.get('id') != candidate['mesh_solar_result_id'] or result.get('revision_id') != candidate['revision_id'] or DesignInput.model_validate(result['parameters']) != parameters:
                    raise ChildUncertain('일사 작업 ID·리비전·설계 조건 불일치')
                candidate['status'] = 'succeeded'; persist(folder, row)
                if req.render_images:
                    check_cancel(folder)
                    row['stage'] = 'render'; candidate['render_status'] = 'running'; persist(folder, row)
                    try:
                        accepted = busy_submit(folder, lambda: _render_submit(parameters, candidate['revision_id']))
                        candidate['render_job_id'] = str(UUID(accepted['id'])); persist_accepted(folder, row, candidate['render_job_id'])
                        rendered = wait_child(folder, candidate['render_job_id'], _render_poll, RENDER_SECONDS)
                        if rendered.get('status') != 'succeeded' or not rendered.get('result'):
                            raise HTTPException(409, rendered.get('error', '렌더 생성 미완료'))
                        result = rendered['result']
                        if result.get('id') != candidate['render_job_id'] or result.get('revision_id') != candidate['revision_id'] or DesignInput.model_validate(result['parameters']) != parameters:
                            raise ChildUncertain('렌더 작업 ID·리비전·설계 조건 불일치')
                        candidate.update(render_status='succeeded', image_url=result['image_url'])
                    except (StopRequested, ChildUncertain): raise
                    except (HTTPException, ValueError, KeyError, TypeError, OSError) as exc:
                        log_failure(identity, row['stage'], 'render_candidate', exc)
                        candidate.update(render_status='failed', render_error=str(exc.detail) if isinstance(exc, HTTPException) else '렌더 결과 확인 불가')
                    persist(folder, row)
            except (StopRequested, ChildUncertain): raise
            except (HTTPException, ValueError, KeyError, TypeError, OSError) as exc:
                log_failure(identity, row['stage'], 'candidate', exc)
                candidate.update(status='failed', error=str(exc.detail) if isinstance(exc, HTTPException) else '대안 계산 기록 확인 불가', error_stage=row['stage'])
                persist(folder, row)
        check_cancel(folder)
        successful = [x for x in row['rows'] if x['status'] == 'succeeded']
        if row['rows'][0]['status'] == 'succeeded' and len(successful) >= 2:
            row['stage'] = 'compare'; persist(folder, row)
            try:
                row['comparison'] = _compare([x['mesh_solar_result_id'] for x in successful], req)
            except HTTPException as exc:
                log_failure(identity, row['stage'], 'comparison', exc)
                row['error'] = str(exc.detail)
        else:
            row['error'] = '완료된 기준안과 대안 1개 이상 필요 · 비교 미실행'
        all_renders = not req.render_images or all(x.get('render_status') == 'succeeded' for x in successful)
        row['status'] = 'succeeded' if row['comparison'] is not None and len(successful) == len(row['rows']) and all_renders else 'partial' if successful else 'failed'
        row['stage'] = 'complete'
        check_cancel(folder)
    except StopRequested:
        if row is not None: row.update(status='cancelled', error='중단 요청 반영 · 완료 결과 보존 · 후속 작업 미접수')
    except ChildUncertain as exc:
        log_failure(identity, row.get('stage', 'initial') if row is not None else 'initial', 'child_watch', exc)
        if row is not None: row.update(status='interrupted', error=str(exc), child_may_still_run=True)
    except Exception as exc:
        log_failure(identity, row.get('stage', 'initial') if row is not None else 'initial', 'study', exc)
        if row is not None: row.update(status='failed', error='대안 검토 처리 실패 · 저장된 작업 ID 확인 필요')
    finally:
        try:
            if row is not None:
                row['finished_at'] = time.time()
                persist(folder, row)
        except Exception as exc:
            # A permanently unwritable folder cannot record a terminal state.
            # Keep the last atomic file; do not leak filesystem exception text.
            log_failure(identity, row.get('stage', 'final') if row is not None else 'final', 'final_state', exc)
        finally: worker_lock.__exit__(None, None, None)


@router.post('', status_code=202)
def submit(req: ModelStudyInput):
    if req.site_evidence:load_context(req.site_evidence,req.parameters)
    site=checked_site_report(req.site_report_id,req.parameters,expected_sha256=req.site_report_sha256)
    if site:req.site_report_sha256=site['evidence_sha256']
    JOBS.mkdir(parents=True, exist_ok=True)
    lock = exclusive_lock(JOBS / '.worker.lock', timeout=0)
    try: lock.__enter__()
    except TimeoutError: raise HTTPException(409, '모델 기반 대안 검토 진행 중 · 완료 또는 중단 후 접수 필요')
    try:
        recover_interrupted_locked()
        identity = str(uuid4()); folder = folder_for(identity); folder.mkdir()
        raw = req.model_dump(mode='json'); write_record(folder / 'request.json', raw)
        row = {'id': identity, 'status': 'queued', 'stage': 'queued', 'created_at': time.time(),
               'request': raw, 'request_fingerprint': hashlib.sha256(canonical(raw).encode()).hexdigest(),
               'rows': [{'index': i, 'label': '기준안' if i == 0 else f'대안 {i}', 'parameters': p.model_dump(mode='json'),
                         'status': 'queued', 'model_job_id': None, 'revision_id': None, 'mesh_solar_result_id': None,
                         'render_job_id': None, 'render_status': 'queued' if req.render_images else 'disabled', 'image_url': None} for i, p in enumerate(variant_parameters(req))],
               'comparison': None, 'external_api_calls': 0, 'ai_model_used': False,
               'budget_approved': False, 'global_optimum': False,
               'workspace_metadata_scope': '환경 시나리오·관측 기록 보존. 창면 직달일사 계산 입력 제외',
               'scope': 'exterior_glazing_direct_solar', 'hvac_effect_calculated': False}
        persist(folder, row)
        threading.Thread(target=run_study, args=(identity, lock), name='model-study-' + identity[:8], daemon=True).start()
        return {key: value for key, value in row.items() if key != 'state_sha256'}
    except Exception:
        lock.__exit__(None, None, None)
        raise


def load(identity):
    row = read_status(folder_for(identity))
    if row['status'] in ACTIVE and cancelled(folder_for(identity)):
        row.update(status='cancelling', cancel_requested=True)
    row.pop('state_sha256', None) # At-rest checksum, not a response signature.
    return row


@router.get('')
def listing(limit: int = Query(default=20, ge=1, le=20)):
    recover_interrupted()
    summaries = []
    for path in status_paths()[:limit]:
        try:
            row = load(UUID(path.parent.name))
            summaries.append({key: row[key] for key in ('id', 'status', 'stage', 'created_at', 'updated_at', 'counts')})
            summaries[-1]['rows'] = [{'index': x['index'], 'status': x['status']} for x in row['rows']]
            summaries[-1]['layout'] = row['request']['parameters']['layout']
            summaries[-1]['roof_profile'] = row['request']['parameters']['roof_profile']
        except (HTTPException, ValueError, KeyError, TypeError):
            summaries.append({'id': path.parent.name, 'status': 'interrupted', 'stage': 'complete',
                              'integrity_error': True, 'error': '기록 손상 · 원본 보존 · 새 검토 필요', 'rows': []})
    return summaries


@router.get('/{identity}')
def get(identity: UUID):
    recover_interrupted(); return load(identity)


@router.post('/{identity}/cancel')
def cancel(identity: UUID):
    recover_interrupted(); row = load(identity)
    if row['status'] not in ACTIVE: return row
    folder = folder_for(identity)
    try:
        with exclusive_lock(folder / '.submission.lock', timeout=5):
            write_record(folder / 'cancel.json', {'requested_at': time.time()})
    except TimeoutError: raise HTTPException(409, '자식 작업 접수 중 · 중단 요청 재시도 필요')
    return load(identity)
