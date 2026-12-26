@echo off
rem Compile the sync_fifo testbench and run one test in the Vivado simulator.
rem Usage: run.bat [test name] [seed]
rem Run Vivado's settings64.bat first so that xvlog, xelab and xsim are found.
rem Exit code: 0 passed, 1 failed, 2 no Vivado, 3 some outputs have no model yet.
setlocal
cd /d "%~dp0"

set "TEST=%~1"
if "%TEST%"=="" set "TEST=sync_fifo_smoke_test"
set "SEED=%~2"
if "%SEED%"=="" set "SEED=1"

where xvlog >nul 2>nul
if errorlevel 1 (
    echo xvlog was not found. Run settings64.bat from the Vivado folder first.
    exit /b 2
)

call xvlog -sv -L uvm -f filelist.f -log xvlog.log
if errorlevel 1 exit /b 1

call xelab sync_fifo_tb_top -L uvm -timescale 1ns/1ps -s sync_fifo_sim -log xelab.log
if errorlevel 1 exit /b 1

call xsim sync_fifo_sim -R -testplusarg "UVM_TESTNAME=%TEST%" -sv_seed %SEED% -log %TEST%.log
if errorlevel 1 exit /b 1

rem xsim exits with 0 even when UVM reports errors, so look for the verdict.
findstr /c:"TEST INCOMPLETE" %TEST%.log >nul
if not errorlevel 1 exit /b 3
findstr /c:"TEST PASSED" %TEST%.log >nul
if errorlevel 1 exit /b 1
exit /b 0
