@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\TalkBiseo\TalkBiseo.exe" (
  start "" "dist\TalkBiseo\TalkBiseo.exe" --open
) else (
  start "" pythonw run.py --open
)
