"""Archive only existing records and non-secret settings; preserve source byte-for-byte."""
from pathlib import Path
import hashlib
import io
import json
import sys
import tarfile
import yaml

source=Path(sys.argv[1]).resolve()
output=Path(sys.argv[2]).resolve();output.mkdir(parents=True,exist_ok=True)
root=Path(__file__).resolve().parents[1]
cfg=yaml.safe_load((source/'config/config.yaml').read_text(encoding='utf-8'))
local=yaml.safe_load((source/'config/local_settings.yaml').read_text(encoding='utf-8')) or {}
# Only known application settings. Credentials and personal account passwords stay on the PC.
allowed=('projects','kordoc','mail','github','ai_models','ai_logs','contrib')
clean={k:v for k,v in local.items() if k in allowed}
cfg.update(vault_dir='./vault',files_dir='./files',weekly={'url':''})
cfg['llm']['provider']='none'
cfg['mail'].update(auto=True,save_dir='./mail_inbox')
cfg['drive'].update(enabled=False,vault_sync=False,credentials='credentials.json',token='token.json')
def remap(value):
    if isinstance(value,dict): return {k:remap(v) for k,v in value.items()}
    if isinstance(value,list): return [remap(v) for v in value]
    if isinstance(value,str):
        normalized=value.replace('\\','/')
        prefix=source.as_posix()+'/'
        if normalized.casefold().startswith(prefix.casefold()): return '/app/data/automation/'+normalized[len(prefix):]
    return value
clean=remap(clean)
manifest=[]
dest=output/'automation-data-2.0.0.tar.gz'
with tarfile.open(dest,'w:gz',compresslevel=1) as archive:
    for folder in ('vault','files','mail_inbox'):
        for path in sorted((source/folder).rglob('*')):
            if not path.is_file(): continue
            if path.is_symlink() or not path.resolve().is_relative_to(source): raise RuntimeError('Source link outside migration scope')
            rel=path.relative_to(source).as_posix()
            h=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
            manifest.append({'path':rel,'size':path.stat().st_size,'sha256':h})
            archive.add(path,arcname='automation/'+rel,recursive=False)
    # Mutable Kordoc company profile belongs with data, not immutable node_modules.
    for name in ('profile.json','company_form.hwpx'):
        path=source/'tools/kordoc'/name
        if path.is_file():
            rel=path.relative_to(source).as_posix()
            manifest.append({'path':rel,'size':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
            archive.add(path,arcname='automation/'+rel,recursive=False)
    for rel,data in [('config/config.yaml',yaml.safe_dump(cfg,allow_unicode=True)),('config/local_settings.yaml',yaml.safe_dump(clean,allow_unicode=True))]:
        raw=data.encode('utf-8');info=tarfile.TarInfo('automation/'+rel);info.size=len(raw);info.mode=0o600;archive.addfile(info,io.BytesIO(raw))
    raw=json.dumps(manifest,ensure_ascii=False,indent=2).encode('utf-8')
    info=tarfile.TarInfo('automation/migration-manifest.json');info.size=len(raw);archive.addfile(info,io.BytesIO(raw))
(output/'automation-migration-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'files':len(manifest),'bytes':sum(x['size'] for x in manifest),'archive_bytes':dest.stat().st_size,'archive_sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),'secrets_copied':False}))
