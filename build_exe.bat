@echo off
rem Build dist\overmax_obs_bridge.exe with PyInstaller (installed into build\venv, not the system Python)
rem The OCR packages (requirements-ocr.txt) are bundled too, so the exe can read the result screen.
rem rapidocr-onnxruntime supports Python 3.8 - 3.12 only, so one of those is preferred for build\venv.
rem With Python 3.12, the package versions are fixed by constraints-build.txt.
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul
if %errorlevel%==0 (
  for %%V in (3.12 3.11 3.10 3.9 3.8) do (
    if not defined PY (
      py -%%V -c "" >nul 2>nul && set "PY=py -%%V"
    )
  )
  if not defined PY set "PY=py -3"
) else (
  set "PY=python"
)

if not exist build\venv\Scripts\python.exe (
  echo [1/4] Creating build venv with %PY%...
  %PY% -m venv build\venv || goto :error
)
echo [2/4] Installing PyInstaller...
build\venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -c constraints-build.txt pyinstaller || goto :error

echo [3/4] Installing OCR packages (first time: about 300 MB)...
set "OCR_OPTS="
build\venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -c constraints-build.txt -r requirements-ocr.txt
build\venv\Scripts\python.exe -c "import mss, PIL, numpy, rapidocr_onnxruntime" >nul 2>nul
if errorlevel 1 (
  echo.
  echo WARNING: The OCR packages could not be installed, so the exe is built without OCR.
  echo          Play records will only have the columns that Overmax provides.
  echo          rapidocr-onnxruntime needs Python 3.8 - 3.12. Install one of them,
  echo          delete the build\venv folder and run this again.
  echo.
) else (
  rem The OCR models and config files are data files inside the package
  set "OCR_OPTS=--collect-all rapidocr_onnxruntime"
)
rem The FFmpeg DLL (LGPL) in opencv-python is only for video files, so it is not bundled
del /q build\venv\Lib\site-packages\cv2\opencv_videoio_ffmpeg*.dll >nul 2>nul

echo [4/4] Building exe...
build\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --console ^
  --name overmax_obs_bridge ^
  --distpath "%~dp0dist" --workpath "%~dp0build\pyinstaller" --specpath "%~dp0build" ^
  --add-data "%~dp0web;web" ^
  --add-data "%~dp0song_titles.json;." ^
  %OCR_OPTS% ^
  "%~dp0overmax_obs_bridge.py" || goto :error
rem License texts of the bundled packages. Distribute this file together with the exe
build\venv\Scripts\python.exe tools\collect_licenses.py dist\LICENSES.txt || goto :error

echo.
echo Done: dist\overmax_obs_bridge.exe, dist\LICENSES.txt
if defined OCR_OPTS (echo OCR: included) else (echo OCR: NOT included - see the warning above)
pause
exit /b 0

:error
echo.
echo Build failed.
pause
exit /b 1
