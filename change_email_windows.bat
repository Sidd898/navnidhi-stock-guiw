@echo off
rem ==========================================================================
rem  Navnidhi - connect or change the company email (Gmail + App Password)
rem  Asks for the email address and the 16-letter App Password, tests the
rem  sign-in (nothing is sent) and saves it to .env. The app does not need
rem  a restart.
rem ==========================================================================
setlocal
cd /d "%~dp0"
title Navnidhi - company email
if not exist "backend\.venv\Scripts\python.exe" (
  echo  Run setup_windows.bat first.
  pause
  exit /b 1
)
if not exist ".env" copy /y ".env.example" ".env" >nul
"backend\.venv\Scripts\python.exe" "backend\scripts\set_mail.py"
echo.
pause
