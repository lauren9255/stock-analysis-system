@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Start this project Flask server first. Requires a valid recent 2454 snapshot. No Gemini calls.
"%PY%" -m tests.test_refresh_link 2454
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
