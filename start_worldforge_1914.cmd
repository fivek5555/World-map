@echo off
cd /d "%~dp0"
setlocal
set "WF_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%WF_PY%" (
  echo Missing Python 3.12+ virtual environment. See README.md.
  pause
  exit /b 1
)
if not exist "data\historical\registry.json" (
  echo Missing explicit historical registry. See README.md.
  pause
  exit /b 1
)
"%WF_PY%" main.py --history-catalog
if errorlevel 1 pause
