@echo off
rem Build dist\overmax_obs_bridge.exe with PyInstaller (installed into build\venv, not the system Python)
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")

if not exist build\venv\Scripts\python.exe (
  echo [1/3] Creating build venv...
  %PY% -m venv build\venv || goto :error
)
echo [2/3] Installing PyInstaller...
build\venv\Scripts\python.exe -m pip install --disable-pip-version-check -q pyinstaller || goto :error

echo [3/3] Building exe...
build\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --console ^
  --name overmax_obs_bridge ^
  --distpath "%~dp0dist" --workpath "%~dp0build\pyinstaller" --specpath "%~dp0build" ^
  --add-data "%~dp0overlay.html;." ^
  --add-data "%~dp0panel.html;." ^
  --add-data "%~dp0colors.css;." ^
  "%~dp0overmax_obs_bridge.py" || goto :error

echo.
echo Done: dist\overmax_obs_bridge.exe
pause
exit /b 0

:error
echo.
echo Build failed.
pause
exit /b 1
