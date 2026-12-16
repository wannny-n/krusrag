@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install.ps1" %*
if errorlevel 1 (
  echo Setup failed. See the message above.
  pause
  exit /b 1
)
echo Ready. Double-click Start.cmd.
pause
exit /b 0
