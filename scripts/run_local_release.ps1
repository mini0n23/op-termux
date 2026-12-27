# Windows Task Scheduler wrapper for scripts/local_release.py.
# Run daily (or at logon) when this PC is on; it exits quickly when upstream and the release are current.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$logDir = Join-Path $root ".tools\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "local-release.log"
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $python) {
  "[$(Get-Date -Format o)] python not found; cannot run local release" | Out-File -FilePath $log -Append -Encoding utf8
  exit 1
}
"[$(Get-Date -Format o)] checking upstream (local release fallback)" | Out-File -FilePath $log -Append -Encoding utf8
& $python.Source (Join-Path $root "scripts\local_release.py") --update *>> $log
$code = $LASTEXITCODE
"[$(Get-Date -Format o)] finished with exit code $code" | Out-File -FilePath $log -Append -Encoding utf8
exit $code
