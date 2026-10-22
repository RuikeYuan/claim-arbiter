@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 演示操作台：浏览器自动打开 http://127.0.0.1:8765 ；关闭本窗口即停止
rem 模型配置读本目录 .env.local；没有也可以在网页右上角临时填 API Key
pip install -q -r requirements.txt
python -m duozhi.console %*
pause
