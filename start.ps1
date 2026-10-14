param([int]$Port = 8765, [string]$Bind = '0.0.0.0', [string]$Cert = '', [string]$Key = '')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$taskPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    Write-Host 'Preparing Python environment (first run only)...'
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12+ is required.' }
    & $taskPython -m pip install -r requirements-lock.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check internet access.' }
}
& $taskPython scripts/bootstrap.py
if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed.' }
& $taskPython scripts/package.py
if ($LASTEXITCODE -ne 0) { throw 'Connector packaging failed.' }
$taskArgs = @('-m','uvicorn','server.app:create_app','--factory','--host',$Bind,'--port',"$Port",'--ws','none')
if ($Cert -and $Key) { $taskArgs += @('--ssl-certfile',$Cert,'--ssl-keyfile',$Key) }
if ($Cert -xor $Key) { throw 'Provide both certificate and key.' }
$taskScheme = if ($Cert) { 'https' } else { 'http' }
Write-Host "Weeknote: ${taskScheme}://localhost:$Port"
& $taskPython @taskArgs
