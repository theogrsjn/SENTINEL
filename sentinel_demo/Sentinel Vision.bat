@echo off
rem Sentinel Vision : double-clic pour lancer (installe tout au premier lancement)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0lancer.ps1" %*
if errorlevel 1 pause
