@echo off
setlocal
set "entry=bootstrap.py"
if "%~1"=="" if exist "%~dp0setup_studio.py" set "entry=setup_studio.py"
where.exe py.exe >nul 2>nul
if errorlevel 1 goto python
py.exe -3 -I -B -X utf8 "%~dp0%entry%" %*
goto end
:python
python.exe -I -B -X utf8 "%~dp0%entry%" %*
:end
set result=%errorlevel%
if "%~1"=="" if not "%result%"=="0" pause
exit /b %result%
