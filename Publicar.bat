@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist local.bat call local.bat
echo.
echo  === Publicar una version nueva de KaraokeH ===
echo.
findstr /b "__version__" karaoke\__init__.py
echo.
set /p V= Numero de la version nueva (por ejemplo 3.1.1):
set /p N= Que cambio, en una linea:
python instalador\publicar.py "%V%" "%N%"
pause
