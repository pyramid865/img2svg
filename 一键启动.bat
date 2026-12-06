@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 图片转 SVG · 一键启动

echo ============================================
echo   图片转 SVG 工具 · 一键启动
echo ============================================
echo.

REM --- 第 1 步：检查有没有 Python ---
where python >nul 2>nul
if errorlevel 1 (
    echo [!] 没找到 Python。
    echo     请先安装 Python 3.12（64 位），安装时勾选 "Add Python to PATH"。
    echo     下载地址：https://www.python.org/downloads/release/python-3120/
    echo     装好后重新双击本文件即可。
    echo.
    pause
    exit /b 1
)

python --version

REM --- 第 2 步：建一个独立的小环境（只给这个工具用，不弄乱你的电脑）---
if not exist ".venv" (
    echo.
    echo [1/3] 正在创建独立运行环境，请稍候...
    python -m venv .venv
    if errorlevel 1 (
        echo [!] 创建环境失败。请确认 Python 是 3.12 且安装完整。
        pause
        exit /b 1
    )
) else (
    echo [1/3] 已有运行环境，跳过创建。
)

REM --- 第 3 步：装依赖（第一次要联网下载，之后就不用了）---
echo.
echo [2/3] 正在检查并安装依赖（第一次需要联网，可能要几分钟）...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [!] 官方源装不上，试试国内镜像源...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if errorlevel 1 (
        echo [!] 依赖安装失败。请检查网络连接后重新双击本文件。
        pause
        exit /b 1
    )
)

REM --- 第 4 步：检查界面引擎（tkinter）---
".venv\Scripts\python.exe" -c "import tkinter" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [!] 当前 Python 缺少图形界面组件 tkinter。
    echo     多半是装了精简版 / 微软商店版 Python。
    echo     请到 https://www.python.org/downloads/ 下载官方完整版 3.12，
    echo     安装时勾选 "Add Python to PATH"，装完后重新双击本文件。
    pause
    exit /b 1
)

REM --- 第 5 步：启动程序 ---
echo.
echo [3/3] 启动程序...
echo.
".venv\Scripts\python.exe" main.py %*

if errorlevel 1 (
    echo.
    echo [!] 程序退出时报错。请把上面的错误信息截图反馈。
    pause
)
