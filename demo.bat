@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 有本项目虚拟环境 .venv 就用它，避免装进别的 Python 环境
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
rem 闭门路演离线演示：回放本地预置结果，不调用大模型、不联网
rem 浏览器自动打开 http://127.0.0.1:8789 ；关闭本窗口即停止
python -m duozhi.demo %*
pause
