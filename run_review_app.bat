@echo off
rem Start the duplicate review app (http://127.0.0.1:5051). Double-click, or run from a command prompt.
rem Uses the Anaconda Python if present, otherwise the "py" launcher, otherwise "python".
cd /d "%~dp0review_app"
set "PY=C:\ProgramData\anaconda3\python.exe"
if not exist "%PY%" (where py >nul 2>nul && (set "PY=py") || (set "PY=python"))
start "" http://127.0.0.1:5051
"%PY%" app.py
if errorlevel 1 pause
