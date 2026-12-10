@echo off
setlocal
set "HERE=%~dp0"
if exist "%HERE%STS2ModLauncher.exe" goto packaged

set "SCRIPT=%HERE%sts2_mod_launcher.py"
if not exist "%SCRIPT%" (
    echo [STS2 Mod Launcher] sts2_mod_launcher.py is missing. 1>&2
    pause
    exit /b 2
)

set "PY_EXE="
call :check "%HERE%python\python.exe"
for %%V in (313 312 311 310) do (
    call :check "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
    call :check "%USERPROFILE%\AppData\Local\Programs\Python\Python%%V\python.exe"
    call :check "%ProgramFiles%\Python%%V\python.exe"
    call :check "%SystemDrive%\Python%%V\python.exe"
)
if not defined PY_EXE for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do call :check "%%P"
if not defined PY_EXE (
    echo [STS2 Mod Launcher] 64-bit Python 3.10-3.13 with Tcl/Tk is required. 1>&2
    echo Install Python with Tcl/Tk enabled and add python.exe to PATH. 1>&2
    pause
    exit /b 1
)

start "" "%PY_EXE%" "%SCRIPT%" %*
exit /b %errorlevel%

:packaged
start "" "%HERE%STS2ModLauncher.exe" %*
exit /b %errorlevel%

:check
if defined PY_EXE exit /b 0
if not exist "%~1" exit /b 0
if /i "%~dp1"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" exit /b 0
if /i "%~dp1"=="%USERPROFILE%\AppData\Local\Microsoft\WindowsApps\" exit /b 0
"%~1" -c "import struct,sys,tkinter; sys.exit(not ((3,10) <= sys.version_info[:2] < (3,14) and struct.calcsize('P') == 8))" >nul 2>&1
if errorlevel 1 exit /b 0
set "PY_EXE=%~1"
if exist "%~dp1pythonw.exe" set "PY_EXE=%~dp1pythonw.exe"
exit /b 0
