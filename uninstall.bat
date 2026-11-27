@echo off
rem Remove everything this program left on the PC: autostart, settings, logs, registry entries, shortcuts.
rem The program folder itself (where you unzipped it) is not touched; delete it yourself afterwards.
cd /d "%~dp0"
echo This removes the battery tray's settings, logs, autostart entry and shortcuts.
choice /c YN /m "Continue"
if errorlevel 2 exit /b 0
if exist "%~dp0dist\BatterySenti\BatterySenti.exe" (
    "%~dp0dist\BatterySenti\BatterySenti.exe" --uninstall
    goto done
)
call "%~dp0find_python.bat" search >nul 2>nul
if defined PY (
    %PY% "%~dp0app.py" --uninstall
    goto done
)
rem No Python: do the main parts with built-in commands.
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v BatteryTray /f >nul 2>nul
if exist "%LOCALAPPDATA%\BatteryTray" rmdir /s /q "%LOCALAPPDATA%\BatteryTray"
echo Removed autostart and %LOCALAPPDATA%\BatteryTray.
echo The BatteryHub ignore list in HKCU\Software\WirelessBattery was left as is.
:done
echo.
echo Now delete this folder yourself.
pause
