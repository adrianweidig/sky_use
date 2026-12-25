@echo off
setlocal
set "SKY_HOME=%~dp0scripts"
if not exist "%SKY_HOME%\sky.py" set "SKY_HOME=%LOCALAPPDATA%\SkyUse\scripts"
"%LOCALAPPDATA%\SkyUse\pipeline-venv\Scripts\python.exe" -I -B "%SKY_HOME%\sky.py" %*
