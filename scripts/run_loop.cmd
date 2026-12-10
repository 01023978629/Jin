@echo off
rem 운영부 작업 스케줄러에서 부르기 쉬운 얇은 껍데기입니다.
rem   run_loop.cmd review --host claude --plan PLAN.md
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
python "%~dp0run_loop.py" %*
exit /b %ERRORLEVEL%
