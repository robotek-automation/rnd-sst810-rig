@echo off
setlocal
title SST810 Rig - keep this window open
cd /d "%~dp0"
set PORT=8096
rem  /serve: the server in the foreground and nothing else -- how the shortcut starts it
rem  (SST810Rig.vbs -> AppWindow.ps1: no console, an app window, stopped when it closes).
set "SERVE="
if /i "%~1"=="/serve" set "SERVE=1"
rem ---------------------------------------------------------------------------
rem  SST810 Rig: the test rig's screen, logger and comparison (web app). The one launcher.
rem
rem  server.py beside this file: reads the SST810 on its COM port and the rig's PLC (:502), sends
rem  the test plan and the commands, logs the sensor and the axis, and compares the two logs. Its
rem  settings: rig_config.json one folder up. Logs and reports: Documents\SST810 Rig.
rem
rem  Already running? Then this only opens the page. Otherwise THIS WINDOW IS THE SERVER:
rem  closing it stops the UI (and the PLC stops a running test 3 s later).
rem
rem  Python: the installed app's own (..\python), else any Python on the PATH. Standard library + pyserial (vendor).
rem ---------------------------------------------------------------------------
set "SERVER=%~dp0server.py"
if not exist "%SERVER%" (
  echo The program was not found at %SERVER%
  pause
  exit /b 1
)
curl.exe -s -o NUL --max-time 2 http://127.0.0.1:%PORT%/api/status
if not errorlevel 1 (
  if not defined SERVE start "" http://localhost:%PORT%/
  exit /b 0
)
set "PY=%~dp0..\python\python.exe"
if not exist "%PY%" set "PY=python"
if not defined SERVE start "" /b cmd /c "for /l %%i in (1,1,20) do (curl.exe -s -o NUL --max-time 1 http://127.0.0.1:%PORT%/api/status && (start "" http://localhost:%PORT%/ & exit) & timeout /t 1 >NUL)"
echo SST810 Rig on http://localhost:%PORT%/  (close this window to stop it)
"%PY%" "%SERVER%" --port %PORT% --config "%~dp0..\rig_config.json"
if defined SERVE exit /b %errorlevel%
if errorlevel 1 (
  echo.
  echo The server stopped with an error. If Python was not found, reinstall SST810 Rig,
  echo which brings its own Python.
  pause
)
