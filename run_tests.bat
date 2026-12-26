@echo off
rem Runs generated testbenches in the Vivado simulator and writes a report.
rem Usage: run_tests.bat FOLDER... [options]        Help: run_tests.bat --help
rem        run_tests.bat score FOLDER... [options]  Help: run_tests.bat score --help
rem The second form tests a testbench with the bugs from `uvmgen inject`.
rem
rem Needs no installed packages. If there is no Python 3.8 or later on the path,
rem it uses the one that comes with Vivado.
setlocal
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
set "CHECK=import sys; sys.exit(sys.version_info < (3, 8))"
if not defined VIVADO_ROOT set "VIVADO_ROOT=C:\Xilinx\Vivado"

set "PY="
py -3 -c "%CHECK%" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "%CHECK%" >nul 2>nul && set "PY=python"
if defined PY goto run
for /d %%v in ("%VIVADO_ROOT%\*") do for /d %%p in ("%%v\tps\win64\python-3*") do (
    if exist "%%p\bin\python.exe" set PY="%%p\bin\python.exe"
    if exist "%%p\python.exe" set PY="%%p\python.exe"
)
if defined PY goto run
echo Python was not found. Install it from python.org, or set VIVADO_ROOT to the
echo folder that holds your Vivado versions.
exit /b 2

:run
if not defined UVMGEN_MODULE set "UVMGEN_MODULE=uvmgen.run"
%PY% -m %UVMGEN_MODULE% %*
exit /b %errorlevel%
