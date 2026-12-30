@echo off
rem Start Mindspace on this PC only: http://127.0.0.1:8790
rem   start.cmd --demo     plays a scripted task at http://127.0.0.1:8791 (no model)
setlocal
title Mindspace
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
  echo Mindspace needs uv. Install it with:  winget install astral-sh.uv
  echo Then open a new window and run start.cmd again.
  pause
  exit /b 1
)

uv sync --quiet
if errorlevel 1 (
  echo Couldn't install what Mindspace needs. The reason is above.
  pause
  exit /b 1
)

rem The AIs' own browser: about 150 MB, once. Playwright does nothing if the right one is already here.
rem The demo needs none.
echo " %* " | findstr /c:"--demo" >nul
if errorlevel 1 (
  .venv\Scripts\python.exe -m playwright install chromium
  if errorlevel 1 echo Couldn't get the AIs' browser. Web tasks won't work until start.cmd can download it.
)

.venv\Scripts\python.exe -m mindspace %*
if errorlevel 1 pause
