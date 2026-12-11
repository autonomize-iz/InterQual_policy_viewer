@echo off
rem ---------------------------------------------------------------------------
rem  Policy Trace launcher for a shared (multi-session) Azure Virtual Desktop.
rem
rem  Double-click this file from the shared drive. It:
rem    - keeps the shared drive read-only: your Python, packages and cache go in
rem      %LOCALAPPDATA%\PolicyTrace (your own profile),
rem    - sets things up on your first run (a minute or two), then starts fast,
rem    - picks a free port, so colleagues on the same desktop don't clash,
rem    - opens Policy Trace in your browser. Close this window to stop it.
rem
rem  Needs uv: put uv.exe in the tools folder next to the app (see README).
rem ---------------------------------------------------------------------------
setlocal

rem App folder = two levels up from this script. pushd also handles \\server\share paths.
pushd "%~dp0..\.." || (echo Cannot open the Policy Trace folder. & pause & exit /b 1)

set "PT_LOCAL=%LOCALAPPDATA%\PolicyTrace"
if not exist "%PT_LOCAL%" mkdir "%PT_LOCAL%"

set "UV_EXE=%CD%\tools\uv.exe"
if exist "%UV_EXE%" goto have_uv
where uv >nul 2>nul
if errorlevel 1 (
  echo.
  echo  uv was not found. Ask the Policy Trace owner to put uv.exe in:
  echo    %CD%\tools\
  echo.
  pause
  popd & exit /b 1
)
set "UV_EXE=uv"
:have_uv

rem Everything this user writes stays in their own profile, never on the share.
set "UV_PROJECT_ENVIRONMENT=%PT_LOCAL%\venv"
set "UV_PYTHON_INSTALL_DIR=%PT_LOCAL%\python"
set "UV_CACHE_DIR=%PT_LOCAL%\uv-cache"
set "PYTHONPYCACHEPREFIX=%PT_LOCAL%\pycache"
set "NICEGUI_STORAGE_PATH=%PT_LOCAL%\nicegui"

rem Local use only: no sign-in, listening on this desktop session's localhost.
set "PV_AUTH=none"
set "PV_ALLOW_NO_AUTH="
set "HOST="

echo.
echo  Starting Policy Trace...
echo  (The first time, it sets itself up for you. That takes a minute or two.)
echo.
"%UV_EXE%" sync --frozen --no-dev --quiet
if errorlevel 1 (
  echo.
  echo  Setup failed. Check the message above, or send a screenshot to the Policy Trace owner.
  pause
  popd & exit /b 1
)

echo  Policy Trace is opening in your browser.
echo  Keep this window open while you use it. Close it to stop Policy Trace.
echo.
"%UV_EXE%" run --frozen --no-dev --no-sync python -m policy_viewer --host 127.0.0.1 %*
set "PT_EXIT=%ERRORLEVEL%"
popd
if not "%PT_EXIT%"=="0" pause
exit /b %PT_EXIT%
