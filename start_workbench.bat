@echo off
title AegisCard Fraud Detection Workbench
cd /d "%~dp0"
echo Starting AegisCard Python ML + SQLite3 server on http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000/
python server.py --host 127.0.0.1 --port 8000
pause
