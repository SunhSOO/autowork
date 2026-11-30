"""Run vendored stand-alone tests in child processes; never use the user's original vault."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import subprocess
import sys

root=Path(__file__).resolve().parents[1]
def run(path):
    env={**os.environ,'PYTHONUTF8':'1','PYTHONIOENCODING':'utf-8'}
    env.pop('GAILAB_CONFIG',None)
    try:
        p=subprocess.run([sys.executable,str(path)],cwd=root/'automation',env=env,capture_output=True,text=True,encoding='utf-8',timeout=90)
        return {'test':path.name,'ok':p.returncode==0,'detail':(p.stdout+p.stderr)[-3500:] if p.returncode else ''}
    except subprocess.TimeoutExpired: return {'test':path.name,'ok':False,'detail':'timeout'}
with ThreadPoolExecutor(max_workers=3) as pool:
    results=list(pool.map(run,sorted((root/'automation/tests').glob('test_*.py'))))
print(json.dumps(results,ensure_ascii=False,indent=2))
sys.exit(any(not r['ok'] for r in results))
