@echo off
rem Build dist\BatterySenti\BatterySenti.exe (no Python needed on the target PC).
cd /d "%~dp0"
call "%~dp0find_python.bat" || (pause & exit /b 1)
%PY% --version
echo Installing build tools and packages...
%PY% -m pip install pyinstaller==6.22.3 -r requirements.txt || (echo [X] pip failed. & pause & exit /b 1)
%PY% -c "import hid; hid.device" >nul 2>nul || (%PY% -m pip uninstall -y hid & %PY% -m pip install --force-reinstall hidapi)
echo Getting the official BatteryHub (reads more devices; optional)...
%PY% tools\get_batteryhub.py
echo Building...
%PY% -m PyInstaller --noconfirm --clean BatteryTray.spec || (echo [X] Build failed. See the messages above. & pause & exit /b 1)
if exist batteryhub\BatteryHub.exe xcopy /e /i /y /q batteryhub "dist\BatterySenti\batteryhub" >nul
echo.
echo Done: dist\BatterySenti\BatterySenti.exe
echo Copy the whole dist\BatterySenti folder anywhere you like (keep _internal next to the exe).
echo Settings and logs are kept in %%LOCALAPPDATA%%\BatteryTray
explorer "dist\BatterySenti"
pause
