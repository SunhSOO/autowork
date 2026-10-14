from pathlib import Path
import zipfile
import json

ROOT=Path(__file__).resolve().parents[1]
def package():
    dest=ROOT/'downloads'; dest.mkdir(exist_ok=True)
    manifest=json.loads((ROOT/'connectors/manifest.json').read_text(encoding='utf-8'))
    assert manifest['server']['entry_point']=='bridge.mjs'
    with zipfile.ZipFile(dest/'weeknote-desktop.mcpb','w',zipfile.ZIP_DEFLATED) as z:
        z.write(ROOT/'connectors/manifest.json','manifest.json'); z.write(ROOT/'connectors/bridge.mjs','bridge.mjs')
    with zipfile.ZipFile(dest/'weeknote-code.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in (ROOT/'connectors/plugin').rglob('*'):
            if p.is_file(): z.write(p,'weeknote/'+p.relative_to(ROOT/'connectors/plugin').as_posix())
        z.write(ROOT/'connectors/bridge.mjs','weeknote/bridge.mjs')
    print('Claude Desktop extension and Code plugin packaged.')
if __name__=='__main__': package()
