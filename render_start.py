"""Fail-closed Render startup. No account operations or environment-file reads."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
from urllib.request import urlopen

FIREBASE_ORIGINS = (
    'https://modular-ai-gyeop.web.app',
    'https://modular-ai-gyeop.firebaseapp.com',
)
RESERVED_PORTS = {18012, 18013, 19099}


def port_number(environ):
    raw = environ.get('PORT', '10000')
    if not re.fullmatch(r'[0-9]{1,5}', raw):
        raise RuntimeError('PORT must be an integer TCP port')
    port = int(raw)
    if not 1024 <= port <= 65535 or port in RESERVED_PORTS:
        raise RuntimeError('PORT is outside the permitted Render web-service range')
    return port


def configure_environment(root: Path, environ=None):
    env = os.environ if environ is None else environ
    host = env.get('RENDER_EXTERNAL_HOSTNAME', '').strip().lower()
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com', host):
        raise RuntimeError('A valid RENDER_EXTERNAL_HOSTNAME is required')
    url = env.get('RENDER_EXTERNAL_URL', 'https://' + host)
    if url != 'https://' + host:
        raise RuntimeError('RENDER_EXTERNAL_URL must match the assigned HTTPS hostname')
    token = env.get('API_TOKEN', '')
    # Render generateValue uses base64-encoded random 256-bit values. Accept the
    # full standard alphabet without exposing the supplied value in errors/logs.
    if not re.fullmatch(r'[A-Za-z0-9_+/=-]{32,256}', token) or len(set(token)) < 12:
        raise RuntimeError('Configure a random API_TOKEN of at least 32 characters')
    port = port_number(env)
    root = root.resolve()
    for forbidden in (root / '.env', root / 'resources/blender/runtime.json'):
        if forbidden.exists():
            raise RuntimeError('Local environment/runtime files are prohibited in the deployment bundle')
    for directory in (root / 'data', root / 'logs'):
        if directory.is_symlink() or getattr(directory, 'is_junction', lambda: False)():
            raise RuntimeError('Render Free requires local ephemeral data directories')
        directory.mkdir(parents=True, exist_ok=True)
    env.update({
        'DATA_DIR': str(root / 'data'),
        'DATABASE_URL': 'sqlite:///' + (root / 'data/campus.db').as_posix(),
        'TIMESERIES_URL': '', 'ENABLE_POSTGIS': '0', 'ENABLE_TIMESCALE': '0',
        'ARTIFACT_BACKEND': 'local', 'QUEUE_MODE': 'local',
        'MODULAR_SEED_PUBLIC_MODELS': '1',
        'MODULAR_LOW_MEMORY': '1',
        'MODULAR_PUBLIC_DEMO': '1',
        'MODULAR_ALLOWED_HOSTS': f'{host},127.0.0.1,localhost',
        'MODULAR_ALLOWED_ORIGINS': ','.join((*FIREBASE_ORIGINS, 'https://' + host)),
        'BLENDER_EXECUTABLE': '/opt/blender/blender',
        'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1',
        'NUMEXPR_NUM_THREADS': '1', 'WEB_CONCURRENCY': '1', 'MALLOC_ARENA_MAX': '2',
        'PYTHONUNBUFFERED': '1', 'PYTHONDONTWRITEBYTECODE': '1',
    })
    return {'host': host, 'port': port, 'storage': 'ephemeral', 'blender_runtime_verified': False}


def command(port):
    return [sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '0.0.0.0',
            '--port', str(port), '--workers', '1', '--no-proxy-headers',
            '--timeout-keep-alive', '5']


def main():
    if sys.argv[1:] == ['--healthcheck']:
        with urlopen(f'http://127.0.0.1:{port_number(os.environ)}/health', timeout=4) as response:
            if response.status != 200:
                raise RuntimeError('Health check failed')
        return
    if len(sys.argv) != 1:
        raise RuntimeError('Unexpected startup argument')
    configuration = configure_environment(Path(__file__).resolve().parent)
    # Exec replaces the launcher so Render SIGTERM reaches Uvicorn directly.
    args = command(configuration['port'])
    os.execv(sys.executable, args)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
