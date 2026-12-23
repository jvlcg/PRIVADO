@echo off
rem Mede os modelos pequenos NESTE computador, sem instalar nada (dois cliques neste arquivo).
rem Serve para ligar o SSD num PC emprestado e saber o que roda nele. O resultado fica no SSD.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\medir-este-pc.ps1"
echo.
pause
