@echo off
setlocal
cd /d "%~dp0"

REM ============================================================
REM  Build RhythmAI for Windows (PyInstaller)
REM
REM  Output: dist\RhythmAI\  (portable folder, no installer needed)
REM
REM  Requires: pip install pyinstaller
REM
REM  Why onedir instead of onefile:
REM    onefile unpacks itself to a temp folder on every launch
REM    (slow start), and antivirus software flags it more often.
REM ============================================================

set PY=python
where %PY% >nul 2>nul
if errorlevel 1 (
    echo [ERROR] python not found in PATH.
    pause
    exit /b 1
)

echo [1/3] Cleaning old build...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo [2/3] Running PyInstaller...
%PY% -m PyInstaller --noconfirm --clean --onedir --noconsole --name RhythmAI --add-data "assets;assets" --add-data "config.json;." --hidden-import onnxruntime --hidden-import onnxruntime.capi._pybind_state --collect-submodules onnxruntime --hidden-import dxcam --hidden-import mss --exclude-module torch --exclude-module tensorflow --exclude-module matplotlib --exclude-module scipy --exclude-module pandas main.py

if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. See messages above.
    pause
    exit /b 1
)

echo.
echo [3/3] Copying adb if present...
if exist bin\adb.exe (
    if not exist dist\RhythmAI\bin mkdir dist\RhythmAI\bin
    copy /y bin\adb.exe dist\RhythmAI\bin\ >nul 2>&1
    echo       adb.exe copied
) else (
    echo       bin\adb.exe not found - USB auto-connect will search PATH
)

echo.
echo ============================================================
echo   Build done:  dist\RhythmAI\RhythmAI.exe
echo.
echo   Distribute the WHOLE dist\RhythmAI folder as a zip.
echo   Do NOT distribute RhythmAI.exe alone.
echo ============================================================
pause

