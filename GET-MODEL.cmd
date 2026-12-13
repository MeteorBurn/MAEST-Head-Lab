@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Python runtime missing. Extract the portable package, or see README.md.
  pause
  exit /b 1
)
"%PY%" -X utf8 -B lab.py --get-model
set "rc=%errorlevel%"
pause
exit /b %rc%
