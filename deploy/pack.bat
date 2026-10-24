@echo off
chcp 65001 >nul
cd /d "%~dp0.."
rem 把当前已提交的代码（含样例集）打成部署包 dist\claim-arbiter.tar.gz，上传到云服务器后运行 deploy/install.sh
rem 不含 .env.local、runs、cache、.venv；未提交的改动不会打进包里
git diff --quiet HEAD -- || echo 注意：有未提交的改动，部署包里只有最近一次提交的内容
if not exist dist mkdir dist
git archive --format=tar.gz -o dist\claim-arbiter.tar.gz HEAD
if errorlevel 1 (echo 打包失败 & pause & exit /b 1)
echo.
echo 已生成 dist\claim-arbiter.tar.gz
echo.
echo 上传并安装（把 1.2.3.4 换成服务器公网 IP）：
echo   scp dist\claim-arbiter.tar.gz root@1.2.3.4:/root/
echo   ssh root@1.2.3.4
echo   mkdir -p /opt/claim-arbiter ^&^& tar xzf /root/claim-arbiter.tar.gz -C /opt/claim-arbiter ^&^& cd /opt/claim-arbiter ^&^& bash deploy/install.sh
pause
