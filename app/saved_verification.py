"""Bind saved designs to verified, server-owned calculation and render artifacts."""
import hashlib
import json
import math
from pathlib import Path

from fastapi import HTTPException


def _read(path: Path, base: Path, limit=64_000_000):
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise HTTPException(409, '연결 산출물 누락 또는 잘못된 파일 · 다시 생성 필요')
    if not path.resolve().is_relative_to(base.resolve()) or path.stat().st_size > limit:
        raise HTTPException(409, '연결 산출물 경로·크기 검증 실패')
    return path.read_bytes()


def _cfd_integrity(result):
    from .cfd import CFDInput
    req = CFDInput.model_validate(result['input'])
    canonical = json.dumps(req.model_dump(mode='json'), sort_keys=True, separators=(',', ':'))
    if hashlib.sha256(canonical.encode()).hexdigest() != result['input_fingerprint']:
        raise ValueError('CFD input fingerprint')
    if result['status'] not in ('converged', 'iteration_limit', 'time_limit'):
        raise ValueError('CFD incomplete')
    if result['converged'] != (result['status'] == 'converged'):
        raise ValueError('CFD convergence state')
    nx, ny = result['grid']['nx'], result['grid']['ny']
    if not (isinstance(nx, int) and isinstance(ny, int) and 1 <= nx <= 1000 and 1 <= ny <= 1000):
        raise ValueError('CFD grid')
    fields = result['fields']
    for key in ('solid', 'u_ratio', 'v_ratio', 'speed_ratio', 'cp'):
        if len(fields[key]) != ny or any(len(row) != nx for row in fields[key]):
            raise ValueError('CFD field shape')
    for y in range(ny):
        for x in range(nx):
            solid = fields['solid'][y][x]
            if not isinstance(solid, bool):
                raise ValueError('CFD solid mask')
            for key in ('u_ratio', 'v_ratio', 'speed_ratio', 'cp'):
                value = fields[key][y][x]
                if solid:
                    if value is not None:
                        raise ValueError('CFD solid value')
                elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError('CFD invalid field')


def validate_links(saved, expected=None):
    """No numerical solve or network: validate links, return immutable export bytes.

    ``expected`` is exclusively server-saved metadata, never accepted by SavedDesign.
    FEM stores the exact input only; report generation performs a new solve.
    """
    from . import report_pdf
    if saved.fem_input is not None:
        fem = saved.fem_input
        if fem.parameters is None or fem.parameters != saved.parameters or fem.layout != saved.parameters.layout:
            raise HTTPException(409, '현재 설계와 구조 해석 입력 불일치 · 현재 조건의 해석 입력 필요')
    req = report_pdf.PDFInput(kind='combined', parameters=saved.parameters,
                             revision_id=saved.revision_id,
                             cfd_result_id=saved.cfd_result_id,
                             mesh_solar_result_id=saved.mesh_solar_result_id,
                             render_job_id=saved.render_job_id)
    metadata, artifacts = {}, {}
    try:
        for field, label, checker in (
            ('cfd_result_id', 'cfd', report_pdf.checked_cfd_result),
            ('mesh_solar_result_id', 'mesh-solar', report_pdf.checked_mesh_solar_result),
            ('render_job_id', 'render', report_pdf.checked_render_result),
        ):
            identity = getattr(saved, field)
            if identity is None:
                continue
            identity = str(identity)
            if label == 'cfd':
                from . import cfd
                base = cfd.RESULT_DIR
                files = {'cfd-result.json': base / (identity + '.json')}
            else:
                if label == 'mesh-solar':
                    from . import mesh_solar as module
                else:
                    from . import render_jobs as module
                base = module.JOBS
                folder = base / identity
                files = {f'{label}-result.json': folder / 'result.json',
                         f'{label}-request.json': folder / 'request.json'}
                if label == 'render':
                    files['render.png'] = folder / 'render.png'
            content = {name: _read(path, base) for name, path in files.items()}
            result = checker(req)
            if label == 'cfd':
                if result.get('id') != identity:
                    raise ValueError('CFD result identity')
                _cfd_integrity(result)
            # Verifier reads source files independently. Reject a concurrent replacement.
            if any(_read(files[name], base) != raw for name, raw in content.items()):
                raise HTTPException(409, '검증 중 산출물 변경 감지 · 다시 시도 필요')
            entry = {'id': identity, 'status': result['status'],
                     'sha256': {name: hashlib.sha256(raw).hexdigest() for name, raw in content.items()}}
            if expected is not None and expected.get(field) != entry:
                raise HTTPException(409, '저장 이후 연결 산출물 변경 감지 · 결과 재확인 후 다시 저장 필요')
            metadata[field] = entry
            # Requests contain internal worker paths and weather arrays; keep only result artifacts.
            artifacts.update({name: raw for name, raw in content.items() if not name.endswith('-request.json')})
        if expected is not None and set(expected) != set(metadata):
            raise HTTPException(409, '저장된 검증 연결 기록 불일치')
    except HTTPException:
        raise
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise HTTPException(409, '연결 결과 기록 손상 · 재계산 또는 재생성 필요') from exc
    return metadata, artifacts
