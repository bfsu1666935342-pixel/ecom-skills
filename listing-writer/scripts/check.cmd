@echo off
setlocal enabledelayedexpansion
rem Listing mechanical checker: read only, writes nothing.
rem Usage: check.cmd draft.json  (relative path is resolved against the workspace)
set "PY="

if defined LISTING_PYTHON if exist "%LISTING_PYTHON%" set "PY=%LISTING_PYTHON%"

rem python bundled in the app: <app>\runtime\python\python.exe
if not defined PY if exist "%~dp0..\..\..\runtime\python\python.exe" set "PY=%~dp0..\..\..\runtime\python\python.exe"

if not defined PY (
  for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
    if exist "%%D\dependencies\python\python.exe" set "PY=%%D\dependencies\python\python.exe"
  )
)

if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)

if not defined PY (
  py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)

if not defined PY (
  echo Python 3.10+ not found. Install Python or set LISTING_PYTHON to python.exe
  exit /b 1
)

set "TARGET=%~1"
if "%TARGET%"=="" (
  echo usage: check.cmd draft.json
  exit /b 2
)

rem resolve relative path: current dir first, then workspace
if not exist "%TARGET%" (
  if defined ECOM_WORKSPACE if exist "%ECOM_WORKSPACE%\%TARGET%" set "TARGET=%ECOM_WORKSPACE%\%TARGET%"
)

%PY% -u "%~dp0check_listing.py" "%TARGET%"
exit /b %errorlevel%
