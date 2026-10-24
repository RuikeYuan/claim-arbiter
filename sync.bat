@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/3] 拉取云端更新...
git pull --rebase --autostash
if errorlevel 1 (echo 拉取出现冲突，请截图发给 Claude & pause & exit /b 1)
for /f %%i in ('git status --porcelain') do goto changes
echo 本地没有改动，已与云端同步
pause & exit /b 0
:changes
echo.
echo [2/3] 本地改动如下（?? 为新文件）：
git status --short
echo.
set "MSG="
set /p MSG=确认提交并推送以上全部改动？输入提交说明后回车（直接回车则取消）：
if not defined MSG (echo 已取消，未提交任何改动 & pause & exit /b 0)
git add -A
git commit -m "%MSG%"
echo [3/3] 推送到 GitHub...
git push
if errorlevel 1 (echo 推送失败，请截图发给 Claude & pause & exit /b 1)
echo 同步完成
pause