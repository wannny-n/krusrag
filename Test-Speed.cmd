@echo off
cd /d "%~dp0"
set "PY=runtime\python\python.exe"
if not exist "%PY%" set "PY=.venv\Scripts\python.exe"
"%PY%" scripts\test_target_speed.py
if errorlevel 1 (pause & exit /b 1)
start "" "%~dp0reports\speed.html"
