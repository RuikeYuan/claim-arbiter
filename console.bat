@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 有本项目虚拟环境 .venv 就用它，避免装进别的 Python 环境
if exist .venv\Scriptsctivate.bat call .venv\Scriptsctivate.bat
rem 演示操作台：浏览器自动打开 http://127.0.0.1:8765 ；关闭本窗口即停止
rem 模型配置读本目录 .env.local；没有也可以在网页右上角临时填 API Key
pip install -q -r requirements.txt
python -m duozhi.console %*
pause
