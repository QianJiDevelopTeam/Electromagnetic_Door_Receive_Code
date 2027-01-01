@echo off
setlocal
pushd "%~dp0"
if defined CC goto compile
set "CC=gcc"
if exist "%TEMP%\rx251_zig\ziglang\zig.exe" set CC="%TEMP%\rx251_zig\ziglang\zig.exe" cc
:compile
%CC% -DHOST -std=c99 -Wall -Wextra -Werror -O2 -s dsp.c serial.c host.c -lm -o ReceiverPC.exe
if errorlevel 1 goto failed
ReceiverPC.exe --test
if errorlevel 1 goto failed
popd
exit /b 0
:failed
popd
exit /b 1
