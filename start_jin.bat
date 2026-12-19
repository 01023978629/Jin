@echo off
setlocal
cd /d "%~dp0"
set "PY="
if defined JIN_PYTHON call :find_python "%JIN_PYTHON%"
if not defined PY call :find_python "%~dp0.venv\Scripts\python.exe"
if not defined PY call :find_python py -3
if not defined PY call :find_python python
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-*") do if not defined PY call :find_python "%%~fD\python.exe"
if not defined PY for /d %%D in ("%USERPROFILE%\AppData\Local\Python\pythoncore-*") do if not defined PY call :find_python "%%~fD\python.exe"
if not defined PY (
  echo Python 3.8+ was not found. Set JIN_PYTHON to the path of python.exe.
  pause
  exit /b 1
)

"%PY%" %PY_ARGS% -B "%~dp0server.py" --port 8765 --open <nul
if errorlevel 1 (
  echo Jin could not start. See the message above.
  pause
  exit /b 1
)
exit /b 0

:find_python
"%~1" %2 -c "import sys; assert sys.version_info >= (3, 8)" <nul >nul 2>nul
if errorlevel 1 exit /b
set "PY=%~1"
set "PY_ARGS=%2"
exit /b
