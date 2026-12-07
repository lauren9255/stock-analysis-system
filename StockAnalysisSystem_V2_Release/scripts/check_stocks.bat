@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Start MySQL first. Checks prices and dates without updating the database.
"%PY%" -m backend.jobs.update_stocks --check-only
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
