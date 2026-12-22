@echo off
rem ==========================================================================
rem  Navnidhi Stock Management - one-time setup for Windows
rem  Double-click this file (or run it from Command Prompt) after installing
rem  Python, Node.js and PostgreSQL. Safe to run again at any time.
rem ==========================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title Navnidhi - setup
echo.
echo  ============================================================
echo    Navnidhi Stock Management - Windows setup
echo  ============================================================
echo.

rem ---------------------------------------------------------------- 1. Python
where python >nul 2>nul
if errorlevel 1 goto :no_python
python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)"
if errorlevel 1 goto :bad_python
for /f "delims=" %%v in ('python --version') do echo  [OK] %%v

rem ---------------------------------------------------------------- 2. Node.js
where npm >nul 2>nul
if errorlevel 1 goto :no_node
for /f "delims=" %%v in ('node --version') do echo  [OK] Node.js %%v

rem ---------------------------------------------------------------- 3. PostgreSQL
set "PGBIN="
for /f "delims=" %%p in ('where psql 2^>nul') do if not defined PGBIN set "PGBIN=%%~dpp"
if not defined PGBIN for /d %%d in ("%ProgramFiles%\PostgreSQL\*") do if exist "%%~d\bin\psql.exe" set "PGBIN=%%~d\bin\"
if not defined PGBIN goto :no_pg
echo  [OK] PostgreSQL tools in %PGBIN%
echo.

rem ---------------------------------------------------------------- 4. database
if exist "backend\local_settings.bat" (
  echo  Found saved database settings in backend\local_settings.bat
  call "backend\local_settings.bat"
  goto :have_settings
)
echo  Enter the password you chose for the 'postgres' user while installing PostgreSQL.
echo  (Letters and digits only work best.)
set "PGPASS="
set /p "PGPASS=  postgres password: "
if not defined PGPASS goto :no_pass
set "NAVNIDHI_PGPASS=%PGPASS%"
set "NAVNIDHI_DB_URL=postgresql://postgres:%PGPASS%@127.0.0.1:5432/navnidhi"

:have_settings
set "PGPASSWORD=%NAVNIDHI_PGPASS%"
"%PGBIN%psql.exe" -h 127.0.0.1 -p 5432 -U postgres -d postgres -tAc "select 1" >nul 2>nul
if errorlevel 1 goto :pg_connect
"%PGBIN%psql.exe" -h 127.0.0.1 -p 5432 -U postgres -d postgres -tAc "select 1 from pg_database where datname='navnidhi'" | findstr "1" >nul
if errorlevel 1 (
  "%PGBIN%psql.exe" -h 127.0.0.1 -p 5432 -U postgres -d postgres -qc "create database navnidhi" || goto :fail
  echo  [OK] Database 'navnidhi' created
) else (
  echo  [OK] Database 'navnidhi' already exists
)
(
  echo @echo off
  echo rem Written by setup_windows.bat - database connection used by start_windows.bat
  echo set "NAVNIDHI_PGPASS=%NAVNIDHI_PGPASS%"
  echo set "NAVNIDHI_DB_URL=%NAVNIDHI_DB_URL%"
) > "backend\local_settings.bat"
echo.

rem ---------------------------------------------------------------- 5. backend packages
echo  Installing backend packages (first time takes 1-2 minutes)...
if not exist "backend\.venv\Scripts\python.exe" python -m venv "backend\.venv" || goto :fail
"backend\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet --disable-pip-version-check
"backend\.venv\Scripts\python.exe" -m pip install -r "backend\requirements.txt" --quiet --disable-pip-version-check || goto :fail
echo  [OK] Backend packages installed
echo.

rem ---------------------------------------------------------------- 6. frontend build
echo  Installing and building the web interface (first time takes 1-3 minutes)...
pushd frontend
call npm install --no-fund --no-audit || (popd & goto :fail)
call npm run build || (popd & goto :fail)
popd
echo  [OK] Web interface built
echo.

rem ---------------------------------------------------------------- 7. settings file (.env) and admin sign-in
if not exist ".env" (
  copy /y ".env.example" ".env" >nul
  echo  [OK] Created .env
) else (
  echo  [OK] .env already exists - settings kept
)
rem asks for the admin username / password only when ADMIN_PASSWORD is still empty
"backend\.venv\Scripts\python.exe" "backend\scripts\set_admin.py" --if-missing || goto :fail
rem asks for the company email + 16-letter Google App Password (tested, then saved to .env) unless already connected
"backend\.venv\Scripts\python.exe" "backend\scripts\set_mail.py" --if-missing
echo.
echo  ============================================================
echo    Setup complete.  Double-click  start_windows.bat  to run.
echo  ============================================================
echo.
pause
exit /b 0

:no_python
echo  [X] Python was not found. Install Python 3.12 from https://www.python.org/downloads/
echo      and tick "Add python.exe to PATH" on the first installer screen. Then run this again.
goto :fail
:bad_python
echo  [X] Python 3.10 - 3.14 is required (3.12 recommended). Found:
python --version
goto :fail
:no_node
echo  [X] Node.js was not found. Install the LTS version from https://nodejs.org/ and run this again.
goto :fail
:no_pg
echo  [X] PostgreSQL was not found. Install it from https://www.postgresql.org/download/windows/
echo      (keep port 5432, remember the password) and run this again.
goto :fail
:no_pass
echo  [X] No password entered.
goto :fail
:pg_connect
echo  [X] Could not connect to PostgreSQL on 127.0.0.1:5432 with that password.
echo      - Check the PostgreSQL service is running (Win+R, services.msc, "postgresql-x64-...").
echo      - If the password was wrong, delete backend\local_settings.bat and run this again.
goto :fail
:fail
echo.
echo  Setup did not finish. Fix the message above and run setup_windows.bat again.
echo.
pause
exit /b 1
