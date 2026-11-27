@echo off
rem Read once and print the result in this window (shows errors instead of hiding them).
cd /d "%~dp0"
call "%~dp0find_python.bat" || (pause & exit /b 1)
%PY% battery_tray.py --once
echo.
pause
