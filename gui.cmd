@echo off
rem The gradusomr GUI: double-click, or run from a terminal. Close this window to stop it.
cd /d "%~dp0"
set PYTHONPATH=%~dp0
"%LOCALAPPDATA%\gradusomr\venv\Scripts\python.exe" -m gradusomr.gui %*
