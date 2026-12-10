"""Build the credential-free Windows installer using the OS .NET compiler."""
from pathlib import Path
import json
import os
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
dest=ROOT/'connectors/windows'
messages='\n'.join(json.dumps(x) for x in [dict(jsonrpc='2.0',id=1,method='tools/list')])+'\n'
proc=subprocess.run(['node',str(ROOT/'connectors/bridge.mjs')],input=messages,capture_output=True,text=True,encoding='utf-8',check=True)
tools=json.loads(proc.stdout)['result']['tools']
with tempfile.TemporaryDirectory() as directory:
    resource=Path(directory)/'tools.json'; resource.write_text(json.dumps(tools,ensure_ascii=False),encoding='utf-8')
    compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler),'/nologo','/target:winexe','/optimize+','/utf8output',
        '/reference:System.Web.Extensions.dll','/reference:System.Web.dll','/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll','/reference:System.Security.dll','/reference:System.Management.dll',
        '/resource:'+str(resource)+',tools.json','/resource:'+str(dest/'ilbom.ico')+',ilbom.ico','/resource:'+str(dest/'bubble.png')+',bubble.png','/resource:'+str(dest/'update-key.xml')+',update-key.xml','/win32icon:'+str(dest/'ilbom.ico'),'/out:'+str(dest/'GailabSetup.exe'),str(dest/'Setup.cs'),str(dest/'Worker.cs'),str(dest/'ChatWindow.cs'),str(dest/'Bubble.cs'),str(dest/'Updater.cs')],check=True)
print('Windows installer built (no personal credentials).')
