@echo off
REM One-time setup so Silva can hear you and help you code without internet.
REM Double-click this file. It needs internet only this one time.
cd /d "%~dp0"
echo.
echo [1/2] Installing offline speech recognition (faster-whisper)...
python -m pip install --upgrade faster-whisper
echo.
echo [2/2] Downloading the coding models (a light one, and a bigger one)...
where ollama >nul 2>&1
if %errorlevel%==0 (
    ollama pull qwen2.5-coder:3b
    ollama pull qwen2.5-coder:7b
) else (
    echo Ollama is not installed yet. Get it from https://ollama.com/download
    echo then double-click this file again.
)
echo.
echo Done. Restart Silva to use the new features.
pause
