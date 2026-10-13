@echo off
rem Start the duplicate review app (http://127.0.0.1:5051). Double-click, or run from a command prompt.
rem Uses a Python that already has Flask and pandas (Anaconda), otherwise a private Python environment in
rem %LOCALAPPDATA%\gesla-dedup-venv that the first start creates (short path: Windows limits path length).
setlocal
cd /d "%~dp0"
set "REPO=%CD%"
set "VENV=%LOCALAPPDATA%\gesla-dedup-venv"

rem Windows "Extract All" unzips gesla-dedup-review-data.zip into its own folder: move its contents into place.
if not exist "%REPO%\review_app\cache\index.json" (
  for %%P in ("%REPO%\gesla-dedup-review-data" "%REPO%\..\gesla-dedup-review-data" "%REPO%\..\..\gesla-dedup-review-data" "%USERPROFILE%\Downloads\gesla-dedup-review-data") do (
    if not exist "%REPO%\review_app\cache\index.json" if exist "%%~P\review_app\cache\index.json" if exist "%%~P\review_data" (
      echo Moving the review data from %%~fP into place ...
      robocopy "%%~P\review_app\cache" "%REPO%\review_app\cache" /e /move /njh /njs /nfl /ndl /np >nul
      robocopy "%%~P\review_data" "%REPO%\review_data" /e /move /njh /njs /nfl /ndl /np >nul
    )
  )
)
if not exist "%REPO%\review_app\cache\index.json" (
  echo.
  echo The review data is missing. Download gesla-dedup-review-data.zip ^(the link you received^) and
  echo extract it into this folder:
  echo   %REPO%
  echo so that the folders review_app\cache and review_data appear here. Then start this file again.
  echo.
  pause
  exit /b 1
)

set "PY="
if exist "%VENV%\Scripts\python.exe" "%VENV%\Scripts\python.exe" -c "import flask, pandas" >nul 2>nul && set "PY=%VENV%\Scripts\python.exe"
if not defined PY for %%C in ("C:\ProgramData\anaconda3\python.exe" "%USERPROFILE%\anaconda3\python.exe") do (
  if not defined PY if exist %%C %%C -c "import flask, pandas" >nul 2>nul && set "PY=%%~C"
)
if not defined PY call :make_env
if not defined PY (
  echo.
  pause
  exit /b 1
)

echo Starting the review app at http://127.0.0.1:5051  (close this window to stop it)
start "" http://127.0.0.1:5051
cd /d "%REPO%\review_app"
"%PY%" app.py
if errorlevel 1 pause
exit /b 0

:make_env
set "BASE="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "BASE=py -3"
if not defined BASE python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "BASE=python"
if not defined BASE (
  echo Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/windows/
  echo ^(tick "Add python.exe to PATH" during the installation^), then start this file again.
  exit /b 0
)
echo First start: creating the Python environment and installing Flask, pandas and NumPy (one or two minutes) ...
if exist "%VENV%" rmdir /s /q "%VENV%"
%BASE% -m venv "%VENV%" || (echo Could not create the Python environment in %VENV%. & exit /b 0)
"%VENV%\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check flask pandas numpy || (
  echo Installing Flask, pandas and NumPy failed ^(see the messages above; an internet connection is needed^).
  exit /b 0
)
set "PY=%VENV%\Scripts\python.exe"
exit /b 0
