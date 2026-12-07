@echo off
setlocal
cd /d "%~dp0.." || goto fail
if not exist "requirements.txt" goto fail
if not exist "backend\api\app.py" goto fail
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>&1
if errorlevel 1 goto fallback
py -3.10 -c "import sys; assert sys.version_info[:2] == (3,10)" >nul 2>&1
if errorlevel 1 goto fallback
py -3.10 -m venv .venv
if errorlevel 1 goto fail
goto install
:fallback
python -c "import sys; assert sys.version_info[:2] == (3,10)" >nul 2>&1
if errorlevel 1 (
  echo ERROR: Install Python 3.10 and enable the Python launcher or PATH.
  goto fail
)
python -m venv .venv
if errorlevel 1 goto fail
:install
set "PY=%CD%\.venv\Scripts\python.exe"
"%PY%" -c "import sys; assert sys.version_info[:2] == (3,10)"
if errorlevel 1 goto fail
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto fail
"%PY%" -m pip check
if errorlevel 1 goto fail
"%PY%" --version
echo SETUP PASS
pause
exit /b 0
:fail
echo SETUP FAILED. Read the error above. No project source was changed.
pause
exit /b 1
