@echo off
setlocal
set "SKYUSE_HOME=%LOCALAPPDATA%\SkyUse"
"%SKYUSE_HOME%\pipeline-venv\Scripts\python.exe" -I -B -X utf8 "%SKYUSE_HOME%\scripts\skyuse_companion.py" freefall %*
exit /b %errorlevel%
