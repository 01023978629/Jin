@echo off
rem 만물인테리어 24시 AI 운영 허브 — 로컬 백엔드 (Windows)
rem 두 번 누르면 server.py 가 뜨고 브라우저가 열립니다. 창을 닫거나 Ctrl+C 로 끕니다.
chcp 65001 >nul
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul && set "PY=py -3"

echo.
echo  Jin 로컬 백엔드를 시작합니다...
echo  (Python 이 없으면 https://www.python.org/downloads/ 에서 설치해 주세요)
echo.

%PY% server.py --port 8765 --open
if errorlevel 1 (
  echo.
  echo  서버가 정상적으로 끝나지 않았습니다. 위 메시지를 확인해 주세요.
  pause
)
