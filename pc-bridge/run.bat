@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1 && (set "PY=py -3") || (set "PY=python")
echo Installing the one Python package this bridge needs...
%PY% -m pip install -r requirements.txt
if errorlevel 1 goto fail
%PY% -m abs_bridge gui
if errorlevel 1 goto fail
exit /b 0
:fail
echo.
echo The bridge did not start.
echo Install 64-bit Python 3.10 or newer from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer.
pause
exit /b 1
