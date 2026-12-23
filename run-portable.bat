@echo off
rem run-portable (Windows): a double-click. This stick's Python is unpacked into a
rem temporary folder, removed when OASIS stops: nothing stays on the computer. The
rem logic is src\oasis\cli\portable.py.
setlocal
set "HERE=%~dp0"
set "TARGET=x86_64-pc-windows-msvc"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "TARGET=aarch64-pc-windows-msvc"
rem A folder an earlier run left (the window closed mid-way): removed first.
for /d %%d in ("%TEMP%\oasis-portable-*") do rmdir /s /q "%%d" 2>nul
set "PY=%TEMP%\oasis-portable-%RANDOM%%RANDOM%"
mkdir "%PY%" || goto fail
echo Unpacking Python for this computer...
tar -xzf "%HERE%bundle\python\%TARGET%.tar.gz" -C "%PY%" || goto fail
"%PY%\python\python.exe" "%HERE%src\oasis\cli\portable.py"
rmdir /s /q "%PY%"
endlocal
exit /b 0
:fail
echo OASIS portable could not start.
if exist "%PY%" rmdir /s /q "%PY%"
pause
exit /b 1
