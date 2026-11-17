@echo off
rem MESHNOTE v6.1: build dist_v61 (frame artwork default), then Windows tests and one EXE run on Mamehinata.
chcp 65001 >nul
cd /d %~dp0
if not exist verify_logs mkdir verify_logs
set VLOG=%cd%\verify_logs\v61_verify.txt
if exist verify_logs\v61_done.txt del verify_logs\v61_done.txt
echo ==== start %date% %time% > "%VLOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File build.ps1 -SkipTests -DistPath dist_v61 > verify_logs\v61_build.txt 2>&1
echo ==== build exit %errorlevel% >> "%VLOG%"
set MESHNOTE_EXIT_WHEN_DONE=1
start /wait "" "%cd%\dist_v61\MESHNOTE\MESHNOTE.exe" "E:\MESHNOTE\Mamehinata1.60"
echo ==== exe exit %errorlevel% >> "%VLOG%"
set MESHNOTE_EXIT_WHEN_DONE=
dir /b /od "E:\MESHNOTE\MESHNOTE_Output" >> "%VLOG%"
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests >> "%VLOG%" 2>&1
echo ==== pytest exit %errorlevel% >> "%VLOG%"
echo DONE %date% %time% >> "%VLOG%"
echo done > verify_logs\v61_done.txt
