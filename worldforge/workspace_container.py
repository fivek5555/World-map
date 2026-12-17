"""Versioned multi-workspace container; each embedded project keeps its own schema."""
import json,hashlib,hmac,os
from pathlib import Path
from .storage import encode_project,decode_project,_canonical,_write_temp,ProjectError
FORMAT='WorldForgeWorkspaceContainer'

def encode(states,active):
    if active not in states or not 1<=len(states)<=64:raise ProjectError('活动工作区缺失或数量无效')
    payload={'active':active,'states':[{'key':key,'project':json.loads(encode_project(project))} for key,project in states.items()]}
    return (json.dumps({'format':FORMAT,'version':1,'payload':payload,'sha256':hashlib.sha256(_canonical(payload)).hexdigest()},ensure_ascii=False,allow_nan=False,indent=2)+'\n').encode('utf-8')

def decode(raw, *, source=None):
    try:
        if len(raw)>512*1024*1024:raise ValueError('容器超过512MiB安全上限')
        doc=json.loads(raw)
        if set(doc)!={'format','version','payload','sha256'} or doc['format']!=FORMAT or type(doc['version']) is not int or doc['version']!=1:raise ValueError('不支持的项目容器版本')
        payload=doc['payload']
        if set(payload)!={'active','states'} or not 1<=len(payload['states'])<=64:raise ValueError('工作区清单无效')
        if not hmac.compare_digest(doc['sha256'],hashlib.sha256(_canonical(payload)).hexdigest()):raise ValueError('容器完整性校验失败')
        states={}
        for item in payload['states']:
            key=item['key']
            if set(item)!={'key','project'} or not isinstance(key,str) or not key or key in states:raise ValueError('工作区ID重复或无效')
            inner=item['project']
            if not isinstance(inner,dict):raise ProjectError('容器项目格式错误')
            if source is not None and inner.get('schema_version')==7:
                from .relocation import relocated_envelope
                inner=relocated_envelope(inner,source)
            states[key]=decode_project(json.dumps(inner,allow_nan=False).encode('utf-8'))
        if payload['active'] not in states:raise ValueError('活动工作区缺失')
        return states,payload['active']
    except (ValueError,TypeError,KeyError,OSError) as exc:raise ProjectError('无法恢复项目容器：'+str(exc)) from exc

def save(path,states,active,expected_token=None):
    path=Path(path).resolve();raw=encode(states,active);temporary=None;backup_temp=None
    if path.suffix.lower()!='.json':raise ProjectError('容器必须另存为.json')
    def verify():
        if path.exists():
            old=path.read_bytes()
            if expected_token is None or hashlib.sha256(old).hexdigest()!=expected_token:raise ProjectError('目标已存在或被其他程序修改；请选择新的容器文件')
            if json.loads(old).get('format')!=FORMAT:raise ProjectError('禁止覆盖原有单项目文件')
            return old
        if expected_token is not None:raise ProjectError('原容器被移动或删除，请另存新文件')
        return None
    try:
        old=verify();temporary=_write_temp(path,raw)
        if verify()!=old:raise ProjectError('写入期间目标发生变化')
        if old is not None:
            backup=path.with_name(path.name+'.bak')
            if backup.exists() and json.loads(backup.read_bytes()).get('format')!=FORMAT:raise ProjectError('已有未知备份，拒绝覆盖')
            backup_temp=_write_temp(backup,old);os.replace(backup_temp,backup);backup_temp=None
        if verify()!=old:raise ProjectError('备份写入期间目标被外部修改，拒绝覆盖')
        os.replace(temporary,path);temporary=None
    except (OSError,ValueError,AttributeError,TypeError) as exc:raise ProjectError(str(exc)) from exc
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
        if backup_temp is not None:backup_temp.unlink(missing_ok=True)
    return hashlib.sha256(raw).hexdigest()
