@echo off
rem Sentinel Vision avec la console ouverte (pour voir les messages en cas de probleme)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0lancer.ps1" -Console %*
pause
