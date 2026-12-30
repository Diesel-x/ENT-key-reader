@echo off
chcp 65001 >nul
title ENT Key Reader — Windows Receiver
python "%~dp0receiver.py" --port 8765
pause
