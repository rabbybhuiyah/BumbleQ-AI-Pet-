@echo off
rem Keeps the Raspberry Pi connected to Bumble Q. Start Bumble Q opens this by itself; closing it cuts the link.
rem Whenever the Pi is switched on, or comes back, it is connected again within about 20 seconds.
rem The Pi is admin@rabbybhn, unless edge\.env says otherwise: BUMBLE_PI=user@address (BUMBLE_PI=off for no Pi).
setlocal
if "%BUMBLE_PI%"=="" set BUMBLE_PI=admin@rabbybhn
if /i "%BUMBLE_PI%"=="off" exit /b 0
:again
ssh -N -T -o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -L 127.0.0.1:8501:127.0.0.1:8501 -R 3000:127.0.0.1:3000 -R 8090:127.0.0.1:8090 -R 8091:127.0.0.1:8091 %BUMBLE_PI% > "%~dp0edge\pi-link.log" 2>&1
ping -n 11 127.0.0.1 >nul
goto again
