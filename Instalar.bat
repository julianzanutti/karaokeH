@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo.
echo  === KaraokeH: instalacion ===
echo  Esto baja unos 4 GB (PyTorch y librerias). Los modelos de IA se bajan la primera vez que se usan.
echo.

where uv >nul 2>nul
if %errorlevel%==0 (set "UV=uv") else (
  echo  Instalando uv, el gestor de paquetes de Python...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex" || goto :error
  set "UV=%USERPROFILE%\.local\bin\uv.exe"
)

if not exist ".venv\Scripts\python.exe" (
  "%UV%" venv .venv --python 3.12 || goto :error
)

where nvidia-smi >nul 2>nul
if %errorlevel%==0 (
  echo  Placa NVIDIA encontrada: PyTorch con CUDA.
  "%UV%" pip install --python .venv\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cu128 || goto :error
) else (
  echo  Sin placa NVIDIA: PyTorch para CPU ^(la separacion va a ser lenta^).
  "%UV%" pip install --python .venv\Scripts\python.exe torch || goto :error
)
"%UV%" pip install --python .venv\Scripts\python.exe -r requirements.txt || goto :error

echo.
echo  Listo. Abri KaraokeH.exe
pause
exit /b 0

:error
echo.
echo  Algo fallo durante la instalacion. Revisa el mensaje de arriba.
pause
exit /b 1
