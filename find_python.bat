@echo off
rem Called by start.bat / check.bat / build_exe.bat. Sets PY to a Python that hidapi has a ready-made package for.
rem hidapi only ships prebuilt Windows packages for Python 3.8-3.14 on x64/x86. Any other Python (a newer
rem version, or Windows on ARM) makes pip compile it, which needs Microsoft C++ Build Tools and usually fails.
rem If none is found, offers to install Python 3.13 (64-bit) from python.org for this user (install_python.ps1).
set "PY="
set "CHECK=import sys,platform; sys.exit(0 if (3,8)<=sys.version_info[:2]<=(3,14) and platform.machine().lower() in ('amd64','x86') else 1)"
call :search
if defined PY exit /b 0
rem "find_python.bat search": only look, never offer to install (used by uninstall.bat).
if /i "%~1"=="search" exit /b 1

echo.
echo [!] No suitable Python found.
call :found_info
echo     This program needs 64-bit Python 3.9 - 3.14.
echo     It can download Python 3.13.17 (64-bit) from python.org and install it for this Windows user only:
echo     about 29 MB, no admin rights, does not change PATH, does not touch the Python you already have.
choice /C YN /M "    Install it now"
if errorlevel 2 goto manual
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_python.ps1"
if errorlevel 1 goto manual
call :search
if defined PY exit /b 0

:manual
echo.
echo     Install Python 3.13 "Windows installer (64-bit)" yourself from https://www.python.org/downloads/windows/
echo     Then run this file again.
exit /b 1

:search
for %%v in (3.14 3.13 3.12 3.11 3.10 3.9) do (
    if not defined PY py -%%v -c "%CHECK%" >nul 2>nul && set "PY=py -%%v"
)
if not defined PY python -c "%CHECK%" >nul 2>nul && set "PY=python"
rem Default per-user install folders (what install_python.ps1 uses); found even when PATH was not updated.
for %%v in (314 313 312 311 310) do (
    if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe" "%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe" -c "%CHECK%" >nul 2>nul && set "PY="%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe""
)
exit /b 0

:found_info
py -3 -c "import sys,platform;print('    Found Python',sys.version.split()[0],platform.machine(),'(not usable)')" 2>nul
python -c "import sys,platform;print('    Found Python',sys.version.split()[0],platform.machine(),'(not usable)')" 2>nul
exit /b 0
