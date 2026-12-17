"""Explicit schema 7 source relocation; reads only, never rewrites a save."""
from pathlib import Path
from dataclasses import replace
import hashlib,hmac,json
from .storage import _canonical,decode_project,ProjectError

def relocate_project(path, source):
    path=Path(path);source=Path(source).resolve()
    envelope=json.loads(path.read_text(encoding='utf-8-sig'))
    project=decode_project(json.dumps(relocated_envelope(envelope,source)).encode('utf-8'))
    project.reference_layers=[replace(layer,image_path=str((path.resolve().parent/layer.image_path).resolve())) for layer in project.reference_layers]
    return project


def relocated_envelope(envelope,source):
    if envelope.get('format')!='WorldForgeProject' or envelope.get('schema_version')!=7:
        raise ProjectError('仅支持显式重新定位 schema 7；不迁移旧档')
    if not hmac.compare_digest(envelope['sha256'],hashlib.sha256(_canonical(envelope['payload'])).hexdigest()):
        raise ProjectError('原存档完整性校验失败')
    # decode_project rehashes the source and checks the exact stable ID fingerprint.
    envelope=dict(envelope,payload=dict(envelope['payload'],
                  base=dict(envelope['payload']['base'],path=str(Path(source).resolve()))))
    envelope['sha256']=hashlib.sha256(_canonical(envelope['payload'])).hexdigest()
    return envelope
