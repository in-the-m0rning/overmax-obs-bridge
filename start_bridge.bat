@echo off
rem Overmax -> OBS bridge launcher
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 overmax_obs_bridge.py %*
) else (
  python overmax_obs_bridge.py %*
)
pause
