@echo off
setlocal
rem Competitor teardown report renderer: data.json -> self-contained HTML.
rem Usage: render.cmd data.json [-o out.html]
set "HERE=%~dp0"
set "PY="

if defined COMP_PYTHON if exist "%COMP_PYTHON%" set "PY=%COMP_PYTHON%"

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
  py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)

if not defined PY (
  echo Python 3.10+ not found. Install Python or set COMP_PYTHON to python.exe
  exit /b 1
)

set "ARGS="
:loop
if "%~1"=="" goto run
set "A=%~1"
if not exist "%A%" if defined ECOM_WORKSPACE if exist "%ECOM_WORKSPACE%\%A%" set "A=%ECOM_WORKSPACE%\%A%"
set ARGS=%ARGS% "%A%"
shift
goto loop

:run
set PYTHONIOENCODING=utf-8
"%PY%" -u "%HERE%render.py" %ARGS%
exit /b %errorlevel%
