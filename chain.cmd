@echo off
rem The training plan, unattended (python -m gradusomr.chain): double-click, or run from a terminal.
rem Steps already done are skipped and a crashed run resumes, so starting it again is always safe.
rem Closing this window stops it. Log: %GRADUSOMR_HOME%\data\chain.log
rem The venv and the data are in %USERPROFILE%\gradusomr (GRADUSOMR_HOME set beforehand wins).
setlocal
title Lector training chain
cd /d "%~dp0"
set "PYTHONPATH=%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
if not defined GRADUSOMR_HOME set "GRADUSOMR_HOME=%USERPROFILE%\gradusomr"
if not exist "%GRADUSOMR_HOME%\venv\Scripts\python.exe" (
  echo gradusomr's venv was not found in %GRADUSOMR_HOME%.
  echo Run setup.ps1, or set GRADUSOMR_HOME to the folder that holds venv and data.
  pause
  exit /b 1
)
echo Lector training chain -- leave this window open (minimize it); closing it stops the training.
"%GRADUSOMR_HOME%\venv\Scripts\python.exe" -m gradusomr.chain %*
echo.
echo The chain has stopped (log: %GRADUSOMR_HOME%\data\chain.log).
pause
