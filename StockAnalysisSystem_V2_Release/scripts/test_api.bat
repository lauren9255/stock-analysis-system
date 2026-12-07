@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Start MySQL and this project Flask server first. No Gemini calls.
"%PY%" -m tests.test_api_v2 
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
