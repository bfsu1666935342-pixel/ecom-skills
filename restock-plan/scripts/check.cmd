@echo off
setlocal
set "HERE=%~dp0"
set "PY="
if defined RESTOCK_PYTHON if exist "%RESTOCK_PYTHON%" set "PY=%RESTOCK_PYTHON%"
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
  echo Python 3.10+ with openpyxl not found. Install it or set RESTOCK_PYTHON to python.exe
  exit /b 1
)
set PYTHONIOENCODING=utf-8
"%PY%" -u "%HERE%check_stock.py" %*
exit /b %errorlevel%