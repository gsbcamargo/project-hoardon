@echo off
setlocal
if not defined MSYS2_ROOT set "MSYS2_ROOT=C:\msys64"
echo This installs MSYS2 if needed, updates its packages, and installs the Project Hoardon dependencies.
echo MSYS2 location: %MSYS2_ROOT%
echo Close any running MSYS2 terminals before continuing.
pause
if exist "%MSYS2_ROOT%\usr\bin\bash.exe" goto packages
winget install --exact --id MSYS2.MSYS2 --source winget --architecture x64
if not exist "%MSYS2_ROOT%\usr\bin\bash.exe" goto failed

:packages
set "MSYSTEM=UCRT64"
set "SHELL_EXE=%MSYS2_ROOT%\usr\bin\bash.exe"
rem Core runtime updates can require a second shell.
"%SHELL_EXE%" -lc "pacman -Syu --noconfirm"
"%SHELL_EXE%" -lc "pacman -Syu --noconfirm"
if errorlevel 1 goto failed
"%SHELL_EXE%" -lc "pacman -S --needed --noconfirm mingw-w64-ucrt-x86_64-gtk3 mingw-w64-ucrt-x86_64-python mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-python-cairo mingw-w64-ucrt-x86_64-python-pillow"
if errorlevel 1 goto failed
echo Setup complete. Open "Start Project Hoardon.cmd" to launch Project Hoardon.
pause
exit /b 0

:failed
echo Setup could not finish. See the MSYS2 instructions in README.md.
pause
exit /b 1
