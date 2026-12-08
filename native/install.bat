@echo off
cd /d "%~dp0"
set "PY="
for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY (
  echo Python 3.10+ not found. Install it from python.org ^(tick "Add python.exe to PATH"^) and run this file again.
  pause & exit /b 1
)
"%PY%" -m pip install -r "%~dp0..\backend\requirements.txt"
"%PY%" "%~dp0host.py" --install
echo.
echo Done. Fully restart Chrome, then use the extension - the backend starts by itself.
pause
