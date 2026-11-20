@echo off
rem One-time setup on a machine without a GPU (see setup.ps1): double-click.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
pause
