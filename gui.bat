@echo off
rem Opens the graphical interface. Usage: gui.bat [CONFIG]
rem run_tests.bat finds Python, and starts this module instead of its own.
setlocal
set "UVMGEN_MODULE=uvmgen.gui"
call "%~dp0run_tests.bat" %*
if errorlevel 1 pause
