@echo off
setlocal
cd /d "%~dp0"
echo === B-LumaForge: building B-LumaForge.exe ===

set "PY="
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 set "PY=py -3.12"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info[:2]>=(3,12) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :nopython

if not exist .venv (
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
)
call .venv\Scripts\activate.bat
if errorlevel 1 goto :fail
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
if errorlevel 1 goto :fail
set QT_QPA_PLATFORM=offscreen
python -m pytest
if errorlevel 1 goto :fail
set QT_QPA_PLATFORM=
python -m PyInstaller packaging\windows\B-LumaForge.spec --noconfirm
if errorlevel 1 goto :fail
dist\B-LumaForge\B-LumaForge.exe --self-test "%TEMP%\blumaforge-selftest.json"
type "%TEMP%\blumaforge-selftest.json"
echo.
echo DONE: %CD%\dist\B-LumaForge\B-LumaForge.exe
explorer dist\B-LumaForge
pause
exit /b 0

:nopython
echo Python 3.12 not found. Installing via winget...
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
echo.
echo Python installed. CLOSE this window and run build_exe.bat again.
pause
exit /b 1

:fail
echo.
echo BUILD FAILED. Copy the text above and send it to Claude.
pause
exit /b 1
