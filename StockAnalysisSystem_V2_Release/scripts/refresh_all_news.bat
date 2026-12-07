@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Stop the scheduler first. This updates all four stocks and may call Gemini.
choice /C YN /N /M "Continue? [Y/N] "
if errorlevel 2 goto cancel
if errorlevel 1 goto run
goto fail
:run
"%PY%" -m backend.jobs.refresh_news 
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
