@echo off
rem Construit SentinelVision.exe dans sentinel_demo\dist\SentinelVision
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0construire_exe.ps1"
