@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo Stop the scheduler and any other news update first. This may call Gemini.
echo 1: 2330   2: 2317   3: 2308   4: 2454   5: Cancel
choice /C 12345 /N /M "Select [1-5]: "
if errorlevel 5 goto cancel
if errorlevel 4 (set "SID=2454"& goto run)
if errorlevel 3 (set "SID=2308"& goto run)
if errorlevel 2 (set "SID=2317"& goto run)
if errorlevel 1 (set "SID=2330"& goto run)
goto fail
:run
"%PY%" -m backend.jobs.refresh_news %SID%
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
