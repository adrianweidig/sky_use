@echo off
setlocal
"%LOCALAPPDATA%\SkyUse\pipeline-venv\Scripts\python.exe" -I -B -X utf8 "%LOCALAPPDATA%\SkyUse\scripts\skytools.py"
exit /b %errorlevel%
