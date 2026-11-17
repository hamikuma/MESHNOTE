@echo off
rem MESHNOTE v3 — end-to-end checks with the built EXE (arguments = Explorer drop on the EXE).
rem Usage: scripts\win_e2e_v3.bat "<avatar folder>"     Log: verify_logs\%TAG%_e2e.txt
rem Exit codes of MESHNOTE.exe with MESHNOTE_EXIT_WHEN_DONE: 0 all saved, 1 some failed, 2 nothing saved
chcp 65001 >nul
cd /d %~dp0..
set APPDIR=%cd%
if "%TAG%"=="" set TAG=v3
set EXE=%APPDIR%\dist_%TAG%\MESHNOTE\MESHNOTE.exe
set FX=%APPDIR%\tests\fixtures\generated
set SRC=%~1
set W=%APPDIR%\verify_logs\%TAG%_work
set LOG=%APPDIR%\verify_logs\%TAG%_e2e.txt
echo ==== start %date% %time% > "%LOG%"
if exist "%W%" rmdir /s /q "%W%"
mkdir "%W%"
mkdir "%W%\zip"
set MESHNOTE_EXIT_WHEN_DONE=1

echo ==== B1 EXE + original avatar folder (all models, output next to it) >> "%LOG%"
set MESHNOTE_SCREENSHOT=%APPDIR%\verify_logs\%TAG%_B1.png
start /wait "" "%EXE%" "%SRC%"
echo exit %errorlevel% >> "%LOG%"
set MESHNOTE_SCREENSHOT=

echo ==== B2 Japanese/space/paren path >> "%LOG%"
robocopy "%SRC%" "%W%\まめ ひなた (テスト) 作品" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%EXE%" "%W%\まめ ひなた (テスト) 作品"
echo exit %errorlevel% >> "%LOG%"

echo ==== B3 same input again (_002, no overwrite) >> "%LOG%"
start /wait "" "%EXE%" "%W%\まめ ひなた (テスト) 作品"
echo exit %errorlevel% >> "%LOG%"

echo ==== B4 shortcut (.lnk) >> "%LOG%"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%W%\MESHNOTE.lnk');$s.TargetPath='%EXE%';$s.Save()"
robocopy "%FX%\f3_humanoid_rig" "%W%\shortcut test" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%W%\MESHNOTE.lnk" "%W%\shortcut test"
echo exit %errorlevel% >> "%LOG%"

echo ==== Z1 ZIP of the avatar folder >> "%LOG%"
mkdir "%W%\zip"
powershell -NoProfile -Command "Compress-Archive -Path '%W%\まめ ひなた (テスト) 作品\*' -DestinationPath '%W%\zip\アバター一式.zip' -Force" >> "%LOG%" 2>&1
set MESHNOTE_SCREENSHOT=%APPDIR%\verify_logs\%TAG%_Z1.png
start /wait "" "%EXE%" "%W%\zip\アバター一式.zip"
echo exit %errorlevel% >> "%LOG%"
set MESHNOTE_SCREENSHOT=

echo ==== Z2 ZIP with several models + broken file + .vroid (others must continue) >> "%LOG%"
mkdir "%W%\zsrc"
robocopy "%FX%\f6_multiformat" "%W%\zsrc\set\multi" /E /NFL /NDL /NJH /NJS >nul
robocopy "%FX%\f1_prop_uv_norig" "%W%\zsrc\set\lantern" /E /NFL /NDL /NJH /NJS >nul
copy "%FX%\f8_broken_files\corrupt.fbx" "%W%\zsrc\set\" >nul
copy "%FX%\f11_vroid\MyAvatar.vroid" "%W%\zsrc\set\" >nul
powershell -NoProfile -Command "Compress-Archive -Path '%W%\zsrc\set' -DestinationPath '%W%\zip\mixed.zip' -Force" >> "%LOG%" 2>&1
start /wait "" "%EXE%" "%W%\zip\mixed.zip"
echo exit %errorlevel% >> "%LOG%"

echo ==== Z3 corrupt ZIP (error, no output) >> "%LOG%"
echo PKbroken> "%W%\zip\broken.zip"
start /wait "" "%EXE%" "%W%\zip\broken.zip"
echo exit %errorlevel% >> "%LOG%"

echo ==== D VRM 1.0 + 0.x as two dropped files >> "%LOG%"
robocopy "%FX%\f10_vrm" "%W%\vrm" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%EXE%" "%W%\vrm\Doll_vrm1.vrm" "%W%\vrm\Doll_vrm0.vrm"
echo exit %errorlevel% >> "%LOG%"

echo ==== E prop without bones >> "%LOG%"
robocopy "%FX%\f1_prop_uv_norig" "%W%\lantern" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%EXE%" "%W%\lantern"
echo exit %errorlevel% >> "%LOG%"

echo ==== G two rigs in one .blend >> "%LOG%"
robocopy "%FX%\f12_two_rigs" "%W%\tworigs" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%EXE%" "%W%\tworigs\TwoAvatars.blend"
echo exit %errorlevel% >> "%LOG%"

echo ==== F1 .vroid alone (exit 2, no output) >> "%LOG%"
robocopy "%FX%\f11_vroid" "%W%\vroid" /E /NFL /NDL /NJH /NJS >nul
start /wait "" "%EXE%" "%W%\vroid\MyAvatar.vroid"
echo exit %errorlevel% >> "%LOG%"

echo ==== F2 broken model folder (exit 2) >> "%LOG%"
mkdir "%W%\broken"
copy "%FX%\f8_broken_files\corrupt.blend" "%W%\broken\" >nul
start /wait "" "%EXE%" "%W%\broken"
echo exit %errorlevel% >> "%LOG%"

echo ==== F3 parent not writable (Pictures fallback) >> "%LOG%"
mkdir "%W%\ro"
robocopy "%FX%\f1_prop_uv_norig" "%W%\ro\lantern ro" /E /NFL /NDL /NJH /NJS >nul
icacls "%W%\ro" /deny "%USERNAME%":(WD,AD) >> "%LOG%" 2>&1
start /wait "" "%EXE%" "%W%\ro\lantern ro"
echo exit %errorlevel% >> "%LOG%"
icacls "%W%\ro" /remove:d "%USERNAME%" >> "%LOG%" 2>&1

echo ==== H several inputs at once (folder + zip + vroid) >> "%LOG%"
set MESHNOTE_SCREENSHOT=%APPDIR%\verify_logs\%TAG%_H.png
start /wait "" "%EXE%" "%W%\lantern" "%W%\zip\mixed.zip" "%W%\vroid\MyAvatar.vroid"
echo exit %errorlevel% >> "%LOG%"
set MESHNOTE_SCREENSHOT=

echo ==== results >> "%LOG%"
dir /s /b "%W%\MESHNOTE_Output" "%W%\zip\MESHNOTE_Output" "%W%\vrm\MESHNOTE_Output" "%W%\tworigs\MESHNOTE_Output" >> "%LOG%" 2>&1
dir /b "%W%" "%W%\zip" "%W%\vroid" "%W%\broken" >> "%LOG%" 2>&1
dir /s /b "%USERPROFILE%\Pictures\MESHNOTE\MESHNOTE_Output\lantern ro*" >> "%LOG%" 2>&1
dir /s /b "%SRC%\..\MESHNOTE_Output" >> "%LOG%" 2>&1
echo DONE %date% %time% >> "%LOG%"
