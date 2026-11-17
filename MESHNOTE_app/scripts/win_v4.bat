@echo off
rem MESHNOTE v4 — Windows: full tests, build dist_v4, EXE end-to-end checks, 600px review sheets.
chcp 65001 >nul
cd /d %~dp0..
if not exist verify_logs mkdir verify_logs
set LOG=%cd%\verify_logs\v4_verify.txt
echo ==== start %date% %time% > "%LOG%"
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements-dev.txt >> "%LOG%" 2>&1
.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider tests >> "%LOG%" 2>&1
echo ==== pytest exit %errorlevel% >> "%LOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1 -SkipTests -DistPath dist_v4 > verify_logs\v4_build.txt 2>&1
echo ==== build exit %errorlevel% >> "%LOG%"
set TAG=v4
call "%~dp0win_e2e.bat" "E:\MESHNOTE\Mamehinata1.60"
.venv\Scripts\python.exe scripts\review_600.py "E:\MESHNOTE\MESHNOTE_Output" verify_logs\v4_review >> "%LOG%" 2>&1
.venv\Scripts\python.exe scripts\review_600.py verify_logs\v4_work verify_logs\v4_review_work >> "%LOG%" 2>&1
echo DONE %date% %time% >> "%LOG%"
