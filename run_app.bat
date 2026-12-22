@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe python -m venv .venv || goto :error
.venv\Scripts\python -c "import streamlit, truststore, dotenv" 2>nul || .venv\Scripts\python -m pip install -r requirements.txt || goto :error
.venv\Scripts\python -m streamlit run app.py
goto :eof
:error
echo Setup failed, see the message above.
pause
