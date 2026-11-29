"""Reassemble one explicitly permitted large model from checked Git-sized parts.

This never unpickles or executes model contents. It streams bytes during Docker
build and checks their exact digest before making the original path available.
"""
import hashlib
import json
from pathlib import Path
import re

ALLOWED_TARGETS = {'resources/ai/surrogate.joblib'}
PART_BYTES = 40_000_000


def restore(root=None):
    root = Path(root or Path(__file__).resolve().parent).resolve()
    folder = root/'payload_parts'
    if folder.is_symlink() or folder.resolve() != root/'payload_parts':
        raise RuntimeError('Payload folder must be local')
    source = folder/'manifest.json'
    if source.is_symlink() or source.stat().st_size > 100_000:
        raise RuntimeError('Invalid payload manifest')
    manifest = json.loads(source.read_text(encoding='utf8'))
    if manifest.get('version') != 1 or not isinstance(manifest.get('files'), list) or len(manifest['files']) > len(ALLOWED_TARGETS):
        raise RuntimeError('Invalid payload manifest schema')
    seen = set()
    for item in manifest['files']:
        target = item.get('target')
        if target not in ALLOWED_TARGETS or target in seen:
            raise RuntimeError('Unapproved payload target')
        seen.add(target)
        if type(item.get('bytes')) is not int or not 1 <= item['bytes'] <= 2_000_000_000:
            raise RuntimeError('Invalid payload size')
        if not re.fullmatch(r'[0-9a-f]{64}', item.get('sha256', '')):
            raise RuntimeError('Invalid payload checksum')
        parts = item.get('parts')
        if not isinstance(parts, list) or not 1 <= len(parts) <= 50:
            raise RuntimeError('Invalid payload parts')
        names = set()
        for part in parts:
            name = part.get('path', '')
            if not re.fullmatch(r'surrogate-\d{4}\.part', name) or name in names:
                raise RuntimeError('Invalid payload part path')
            names.add(name)
            if type(part.get('bytes')) is not int or not 1 <= part['bytes'] <= PART_BYTES:
                raise RuntimeError('Invalid part size')
            if not re.fullmatch(r'[0-9a-f]{64}', part.get('sha256', '')):
                raise RuntimeError('Invalid part checksum')
    for item in manifest['files']:
        target = root/item['target']
        if target.resolve() != root/item['target'] or target.exists() or target.is_symlink():
            raise RuntimeError('Payload target exists or leaves the workspace')
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix+'.assembling')
        digest = hashlib.sha256(); total = 0; created = False
        try:
            with temporary.open('xb') as output:
                created = True
                for part in item['parts']:
                    path = folder/part['path']
                    if path.is_symlink() or not path.is_file() or path.stat().st_size != part['bytes']:
                        raise RuntimeError('Payload part missing or size mismatch')
                    part_hash = hashlib.sha256()
                    with path.open('rb') as stream:
                        while chunk := stream.read(1024*1024):
                            total += len(chunk)
                            if total > item['bytes']:
                                raise RuntimeError('Payload length exceeded')
                            digest.update(chunk); part_hash.update(chunk); output.write(chunk)
                    if part_hash.hexdigest() != part['sha256']:
                        raise RuntimeError('Payload part checksum mismatch')
            if total != item['bytes'] or digest.hexdigest() != item['sha256']:
                raise RuntimeError('Reassembled payload checksum mismatch')
            temporary.replace(target)
        except Exception:
            if created:
                temporary.unlink(missing_ok=True)
            raise
    return len(manifest['files'])


if __name__ == '__main__':
    print('Reassembled checked model files:', restore())
