@echo off
cd /d "%~dp0..\.."
echo Starting chatbot...
python web_server.py --port 5099 --host 127.0.0.1
pause
