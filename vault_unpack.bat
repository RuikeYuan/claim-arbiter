@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 拉取最新代码和加密数据包，输入密码后解到 ..\data 和 .env.local（同名文件会被覆盖）
git pull --rebase --autostash
pip install -q pyzipper
python tools\vault.py unpack
pause
