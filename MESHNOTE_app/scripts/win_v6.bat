@echo off
rem MESHNOTE v6: tests, build dist_v6, full EXE end-to-end checks, output checks, 600px review sheets.
chcp 65001 >nul
cd /d %~dp0..
if not exist verify_logs mkdir verify_logs
set VLOG=%cd%\verify_logs\v6_verify.txt
echo ==== start %date% %time% > "%VLOG%"
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests >> "%VLOG%" 2>&1
echo ==== pytest exit %errorlevel% >> "%VLOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1 -SkipTests -DistPath dist_v6 > verify_logs\v6_build.txt 2>&1
echo ==== build exit %errorlevel% >> "%VLOG%"
set TAG=v6
call "%~dp0win_e2e.bat" "E:\MESHNOTE\Mamehinata1.60"
.venv\Scripts\python.exe scripts\check_outputs.py verify_logs\v6_work --report verify_logs\v6_check.json > verify_logs\v6_check.txt 2>&1
.venv\Scripts\python.exe scripts\review_600.py verify_logs\v6_work verify_logs\v6_review >> "%VLOG%" 2>&1
echo DONE %date% %time% >> "%VLOG%"
