@echo off
setlocal
call "%~dp0_common.bat"
if errorlevel 1 goto fail
echo ===== backend.jobs.update_stocks =====
"%PY%" -m backend.jobs.update_stocks --self-test
if errorlevel 1 goto fail
echo ===== backend.analysis.news_scoring =====
"%PY%" -m backend.analysis.news_scoring --self-test
if errorlevel 1 goto fail
echo ===== backend.analysis.decision_analysis =====
"%PY%" -m backend.analysis.decision_analysis --self-test
if errorlevel 1 goto fail
echo ===== tests.test_news_evidence =====
"%PY%" -m tests.test_news_evidence 
if errorlevel 1 goto fail
echo ===== backend.jobs.refresh_news =====
"%PY%" -m backend.jobs.refresh_news --self-test
if errorlevel 1 goto fail
echo ===== backend.jobs.auto_update =====
"%PY%" -m backend.jobs.auto_update --self-test
if errorlevel 1 goto fail
echo ===== backend.evaluation.evaluate_system =====
"%PY%" -m backend.evaluation.evaluate_system --self-test
if errorlevel 1 goto fail
echo ALL OFFLINE TEST COMMANDS PASSED. Expected 90 checks.
pause
exit /b 0
:fail
echo TEST FAILED. Read the output above.
pause
exit /b 1
