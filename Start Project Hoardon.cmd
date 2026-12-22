@echo off
setlocal
set "RUNTIME=%~dp0runtime"
if exist "%RUNTIME%\bin\python.exe" goto launch
if not defined MSYS2_ROOT set "MSYS2_ROOT=C:\msys64"
set "RUNTIME=%MSYS2_ROOT%\ucrt64"
if exist "%RUNTIME%\bin\python.exe" goto launch
echo Please run "Setup Windows.cmd" first.
pause
exit /b 1

:launch
set "PATH=%RUNTIME%\bin;%PATH%"
set "PYGI_DLL_PATH=%RUNTIME%\bin"
set "GI_TYPELIB_PATH=%RUNTIME%\lib\girepository-1.0"
set "XDG_DATA_DIRS=%RUNTIME%\share"
set "GSETTINGS_SCHEMA_DIR=%RUNTIME%\share\glib-2.0\schemas"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "GDK_WIN32_LAYERED=1"
"%RUNTIME%\bin\python.exe" -B "%~dp0desktop.py" %*
if not errorlevel 1 exit /b 0
echo Project Hoardon startup failed. Check the message above and the setup instructions in README.md.
pause
exit /b 1
