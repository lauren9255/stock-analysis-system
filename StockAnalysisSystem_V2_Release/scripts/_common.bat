@echo off
cd /d "%~dp0.." || exit /b 1
if not exist "backend\api\app.py" (
  echo ERROR: Put this scripts folder inside the organized project root.
  exit /b 1
)
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo ERROR: Run setup.bat first.
  exit /b 1
)
exit /b 0
