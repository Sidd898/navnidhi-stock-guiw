@echo off
rem ==========================================================================
rem  Navnidhi - open the app as soon as the server is ready (called by start_windows.bat)
rem
rem  Opens an app window (Microsoft Edge, else Google Chrome) that is allowed to speak straight away, so the
rem  sign-in greeting is heard the moment your name appears - a normal browser tab stays silent until the first
rem  click (browser autoplay rule).  Settings (backend\local_settings.bat):
rem     set NAVNIDHI_APP_WINDOW=0         open a normal browser tab instead (greeting waits for the first click)
rem     set NAVNIDHI_BROWSER=chrome       prefer Chrome over Edge
rem ==========================================================================
setlocal EnableExtensions
if "%NAVNIDHI_PORT%"=="" set "NAVNIDHI_PORT=8000"
set "URL=http://localhost:%NAVNIDHI_PORT%"

rem ---- wait until the server answers (no fixed delay: opens the moment it is up, at most ~60 s)
set /a N=0
:wait
set /a N+=1
where curl >nul 2>nul
if errorlevel 1 (
  powershell -NoProfile -Command "try{Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 '%URL%/api/health'|Out-Null;exit 0}catch{exit 1}" >nul 2>nul
) else (
  curl -s -f -o nul --max-time 2 "%URL%/api/health" >nul 2>nul
)
if not errorlevel 1 goto ready
if %N% GEQ 120 goto ready
ping -n 1 -w 500 127.0.0.1 >nul 2>nul
goto wait

:ready
if "%NAVNIDHI_APP_WINDOW%"=="0" goto tab
set "EDGE="
set "CHROME="
for %%P in ("%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" "%LocalAppData%\Microsoft\Edge\Application\msedge.exe") do if not defined EDGE if exist %%P set "EDGE=%%~P"
for %%P in ("%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" "%LocalAppData%\Google\Chrome\Application\chrome.exe") do if not defined CHROME if exist %%P set "CHROME=%%~P"
set "BROWSER=%EDGE%"
if /i "%NAVNIDHI_BROWSER%"=="chrome" if defined CHROME set "BROWSER=%CHROME%"
if not defined BROWSER set "BROWSER=%CHROME%"
if not defined BROWSER goto tab
rem its own profile folder, so the switches apply even when the browser is already open for other work
start "" "%BROWSER%" --app=%URL% --autoplay-policy=no-user-gesture-required --user-data-dir="%LocalAppData%\Navnidhi\browser" --no-first-run --no-default-browser-check --start-maximized
exit /b 0

:tab
start "" %URL%
exit /b 0
