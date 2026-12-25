@echo off
title Install WHO
if not exist "%~dp0WHO\hey_claude.py" (
  echo Unzip the whole folder first: right-click the zip, choose Extract All, and run this again from there.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Who WHO
pause
