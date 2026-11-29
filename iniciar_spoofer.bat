@echo off
title Simulador GPS iPhone
color 0A

echo ========================================================
echo         INICIANDO SIMULADOR GPS PARA IPHONE
echo ========================================================
echo.

python gps_spoofer.py
if %errorlevel% neq 0 (
    echo.
    echo Probando con lanzador py...
    py gps_spoofer.py
)

pause
