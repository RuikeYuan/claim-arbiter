@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 模型配置优先读本目录下的 .env.local（把 duozhi\env.local.example 复制为 .env.local 并填入 key）
if exist .env.local goto run
if "%DUOZHI_LLM_API_KEY%"=="" set /p DUOZHI_LLM_API_KEY=Paste API key: 
if "%DUOZHI_LLM_BASE_URL%"=="" set DUOZHI_LLM_BASE_URL=https://api.deepseek.com
if "%DUOZHI_LLM_MODEL%"=="" set DUOZHI_LLM_MODEL=deepseek-flash
:run
pip install -q -r requirements.txt
python run_samples.py %*
pause
