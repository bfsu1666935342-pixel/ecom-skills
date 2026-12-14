@echo off
setlocal
rem Import a carrier quote (xlsx) into a rate card.
rem Usage: import.cmd <xlsx> [--provider NAME] [--channel CHANNEL] [--sheet SHEET]
set "HERE=%~dp0"
set "PY="

if defined QUOTE_PYTHON if exist "%QUOTE_PYTHON%" set "PY=%QUOTE_PYTHON%"
if not defined PY if exist "%HERE%..\..\..\runtime\python\python.exe" set "PY=%HERE%..\..\..\runtime\python\python.exe"
if not defined PY (
  for /d %%D in ("%USERPROFILE%\.dsh\dsh-runtimes\*") do (
    if exist "%%D\dependencies\python\python.exe" set "PY=%%D\dependencies\python\python.exe"
  )
)
if not defined PY (
  python -c "import sys, openpyxl; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)

if not defined PY (
  echo Python 3.10+ with openpyxl not found. Install it or set QUOTE_PYTHON to python.exe
  exit /b 1
)

set PYTHONIOENCODING=utf-8
set "ARGS="
:loop
if "%~1"=="" goto run
set "A=%~1"
if not exist "%A%" if defined ECOM_WORKSPACE if exist "%ECOM_WORKSPACE%\%A%" set "A=%ECOM_WORKSPACE%\%A%"
set ARGS=%ARGS% "%A%"
shift
goto loop

:run
"%PY%" -u "%HERE%import_quote.py" %ARGS%
exit /b %errorlevel%
