"""Install the curated example models on a new server without copying user data.

The package is deliberately tied to the public geometry catalog.  Source files
are immutable; a conflicting existing revision is never repaired or replaced.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
import uuid

from blender.job_security import exclusive_lock

ROOT = Path(__file__).resolve().parents[1]
CATALOG = 'web/assets/profiles/catalog.json'
FILES = ('model.glb', 'design.blend', 'model-quality.json', 'components.csv',
         'quantities.csv', 'plan.svg', 'elevation.svg', 'plan.dxf',
         'elevation.dxf', 'result.json')  # Completion record is copied last.
PUBLIC_CONTEXT = {
    'erv_efficiency': .7, 'site_width_m': 34., 'site_depth_m': 26., 'setback_m': 3.,
    'goal': 'balanced', 'prompt': '', 'latitude': 36.4, 'longitude': 127.4,
    'occupants_per_classroom': 30, 'wall_u': .4, 'window_shgc': .45,
    'obstruction_altitude_deg': 0., 'budget_krw': None,
    'wind_speed_m_s': 3., 'wind_from_deg': 180.,
}
GEOMETRY_FIELDS = {'layout', 'azimuth_deg', 'projection_m', 'drop_m',
                   'roof_profile', 'facade_pattern', 'roof_slope_deg', 'porosity_pct'}
SECRET = re.compile(r'(?:sk-ant-api\d*-|sk-proj-)[A-Za-z0-9_-]{20,}|-----BEGIN .*PRIVATE KEY-----')
LOCAL_PATH = re.compile(r'[A-Za-z]:[\\/]|(?:/Users/|/home/)[^\s]+')


class PublicModelError(RuntimeError):
    pass


def _unlinked(path, root):
    """Reject linked ancestors as well as the leaf, including Windows junctions."""
    path=Path(path);root=Path(root)
    if not path.resolve().is_relative_to(root.resolve()):
        raise PublicModelError('Public model path leaves the package root')
    for current in (path,*path.parents):
        if current==root:break
        if current.is_symlink() or getattr(current,'is_junction',lambda:False)():
            raise PublicModelError('Linked public model path')


class PublicModelFiles:
    """Read curated artifacts directly; never consult writable data/revisions.

    Validate the entire immutable package once, then pin its catalog/manifest.
    Each selected download is checksum checked again. The API cannot mutate this
    resource tree; a deployment replaces the process and its validation cache.
    """
    def __init__(self,root=ROOT):
        self.root=Path(root).resolve();self._lock=threading.Lock();self._manifest=None
        self._source_hashes=None

    def resolve(self,identity,name):
        try:
            if str(uuid.UUID(identity))!=identity or name not in FILES:return None
        except (ValueError,TypeError,AttributeError):return None
        catalog=self.root/CATALOG;package=self.root/'resources/public-models';manifest_path=package/'manifest.json'
        for path in (catalog,package,manifest_path):_unlinked(path,self.root)
        with self._lock:
            expected=catalog_models(self.root)
            if identity not in expected:return None
            # Metadata reads are capped by _json; no arbitrary large file hashing.
            _json(manifest_path)
            source_hashes=(digest(catalog),digest(manifest_path))
            if self._manifest is None:
                for folder in package.iterdir():
                    _unlinked(folder,self.root)
                    if folder.is_dir():
                        for path in folder.iterdir():_unlinked(path,self.root)
                self._manifest=validate_package(self.root,package)
                self._source_hashes=source_hashes
            if source_hashes!=self._source_hashes:
                raise PublicModelError('Public catalog or manifest changed after validation')
            path=package/identity/name;_unlinked(path,self.root)
            path=_file(package/identity,name)
            metadata=self._manifest['revisions'][identity]['files'][name]
            if metadata!={'bytes':path.stat().st_size,'sha256':digest(path)}:
                raise PublicModelError('Public download checksum mismatch')
            return {'path':path,'bytes':metadata['bytes'],'sha256':metadata['sha256'],'name':name}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def _json(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
        raise PublicModelError('Missing or invalid public model metadata: ' + path.name)
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, UnicodeError) as exc:
        raise PublicModelError('Invalid public model JSON: ' + path.name) from exc


def _file(folder, name):
    path = folder / name
    if folder.is_symlink() or path.is_symlink() or not path.is_file() or path.resolve().parent != folder.resolve():
        raise PublicModelError('Missing or linked public model artifact: ' + name)
    if not 0 < path.stat().st_size <= 512_000_000:
        raise PublicModelError('Invalid public model artifact size: ' + name)
    return path


def catalog_models(root=ROOT):
    catalog = _json(Path(root) / CATALOG)
    models = {}
    for group in ('templates', 'presets'):
        entries = catalog.get(group)
        if not isinstance(entries, list) or not entries:
            raise PublicModelError('Public model catalog requires templates and presets')
        for row in entries:
            try:
                identity = row['revision_id']
                if str(uuid.UUID(identity)) != identity:
                    raise ValueError()
                parameters = row['parameters']
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise PublicModelError('Invalid catalog revision') from exc
            if not isinstance(parameters, dict) or set(parameters) != set(PUBLIC_CONTEXT) | GEOMETRY_FIELDS:
                raise PublicModelError('Unexpected template parameter fields')
            if any(parameters.get(k) != v for k, v in PUBLIC_CONTEXT.items()):
                raise PublicModelError('Only public default site context may be packaged')
            for key, name in [('glb_url', 'model.glb'), ('blend_url', 'design.blend')]:
                if row.get(key) != f'/api/studio/revisions/{identity}/{name}':
                    raise PublicModelError('Catalog model URL does not match its revision')
            if identity in models and models[identity] != parameters:
                raise PublicModelError('Conflicting catalog parameters for one revision')
            models[identity] = parameters
    if not 1 <= len(models) <= 64:
        raise PublicModelError('Public model count outside package limit')
    return dict(sorted(models.items()))


def _inspect_result(folder, identity, parameters):
    result = _json(folder / 'result.json')
    if result.get('id') != identity or result.get('status') != 'succeeded' or result.get('parameters') != parameters:
        raise PublicModelError('Template result and public catalog disagree: ' + identity)
    if result.get('model_quality', {}).get('parameters') != parameters:
        raise PublicModelError('Template quality metadata and parameters disagree: ' + identity)
    # These are source-built templates, never projects, uploads, evidence or jobs.
    forbidden = {'project_id', 'project_name', 'site_evidence', 'site_report_id',
                 'user_id', 'owner', 'email', 'telemetry', 'document_ids'}
    def inspect(value):
        if isinstance(value, dict):
            if forbidden.intersection(value):
                raise PublicModelError('Private context in public model metadata')
            for item in value.values(): inspect(item)
        elif isinstance(value, list):
            for item in value: inspect(item)
        elif isinstance(value, str) and (SECRET.search(value) or LOCAL_PATH.search(value)):
            raise PublicModelError('Private path or credential in public model metadata')
    inspect(result)
    return result


def validate_package(root=ROOT, package=None):
    root = Path(root).resolve()
    package = Path(package) if package is not None else root / 'resources/public-models'
    if package.is_symlink() or not package.is_dir():
        raise PublicModelError('Curated public model package missing')
    expected = catalog_models(root)
    manifest = _json(package / 'manifest.json')
    if manifest.get('schema_version') != 1 or manifest.get('catalog_sha256') != hashlib.sha256(canonical(expected)).hexdigest():
        raise PublicModelError('Public model package and current catalog disagree')
    revisions = manifest.get('revisions')
    if not isinstance(revisions, dict) or set(revisions) != set(expected):
        raise PublicModelError('Public model package must contain exactly the catalog revisions')
    if {p.name for p in package.iterdir()} != set(expected) | {'manifest.json'}:
        raise PublicModelError('Unexpected files in public model package')
    for identity, parameters in expected.items():
        folder = package / identity
        files = revisions[identity].get('files', {})
        if set(files) != set(FILES) or {p.name for p in folder.iterdir()} != set(FILES):
            raise PublicModelError('Public model artifact allowlist mismatch')
        for name in FILES:
            path = _file(folder, name)
            metadata = files[name]
            if metadata != {'bytes': path.stat().st_size, 'sha256': digest(path)}:
                raise PublicModelError('Public model checksum mismatch: ' + identity + '/' + name)
        _inspect_result(folder, identity, parameters)
    return manifest


def _cleanup_owned_stage(stage, parent, prefix):
    # Only the exact temp directory created by this call can be removed.
    if stage and stage.exists():
        if stage.is_symlink() or stage.resolve().parent != parent.resolve() or not stage.name.startswith(prefix):
            raise PublicModelError('Unsafe temporary model directory')
        shutil.rmtree(stage)


def build_public_models(root=ROOT):
    """Manual packaging; never run this against production user revisions."""
    root = Path(root).resolve()
    models = catalog_models(root)
    source = root / 'data/revisions'
    resources = root / 'resources'
    resources.mkdir(parents=True, exist_ok=True)
    package = resources / 'public-models'
    manifest = {'schema_version': 1, 'catalog_sha256': hashlib.sha256(canonical(models)).hexdigest(), 'revisions': {}}
    # Inspect every source before copying any file.
    for identity, parameters in models.items():
        folder = source / identity
        _inspect_result(folder, identity, parameters)
        manifest['revisions'][identity] = {'files': {
            name: {'bytes': _file(folder, name).stat().st_size, 'sha256': digest(_file(folder, name))}
            for name in FILES
        }}
    if package.exists():
        if validate_package(root, package) != manifest:
            raise PublicModelError('Existing public package differs; preserve it separately before repackaging')
        return manifest
    stage = Path(tempfile.mkdtemp(prefix='.public-models-build-', dir=resources))
    try:
        for identity in models:
            destination = stage / identity
            destination.mkdir()
            for name in FILES:
                shutil.copyfile(source / identity / name, destination / name)
        (stage / 'manifest.json').write_bytes(canonical(manifest) + b'\n')
        validate_package(root, stage)
        if package.exists():
            raise PublicModelError('Public model package appeared during packaging')
        stage.rename(package)
        stage = None
    finally:
        _cleanup_owned_stage(stage, resources, '.public-models-build-')
    return manifest


def seed_public_models(root=ROOT):
    """Startup hook: validate all source/existing files, then install new IDs only."""
    root = Path(root).resolve()
    package = root / 'resources/public-models'
    manifest = validate_package(root, package)
    destination = root / 'data/revisions'
    if destination.is_symlink() or (root / 'data').is_symlink():
        raise PublicModelError('Revision storage must not be a symbolic link')
    destination.mkdir(parents=True, exist_ok=True)
    installed, existing = [], []
    with exclusive_lock(destination / '.public-models.lock', timeout=30):
        # A conflict anywhere prevents all writes. User data is never repaired.
        for identity, revision in manifest['revisions'].items():
            target = destination / identity
            if target.exists() or target.is_symlink():
                for name in FILES:
                    path = _file(target, name)
                    if revision['files'][name] != {'bytes': path.stat().st_size, 'sha256': digest(path)}:
                        raise PublicModelError('Existing revision conflicts with public template: ' + identity)
                existing.append(identity)
        for identity in manifest['revisions']:
            if identity in existing: continue
            stage = Path(tempfile.mkdtemp(prefix='.public-seed-', dir=destination))
            try:
                for name in FILES:
                    shutil.copyfile(package / identity / name, stage / name)
                    if digest(stage / name) != manifest['revisions'][identity]['files'][name]['sha256']:
                        raise PublicModelError('Public model changed while being installed')
                target = destination / identity
                if target.exists() or target.is_symlink():
                    raise PublicModelError('Revision appeared during template installation')
                stage.rename(target)  # Directory commit exposes complete artifacts together.
                stage = None
                installed.append(identity)
            finally:
                _cleanup_owned_stage(stage, destination, '.public-seed-')
    return {'installed': len(installed), 'existing': len(existing), 'revisions': len(manifest['revisions'])}
