@echo off
rem Creates the Python environment the first time, then runs the app.
setlocal
if not defined HEY_CLAUDE_HOME set "HEY_CLAUDE_HOME=%USERPROFILE%\.hey-claude"
set "PY=%HEY_CLAUDE_HOME%\venv\Scripts\python.exe"
fc /b "%~dp0requirements.txt" "%HEY_CLAUDE_HOME%\installed.txt" >nul 2>&1 && goto run
echo Installing, this takes a minute or two the first time...
python -m venv "%HEY_CLAUDE_HOME%\venv" || goto failed
"%PY%" -m pip install -q --disable-pip-version-check -r "%~dp0requirements.txt" || goto failed
copy /y "%~dp0requirements.txt" "%HEY_CLAUDE_HOME%\installed.txt" >nul
:run
rem With nothing after it, she runs from her icon by the clock, without a window.
if "%~1"=="" (start "" "%HEY_CLAUDE_HOME%\venv\Scripts\pythonw.exe" "%~dp0hey_claude.py" & exit /b 0)
"%PY%" "%~dp0hey_claude.py" %*
exit /b %errorlevel%
:failed
echo Installation failed. See the message above.
exit /b 1
