@echo off
setlocal
where.exe py.exe >nul 2>nul
if errorlevel 1 goto python
py.exe -3 -I -B -X utf8 "%~dp0bootstrap.py" %*
goto end
:python
python.exe -I -B -X utf8 "%~dp0bootstrap.py" %*
:end
set result=%errorlevel%
if "%~1"=="" pause
exit /b %result%
