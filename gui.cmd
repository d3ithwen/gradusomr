@echo off
rem The gradusomr GUI: double-click, or run from a terminal. Close this window to stop it.
rem The venv and the data are in %USERPROFILE%\gradusomr (GRADUSOMR_HOME set beforehand wins).
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0"
if not defined GRADUSOMR_HOME set "GRADUSOMR_HOME=%USERPROFILE%\gradusomr"
if not exist "%GRADUSOMR_HOME%\venv\Scripts\python.exe" (
  echo gradusomr's venv was not found in %GRADUSOMR_HOME%.
  echo Run setup.ps1, or set GRADUSOMR_HOME to the folder that holds venv and data.
  pause
  exit /b 1
)
"%GRADUSOMR_HOME%\venv\Scripts\python.exe" -m gradusomr.gui %*
if errorlevel 1 pause
