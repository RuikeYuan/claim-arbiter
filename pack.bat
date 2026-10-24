@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 有本项目虚拟环境 .venv 就用它，避免装进别的 Python 环境
if exist .venv\Scriptsctivate.bat call .venv\Scriptsctivate.bat
python pack_latest.py %*
pause
