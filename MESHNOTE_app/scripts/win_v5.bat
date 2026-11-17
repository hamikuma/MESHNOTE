@echo off
rem MESHNOTE v5: tests, build dist_v5, full EXE end-to-end checks, output checks, 600px review sheets.
chcp 65001 >nul
cd /d %~dp0..
if not exist verify_logs mkdir verify_logs
set VLOG=%cd%\verify_logs\v5_verify.txt
echo ==== start %date% %time% > "%VLOG%"
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests >> "%VLOG%" 2>&1
echo ==== pytest exit %errorlevel% >> "%VLOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1 -SkipTests -DistPath dist_v5 > verify_logs\v5_build.txt 2>&1
echo ==== build exit %errorlevel% >> "%VLOG%"
set TAG=v5
call "%~dp0win_e2e.bat" "E:\MESHNOTE\Mamehinata1.60"
.venv\Scripts\python.exe scripts\check_outputs.py verify_logs\v5_work --report verify_logs\v5_check.json > verify_logs\v5_check.txt 2>&1
.venv\Scripts\python.exe scripts\review_600.py verify_logs\v5_work verify_logs\v5_review >> "%VLOG%" 2>&1
echo DONE %date% %time% >> "%VLOG%"
