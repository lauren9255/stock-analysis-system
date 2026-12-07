@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Start MySQL first. Stop the scheduler before manual updates. This writes stock data.
choice /C YN /N /M "Continue? [Y/N] "
if errorlevel 2 goto cancel
if errorlevel 1 goto run
goto fail
:run
"%PY%" -m backend.jobs.update_stocks 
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
