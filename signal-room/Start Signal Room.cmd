@echo off
cd /d "%~dp0"
py -3.12 -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if not errorlevel 1 goto use_launcher
python -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if not errorlevel 1 goto use_python
echo Signal Room live needs Python 3.12 from python.org.
echo To try it without installing anything, open Try Signal Room.html.
pause
exit /b 1
:use_launcher
py -3.12 launch.py
goto finished
:use_python
python launch.py
:finished
set "RESULT=%errorlevel%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
