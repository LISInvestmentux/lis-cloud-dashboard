@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo.
echo ========================================
echo   LIS 本機 - 雲端 資料同步
echo ========================================
echo.
echo 把持股 / 波段分數 / 勝率庫 等推到 Secret Gist,
echo Streamlit Cloud 那邊就會看到最新資料。
echo.
echo   [1] 同步核心（買賣完跑這個）
echo   [2] 全部同步（核心 + 延伸）
echo   [3] 只看狀態，不推
echo   [4] 第一次設定（建立 Gist）
echo.
set /p pick=選哪個（直接 Enter = 1）: 
if "%pick%"=="" set pick=1
echo.
if "%pick%"=="1" .venv\Scripts\python.exe sync_to_gist.py
if "%pick%"=="2" .venv\Scripts\python.exe sync_to_gist.py --all
if "%pick%"=="3" .venv\Scripts\python.exe sync_to_gist.py --status
if "%pick%"=="4" .venv\Scripts\python.exe sync_to_gist.py --init
echo.
pause
