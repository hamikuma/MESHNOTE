@echo off
rem MESHNOTE v7: tests, build dist_v7, EXE end-to-end checks (regression + shape keys / animations),
rem output checks, 600px review sheets.  Log: verify_logs\v7_verify.txt  (done marker: verify_logs\v7_done.txt)
chcp 65001 >nul
cd /d %~dp0..
if not exist verify_logs mkdir verify_logs
set VLOG=%cd%\verify_logs\v7_verify.txt
if exist verify_logs\v7_done.txt del verify_logs\v7_done.txt
echo ==== start %date% %time% > "%VLOG%"
.venv\Scripts\python.exe -m pip install -q -r requirements-dev.txt >> "%VLOG%" 2>&1
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests >> "%VLOG%" 2>&1
echo ==== pytest exit %errorlevel% >> "%VLOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1 -SkipTests -DistPath dist_v7 > verify_logs\v7_build.txt 2>&1
echo ==== build exit %errorlevel% >> "%VLOG%"
set TAG=v7
call "%~dp0win_e2e.bat" "E:\MESHNOTE\Mamehinata1.60"
echo ==== V7 EXE on shape key / animation fixtures (blend / fbx / glb / vrm, two rigs) >> "%VLOG%"
set MESHNOTE_EXIT_WHEN_DONE=1
robocopy "tests\fixtures\generated\f13_features" "verify_logs\v7_work\features" /E /NFL /NDL /NJH /NJS >nul
robocopy "tests\fixtures\generated\f14_two_rigs_anim" "verify_logs\v7_work\two_rigs_anim" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%cd%\dist_v7\MESHNOTE\MESHNOTE.exe" "%cd%\verify_logs\v7_work\features" "%cd%\verify_logs\v7_work\two_rigs_anim"
echo exit %errorlevel% >> "%VLOG%"
set MESHNOTE_EXIT_WHEN_DONE=
.venv\Scripts\python.exe scripts\check_outputs.py verify_logs\v7_work --report verify_logs\v7_check.json > verify_logs\v7_check.txt 2>&1
echo ==== check_outputs exit %errorlevel% >> "%VLOG%"
.venv\Scripts\python.exe scripts\review_600.py verify_logs\v7_work verify_logs\v7_review >> "%VLOG%" 2>&1
echo DONE %date% %time% >> "%VLOG%"
echo done > verify_logs\v7_done.txt
