@echo off
setlocal
"%LOCALAPPDATA%\SkydiveLocal\pipeline-venv\Scripts\python.exe" -I -B "%LOCALAPPDATA%\SkydiveLocal\scripts\skytools.py"
exit /b %errorlevel%
