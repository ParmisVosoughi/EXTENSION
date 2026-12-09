@echo off
cd /d "%~dp0"
set "PY="
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY (
  echo Python 3.10+ not found. Install it from python.org ^(tick "Add python.exe to PATH"^) and run this file again.
  pause & exit /b 1
)
if not exist "%~dp0..\backend\venv\Scripts\python.exe" "%PY%" -m venv "%~dp0..\backend\venv"
set "VPY=%~dp0..\backend\venv\Scripts\python.exe"
if not exist "%VPY%" set "VPY=%PY%"
"%VPY%" -m pip install --default-timeout 60 --retries 8 -r "%~dp0..\backend\requirements.txt"
"%VPY%" "%~dp0host.py" --install
echo.
echo Done. Fully close Chrome, open it again, and load/reload the extension.
pause
