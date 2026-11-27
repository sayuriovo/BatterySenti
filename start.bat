@echo off
rem Battery tray launcher: find Python, install missing packages, start without a console window.
cd /d "%~dp0"

call "%~dp0find_python.bat" || (pause & exit /b 1)
echo Using: %PY%
%PY% --version

rem Tray program needs hidapi, pystray, Pillow. pywebview is only for the settings window.
%PY% -c "import hid, pystray, PIL; hid.device" >nul 2>nul
if errorlevel 1 (
    echo Installing required packages...
    %PY% -m pip install hidapi pystray Pillow
    %PY% -c "import hid; hid.device" >nul 2>nul
    if errorlevel 1 (
        echo [X] The "hid" module is wrong or missing. Fixing: uninstall "hid", reinstall "hidapi"...
        %PY% -m pip uninstall -y hid
        %PY% -m pip install --force-reinstall hidapi
    )
)
%PY% -c "import hid, pystray, PIL; hid.device" >nul 2>nul
if errorlevel 1 (
    echo [X] Packages still missing. See the pip messages above.
    pause
    exit /b 1
)

%PY% -c "import webview" >nul 2>nul
if errorlevel 1 (
    echo Installing pywebview for the settings window ^(optional^)...
    %PY% -m pip install pywebview
    if errorlevel 1 echo [!] pywebview failed to install. Battery display still works; only the settings window will not open.
)

rem Official BatteryHub, downloaded once and checked by SHA-256. Optional: our own devices work without it.
%PY% tools\get_batteryhub.py

rem Start app.py with pythonw.exe (no console window). Done from Python so it also works when PY is a quoted path.
%PY% -c "import os,sys,subprocess;w=os.path.join(os.path.dirname(sys.executable),'pythonw.exe');subprocess.Popen([w if os.path.exists(w) else sys.executable,sys.argv[1]],creationflags=8)" "%~dp0app.py"
if errorlevel 1 (
    echo [X] Could not start the program. See the message above.
    pause
    exit /b 1
)
echo.
echo Started. The window opens in a few seconds; the battery keeps showing on the taskbar after you close it.
echo If nothing shows, open logs\crash.log.
timeout /t 5
