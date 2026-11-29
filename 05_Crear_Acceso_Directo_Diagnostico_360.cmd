@echo off
set "APPDIR=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%APPDIR%scripts\create_shortcut.ps1" -AppPath "%APPDIR:~0,-1%" -ShortcutName "Diagnostico Ejecutivo 360 de Tienda.lnk" -Url "http://127.0.0.1:8504/?page=Diagnostico+360%%C2%%B0+Tienda"
pause
