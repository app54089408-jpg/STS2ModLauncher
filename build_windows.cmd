@echo off
setlocal
cd /d "%~dp0"
set "PY_EXE="
for %%V in (310 311 312 313) do (
    call :check "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
    call :check "%ProgramFiles%\Python%%V\python.exe"
    call :check "%SystemDrive%\Python%%V\python.exe"
)
if not defined PY_EXE for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do call :check "%%P"
if not defined PY_EXE (
    echo Install 64-bit Python 3.10-3.13 with Tcl/Tk, Pillow and PyInstaller.
    pause
    exit /b 1
)
"%PY_EXE%" "%~dp0build_windows.py" %*
set "RESULT=%errorlevel%"
pause
exit /b %RESULT%

:check
if defined PY_EXE exit /b 0
if not exist "%~1" exit /b 0
if /i "%~dp1"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" exit /b 0
"%~1" -c "import struct,sys,tkinter,PIL,PyInstaller;sys.exit(not ((3,10) <= sys.version_info[:2] < (3,14) and struct.calcsize('P') == 8))" >nul 2>&1
if errorlevel 1 exit /b 0
set "PY_EXE=%~1"
exit /b 0
