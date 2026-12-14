@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Actualizando yt-dlp (cuando YouTube cambia algo y dejan de bajar los videos)...
where uv >nul 2>nul
if %errorlevel%==0 (
  uv pip install --python .venv\Scripts\python.exe -U "yt-dlp[default]"
) else (
  ".venv\Scripts\python.exe" -m pip install -U "yt-dlp[default]"
)
pause
