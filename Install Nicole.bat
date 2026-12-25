@echo off
title Install Nicole
if not exist "%~dp0Nicole\hey_claude.py" (
  echo Unzip the whole folder first: right-click the zip, choose Extract All, and run this again from there.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Who Nicole
pause
