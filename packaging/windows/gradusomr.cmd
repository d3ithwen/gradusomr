@echo off
rem gradusomr: opens in your browser. Close this window to stop it.
title gradusomr
"%~dp0python\python.exe" -s -m gradusomr.gui %*
if errorlevel 1 pause
