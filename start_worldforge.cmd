@echo off
cd /d "%~dp0"
setlocal
set "WF_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%WF_PY%" (
  echo Missing .venv. Install Python 3.12+ and follow README.md.
  pause
  exit /b 1
)
"%WF_PY%" main.py %*
if errorlevel 1 pause
