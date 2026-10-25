@echo off
REM One-click launcher for content-writer-mcp.
REM Double-click this file (or run it from a terminal) to start the server.
REM If ngrok is installed and on PATH, it's launched in a second window too.

cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo ERROR: venv not found. Run this first:
    echo     py -m venv venv
    echo     venv\Scripts\python -m pip install -r requirements.txt
    pause
    exit /b 1
)

if not exist ".env" (
    echo ERROR: .env not found. Copy .env.example to .env and fill it in first.
    pause
    exit /b 1
)

REM Read MCP_PORT from .env (defaults to 8420 if not set), so the ngrok
REM window always tunnels the same port the server actually binds to.
set "MCP_PORT=8420"
for /f "usebackq tokens=1,2 delims==" %%A in (".env") do (
    if /i "%%A"=="MCP_PORT" if not "%%B"=="" set "MCP_PORT=%%B"
)

REM `where` only sees PATH as of when the current process tree started - if
REM ngrok was installed/added to PATH after this terminal/Explorer session
REM opened, it won't show up here even though it's really installed. Fall
REM back to checking known install locations directly before giving up.
set "NGROK="
for /f "delims=" %%P in ('where ngrok 2^>nul') do if not defined NGROK set "NGROK=%%P"
if not defined NGROK if exist "C:\ngrok-v3-stable-windows-amd64\ngrok.exe" set "NGROK=C:\ngrok-v3-stable-windows-amd64\ngrok.exe"
if not defined NGROK if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ngrok.exe" set "NGROK=%LOCALAPPDATA%\Microsoft\WinGet\Links\ngrok.exe"

if defined NGROK (
    echo Starting ngrok tunnel on port %MCP_PORT% in a new window...
    start "content-writer-mcp - ngrok" cmd /k ""%NGROK%" http %MCP_PORT%"
) else (
    echo ngrok not found - skipping the tunnel. If it's installed, open a
    echo fresh terminal ^(PATH may be stale in this one^) or install it with:
    echo     winget install ngrok.ngrok
)

echo Starting content-writer-mcp server...
echo Close this window (or Ctrl+C) to stop it.
echo.
venv\Scripts\python.exe server.py

pause
