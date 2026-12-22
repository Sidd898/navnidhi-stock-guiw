@echo off
rem ==========================================================================
rem  Navnidhi Stock Management - start the app on Windows
rem  Keep this window open while you use the app. Close it (or Ctrl+C) to stop.
rem ==========================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title Navnidhi - server (keep this window open)
if not exist "backend\.venv\Scripts\python.exe" goto :no_setup
if not exist "frontend\dist\index.html" goto :no_setup
if exist "backend\local_settings.bat" call "backend\local_settings.bat"
if "%NAVNIDHI_PORT%"=="" set "NAVNIDHI_PORT=8000"
echo.
echo  Navnidhi is starting on  http://localhost:%NAVNIDHI_PORT%
echo  Other computers on the same network:  http://THIS-PC-IP:%NAVNIDHI_PORT%
echo  Keep this window open. Close it to stop the app.
echo.
rem opens the app window the moment the server answers (see open_app.bat)
start "" /min cmd /c call "%~dp0open_app.bat"
cd backend
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port %NAVNIDHI_PORT%
echo.
echo  The server stopped. If you did not close it yourself, read the message above.
pause
exit /b 0

:no_setup
echo  Setup has not been run yet. Double-click setup_windows.bat first.
pause
exit /b 1
