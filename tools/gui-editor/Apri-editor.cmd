@echo off
title Editor interfaccia TaDaMoo
set "PY=%ProgramFiles%\Tadamoo\TaDaMoo\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0open_editor.py"
if errorlevel 1 pause
