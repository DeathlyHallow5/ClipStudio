@echo off
setlocal
cd /d "%~dp0"
if not exist "app.py" goto extract
if not exist "requirements.txt" goto extract
rem A .venv copied from another computer points to a Python that is not here.
if exist ".venv\Scripts\python.exe" (
 ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
 if errorlevel 1 (
  echo The .venv folder does not work on this computer. Recreating it...
  rmdir /s /q ".venv"
 )
)
if exist ".venv\Scripts\python.exe" goto venv_ready
rem Use the first installed supported Python: 3.11, then 3.12, then 3.13.
set "PYVER="
for %%v in (3.11 3.12 3.13) do (
 if not defined PYVER (
  py -%%v -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PYVER=%%v"
 )
)
if not defined PYVER (
 echo Install Python 3.11, 3.12 or 3.13 x64 with Python Launcher from python.org and retry.
 pause
 exit /b 1
)
echo Creating .venv with Python %PYVER%...
py -%PYVER% -m venv .venv
if errorlevel 1 goto fail
:venv_ready
where ffmpeg >nul 2>nul
if errorlevel 1 (
 winget install --id Gyan.FFmpeg -e
 echo Reopen Start.cmd after FFmpeg installation. If needed restart Windows.
 pause
 exit /b 1
)
where ffprobe >nul 2>nul || goto fail
if not exist ".venv\ready-qt3" (
 ".venv\Scripts\python.exe" -m pip install -r requirements.txt
 if errorlevel 1 goto fail
 echo OK>".venv\ready-qt3"
)
rem CUDA libraries for Whisper on the graphics card, only with an NVIDIA driver.
where nvidia-smi >nul 2>nul
if not errorlevel 1 if not exist ".venv\ready-gpu1" (
 echo NVIDIA graphics card found. Installing CUDA libraries for speech recognition...
 ".venv\Scripts\python.exe" -m pip install -r requirements-gpu.txt
 if errorlevel 1 (
  echo CUDA libraries were not installed. Speech recognition will use the CPU.
 ) else (
  echo OK>".venv\ready-gpu1"
 )
)
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Setup or startup failed. See the message above.
pause
exit /b 1

:extract
echo Extract ALL files from the ZIP archive first, then run Start.cmd again.
pause
exit /b 1
