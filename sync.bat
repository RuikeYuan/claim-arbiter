@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/3] 拉取云端更新...
git pull --rebase --autostash
if errorlevel 1 (echo 拉取出现冲突，请截图发给 Claude & pause & exit /b 1)
echo [2/3] 提交本地改动...
git add -A
git diff --cached --quiet || git commit -m "本地修改 %date% %time%"
echo [3/3] 推送到 GitHub...
git push
if errorlevel 1 (echo 推送失败，请截图发给 Claude & pause & exit /b 1)
echo 同步完成
pause
