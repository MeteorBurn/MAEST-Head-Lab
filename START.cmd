@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist "MAEST Head Lab.exe" (
  echo Desktop executable missing. See docs\development.md.
  pause
  exit /b 1
)
start "" "%~dp0MAEST Head Lab.exe"
