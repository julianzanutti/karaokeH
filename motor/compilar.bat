@echo off
rem Compila el motor de sonido (hace falta Visual Studio Build Tools con C++).
setlocal
cd /d "%~dp0"
if exist ..\local.bat call ..\local.bat
set "VC=%VCVARS%"
if not defined VC for /f "delims=" %%i in ('"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -property installationPath') do set "VC=%%i\VC\Auxiliary\Build\vcvars64.bat"
call "%VC%" >nul || exit /b 1
if not exist obj mkdir obj
cl /nologo /std:c++17 /O2 /fp:fast /arch:AVX2 /EHsc /MT /LD /utf-8 /W3 /wd4996 /Foobj\ motor.cpp /Fe:obj\kmotor.dll /link /INCREMENTAL:NO ole32.lib user32.lib advapi32.lib || exit /b 1
copy /y obj\kmotor.dll ..\karaoke\app\bin\kmotor.dll >nul
rc /nologo /fo obj\lanzador.res lanzador.rc || exit /b 1
cl /nologo /std:c++17 /O2 /EHsc /MT /utf-8 /Foobj\ lanzador.cpp /Fe:..\KaraokeH.exe /link /SUBSYSTEM:WINDOWS obj\lanzador.res user32.lib || exit /b 1
echo Listo: kmotor.dll y KaraokeH.exe
