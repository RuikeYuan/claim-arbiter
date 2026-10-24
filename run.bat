@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 有本项目虚拟环境 .venv 就用它，避免装进别的 Python 环境
if exist .venv\Scriptsctivate.bat call .venv\Scriptsctivate.bat
rem 模型配置优先读本目录下的 .env.local（把 duozhi\env.local.example 复制为 .env.local 并填入 key）
if exist .env.local goto run
if "%DUOZHI_LLM_API_KEY%"=="" set /p DUOZHI_LLM_API_KEY=Paste API key: 
if "%DUOZHI_LLM_BASE_URL%"=="" set DUOZHI_LLM_BASE_URL=https://api.deepseek.com
if "%DUOZHI_LLM_MODEL%"=="" set DUOZHI_LLM_MODEL=deepseek-flash
:run
pip install -q -r requirements.txt
python run_samples.py %*
pause
