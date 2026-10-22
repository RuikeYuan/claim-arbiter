@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 用 Google Gemini 跑样例集（除评测外所有智能体都换成 Gemini）。Key 只在本窗口内有效，不写入文件。
rem 用法：双击，或 gemini.bat --only 刘翔
if "%GEMINI_API_KEY%"=="" set /p GEMINI_API_KEY=Paste Gemini API key: 
if "%GEMINI_MODEL%"=="" set GEMINI_MODEL=gemini-flash-latest
set DUOZHI_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_LLM_MODEL=%GEMINI_MODEL%
set DUOZHI_LLM_API_KEY=%GEMINI_API_KEY%
set DUOZHI_LLM_EXTRA={}
set DUOZHI_LLM_CONCURRENCY=4
set DUOZHI_PARSE_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_PARSE_MODEL=%GEMINI_MODEL%
set DUOZHI_PARSE_API_KEY=%GEMINI_API_KEY%
set DUOZHI_PARSE_EXTRA={}
set DUOZHI_SCREEN_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_SCREEN_MODEL=%GEMINI_MODEL%
set DUOZHI_SCREEN_API_KEY=%GEMINI_API_KEY%
set DUOZHI_SCREEN_EXTRA={}
set DUOZHI_EXTRACT_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_EXTRACT_MODEL=%GEMINI_MODEL%
set DUOZHI_EXTRACT_API_KEY=%GEMINI_API_KEY%
set DUOZHI_EXTRACT_EXTRA={}
set DUOZHI_ADVOCATE_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_ADVOCATE_MODEL=%GEMINI_MODEL%
set DUOZHI_ADVOCATE_API_KEY=%GEMINI_API_KEY%
set DUOZHI_ADVOCATE_EXTRA={}
set DUOZHI_CHECKER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_CHECKER_MODEL=%GEMINI_MODEL%
set DUOZHI_CHECKER_API_KEY=%GEMINI_API_KEY%
set DUOZHI_CHECKER_EXTRA={}
set DUOZHI_ARBITER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_ARBITER_MODEL=%GEMINI_MODEL%
set DUOZHI_ARBITER_API_KEY=%GEMINI_API_KEY%
set DUOZHI_ARBITER_EXTRA={}
set DUOZHI_SELECTOR_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_SELECTOR_MODEL=%GEMINI_MODEL%
set DUOZHI_SELECTOR_API_KEY=%GEMINI_API_KEY%
set DUOZHI_SELECTOR_EXTRA={}
set DUOZHI_RANKER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_RANKER_MODEL=%GEMINI_MODEL%
set DUOZHI_RANKER_API_KEY=%GEMINI_API_KEY%
set DUOZHI_RANKER_EXTRA={}
set DUOZHI_REVIEWER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
set DUOZHI_REVIEWER_MODEL=%GEMINI_MODEL%
set DUOZHI_REVIEWER_API_KEY=%GEMINI_API_KEY%
set DUOZHI_REVIEWER_EXTRA={}
pip install -q -r requirements.txt
python run_samples.py %*
pause
