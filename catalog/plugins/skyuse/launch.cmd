@echo off
setlocal
"%LOCALAPPDATA%\SkyUse\pipeline-venv\Scripts\python.exe" -I -B "%LOCALAPPDATA%\SkyUse\scripts\skytools.py"
exit /b %errorlevel%
