@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Preview only. No API calls or data writes.
"%PY%" -m backend.jobs.auto_update --dry-run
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
