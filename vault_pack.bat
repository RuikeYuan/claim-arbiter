@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
rem 把 ..\data（样例集/测试集）和 .env.local（API Key）加密打包到 secrets\vault.zip 并推送到私有仓库
rem 密码只在你脑子里：两台电脑用同一个密码，忘了就解不开
pip install -q pyzipper
python tools\vault.py pack
if errorlevel 1 (pause & exit /b 1)
git add secrets\vault.zip
git commit -m "更新加密数据包" -- secrets\vault.zip
git pull --rebase --autostash
git push
echo 完成
pause
