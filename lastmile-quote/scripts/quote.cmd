@echo off
setlocal
rem Quote last-mile cost from a rate card.
rem Usage: quote.cmd --l 45 --w 35 --h 25 --weight 3 --zone 5 [--fuel 0.15]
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
  python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)

if not defined PY (
  echo Python 3.10+ not found. Install Python or set QUOTE_PYTHON to python.exe
  exit /b 1
)

set PYTHONIOENCODING=utf-8
set "ARGS="
:loop
if "%~1"=="" goto run
set "A=%~1"
set ARGS=%ARGS% "%A%"
shift
goto loop

:run
"%PY%" -u "%HERE%quote.py" %ARGS%
exit /b %errorlevel%
