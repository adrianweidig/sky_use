@echo off
setlocal
if not exist "%~dp0pipeline-venv\Scripts\python.exe" goto setup
  "%~dp0pipeline-venv\Scripts\python.exe" -I -B -X utf8 "%~dp0scripts\skyuse_companion.py" freefall %*
exit /b %errorlevel%
:setup
  "%~dp0setup.cmd" freefall %*
