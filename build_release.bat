@echo off
rem Build everything for release on this PC:
rem   dist\BatterySenti\BatterySenti.exe          the program folder
rem   dist\BatterySenti-Setup-<ver>.exe           installer (needs Inno Setup 6; skipped if not installed)
cd /d "%~dp0"
call "%~dp0find_python.bat" || (pause & exit /b 1)
echo Installing build tools and packages...
%PY% -m pip install pyinstaller==6.22.3 -r requirements.txt || (echo [X] pip failed. & pause & exit /b 1)
%PY% -c "import hid; hid.device" >nul 2>nul || (%PY% -m pip uninstall -y hid & %PY% -m pip install --force-reinstall hidapi)
echo Getting the official BatteryHub (reads more devices; optional)...
%PY% tools\get_batteryhub.py
echo Building the program...
%PY% -m PyInstaller --noconfirm --clean BatteryTray.spec || (echo [X] Build failed. See the messages above. & pause & exit /b 1)
if exist batteryhub\BatteryHub.exe xcopy /e /i /y /q batteryhub "dist\BatterySenti\batteryhub" >nul

for /f "delims=" %%v in ('%PY% tools\print_version.py') do set VER=%%v
echo Version: %VER%

set ISCC=
for %%p in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe") do if exist %%p set ISCC=%%p
if defined ISCC (
    echo Making the installer...
    %ISCC% /Q /DAppVersion=%VER% installer\BatterySenti.iss || (echo [X] Installer build failed. & pause & exit /b 1)
) else (
    echo [X] Inno Setup 6 not found, so no installer was made. Install it with:  winget install JRSoftware.InnoSetup
)
echo.
echo Done. Files are in the dist folder:
dir /b dist\BatterySenti-*
explorer dist
pause
