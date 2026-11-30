import datetime as dt
import html
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest
from test_app import env

SOURCE=Path(__file__).resolve().parents[1]/'automation'
sys.path.insert(0,str(SOURCE))
from gailab_automation.domain import core
from gailab_automation.domain.vault import Project
from gailab_automation.features import ai_eval
from gailab_automation.integrations import vault_sync


def test_attachment_filename_stays_inside_project(tmp_path):
    p=Project(tmp_path/'vault','P')
    core.store_file({'files_dir':str(tmp_path/'files')},p,'x/../../../../config/local_settings.yaml',b'untrusted','mail',dt.date(2026,10,23))
    files=list((tmp_path/'files').rglob('*'))
    assert len([f for f in files if f.is_file()])==1
    assert all(f.resolve().is_relative_to(tmp_path/'files'/'P') for f in files)
    assert not (tmp_path/'config/local_settings.yaml').exists()


def test_remote_vault_names_and_trash_paths_cannot_escape(tmp_path):
    class Drive:
        root='root'
        def sub_folder(self,*args): return 'vault'
        def children(self,id):
            folder='application/vnd.google-apps.folder'
            return {'vault':[{'id':'p','name':'P','mimeType':folder},{'id':'bad','name':'../Q','mimeType':folder}],
                    'p':[{'id':'tasks','name':'tasks','mimeType':folder}],
                    'tasks':[{'id':'evil','name':'../../../docs/review.md','mimeType':'text/plain'},
                             {'id':'good','name':'WBS-1.md','mimeType':'text/plain'}]}[id]
    notes,_=vault_sync.remote_notes(Drive())
    assert list(notes)==['P/tasks/WBS-1.md']
    for rel in ['P/tasks/../../../docs/review.md','../Q/tasks/a.md','P/tasks/C:a.md']:
        with pytest.raises(ValueError): vault_sync.safe_note(tmp_path,rel)
        with pytest.raises(ValueError): vault_sync.trash_path(tmp_path,'20261023',rel)


def test_shared_server_does_not_discover_ancestor_logs(tmp_path,monkeypatch):
    monkeypatch.setenv('GAILAB_SHARED_SERVER','1')
    folder=tmp_path/'P'/'models'/'nested';folder.mkdir(parents=True)
    logs=tmp_path/'logs';logs.mkdir();(logs/'private.jsonl').write_text('{"pred":1}')
    assert ai_eval.log_files(folder)==[]
    (folder/'own.jsonl').write_text('{"pred":1}')
    assert ai_eval.log_files(folder)==[folder/'own.jsonl']


def test_record_name_is_encoded_as_one_javascript_argument():
    page=(SOURCE/'gailab_automation/server/web/index.html').read_text(encoding='utf-8')
    helpers=re.search(r'const jsArg =.*?const esc =.*?\n',page,re.S).group(0)
    name="x');globalThis.injected=true;('"
    script=helpers+'\nconsole.log(jsArg('+json.dumps(name)+'));'
    encoded=subprocess.check_output(['node','-e',script],text=True).strip()
    arg=html.unescape(encoded)
    assert json.loads(arg)==name
    executed=subprocess.check_output(['node','-e','let got; function viewNote(k,n){got=n;} viewNote("sources",'+arg+'); console.log(JSON.stringify({got,injected:!!globalThis.injected}));'],text=True)
    assert json.loads(executed)=={'got':name,'injected':False}
    assert "'${esc(" not in page


def test_ai_dispatch_uses_validated_canonical_path(env,monkeypatch):
    _,_,employee,_,_,_=env
    employee.post('/automation/api/project/create',json={'name':'P'})
    from gailab_automation.server import webapp
    captured={}
    def act(path,body):
        captured.update(body)
        return {'ok':True}
    monkeypatch.setattr(webapp,'act',act)
    response=employee.post('/automation/api/ai/model-add',json={'p':'P','path':'nested/model.bin'})
    assert response.status_code==200,response.text
    assert Path(captured['path']).is_absolute()
    assert Path(captured['path']).parts[-3:]==('P','nested','model.bin')
