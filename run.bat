@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  set PY=.venv\Scripts\python.exe
) else (
  set PY=python
)
%PY% -c "import webview" >nul 2>nul
if errorlevel 1 %PY% -m pip install -r requirements.txt
%PY% -m ableton_live_arrangement_2_session
