@echo off
rem The gradusomr GUI from its Google Drive copy, on a machine without a GPU: double-click.
rem Close this window to stop it. setup.cmd (once) makes the venvs it uses.
rem   <Drive folder>\gradusomr      this repo, with scans\ (the prints, the reads, your review marks)
rem   <Drive folder>\gradus\server  the Gradus code the pipeline assembles and checks with
rem   <Drive folder>\data\runs      the Lector models (lector-v3, lector-v4)
rem   <Drive folder>\gui.json       the SSH target and Gradus account
setlocal
for %%I in ("%~dp0..") do set "REPO=%%~fI"
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
if not defined GRADUSOMR_VENVS set "GRADUSOMR_VENVS=%USERPROFILE%\gradusomr-cpu"
set "GRADUSOMR_HOME=%ROOT%"
set "GRADUSOMR_DATA=%ROOT%\data"
set "GRADUS_SERVER=%ROOT%\gradus\server"
set "GRADUS_PYTHON=%GRADUSOMR_VENVS%\gradus\Scripts\python.exe"
set "PYTHONPATH=%REPO%"
set "PYTHONIOENCODING=utf-8"
rem compiled .pyc files stay on this machine, not in Drive
set "PYTHONPYCACHEPREFIX=%GRADUSOMR_VENVS%\pycache"
set "PY=%GRADUSOMR_VENVS%\gradusomr\Scripts\python.exe"
if not exist "%PY%" (
  echo gradusomr's venv was not found in %GRADUSOMR_VENVS%.
  echo Run SETUP.cmd once first.
  pause
  exit /b 1
)
cd /d "%REPO%"
"%PY%" -m gradusomr.gui %*
if errorlevel 1 pause
