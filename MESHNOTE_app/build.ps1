<#
  MESHNOTE — Windows build script (one-folder distribution)

  Usage (PowerShell, from the repository root):
      powershell -ExecutionPolicy Bypass -File .\build.ps1            # venv + deps + tests + build
      powershell -ExecutionPolicy Bypass -File .\build.ps1 -SkipTests

  Output: E:\MESHNOTE\release\MESHNOTE\MESHNOTE.exe  (..\release, next to MESHNOTE_app; overwritten on every
          build - including MESHNOTE_Output inside it. Zip the whole release\MESHNOTE folder to distribute)
  Requirements: Python 3.12 x64 (py launcher), internet access for pip on first run.
#>
param(
    [switch]$SkipTests,
    [string]$Python = "py -3.12",
    [string]$DistPath = "..\release"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "== Creating virtual environment (.venv)" -ForegroundColor Cyan
    Invoke-Expression "$Python -m venv .venv"
}
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $py -m pip install --upgrade pip | Out-Null
& $py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if (-not $SkipTests) {
    Write-Host "== Running tests" -ForegroundColor Cyan
    & $py -m pytest -q tests
    if ($LASTEXITCODE -ne 0) { throw "tests failed (use -SkipTests to build anyway)" }
}

Write-Host "== Building with PyInstaller" -ForegroundColor Cyan
& $py -m PyInstaller --noconfirm --clean --distpath $DistPath meshnote.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$dist = Join-Path (Join-Path $PSScriptRoot $DistPath) "MESHNOTE"
Write-Host "== Smoke test of the built app (offscreen)" -ForegroundColor Cyan
$env:QT_QPA_PLATFORM = "offscreen"
$env:MESHNOTE_SMOKE = "1"
$p = Start-Process -FilePath (Join-Path $dist "MESHNOTE.exe") -PassThru -Wait -WindowStyle Hidden
Remove-Item Env:\QT_QPA_PLATFORM; Remove-Item Env:\MESHNOTE_SMOKE
if ($p.ExitCode -ne 0) { throw "built app failed to start (exit $($p.ExitCode))" }

Write-Host ""
Write-Host "Built: $dist\MESHNOTE.exe" -ForegroundColor Green
