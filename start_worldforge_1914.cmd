@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing Python 3.12+ virtual environment. See README.md.
  pause
  exit /b 1
)
if not exist "data\historical\registry.json" (
  echo Missing explicit historical registry. See README.md.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" main.py --history-catalog
if errorlevel 1 pause
