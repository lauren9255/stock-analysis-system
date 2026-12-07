@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Start MySQL in XAMPP first. Stop any other Flask server on port 5000.
"%PY%" -m backend.api.app 
set "RC=%ERRORLEVEL%"
echo Exit code: %RC%
pause
exit /b %RC%
:cancel
echo Cancelled.
pause
exit /b 0
:fail
pause
exit /b 1
