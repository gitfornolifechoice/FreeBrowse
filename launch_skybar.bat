@echo off
setlocal
set "DIR=%~dp0"
set "PYTHONUTF8=1"
set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_FLASH_ATTENTION=1"
set "OLLAMA_KV_CACHE_TYPE=q8_0"
set "OLLAMA_CONTEXT_LENGTH=65536"
set "OLLAMA_KEEP_ALIVE=15m"

curl -fsS http://127.0.0.1:11434/api/tags >nul 2>&1
if errorlevel 1 (
    start "" /B "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve >nul 2>&1
    timeout /t 2 /nobreak >nul
)

set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%DIR%app.py"
) else (
    start "" pythonw "%DIR%app.py"
)
