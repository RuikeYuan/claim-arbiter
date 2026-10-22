@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
pip install -q trafilatura requests
for %%f in (tools\practice_topics\*.json) do python tools\build_practice_topic.py "%%f" "..\data\练习集-自建"
echo.
echo 下载完成，结果在 ..\data\练习集-自建\
pause
