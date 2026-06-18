@echo off
chcp 65001 > nul
echo ========================================
echo        欢迎使用 SlideCart PPT商城
echo ========================================
echo.
echo 正在启动后台服务，请勿关闭此窗口...
echo 浏览器即将自动打开。
echo.
cd /d "%~dp0"
python run_server.py
pause
