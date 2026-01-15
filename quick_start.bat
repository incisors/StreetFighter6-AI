@echo off
chcp 65001 >nul
echo ╔════════════════════════════════════════════════════════════╗
echo ║   Street Fighter 6 Option-based RL Training System        ║
echo ╚════════════════════════════════════════════════════════════╝
echo.
echo 请选择运行模式:
echo.
echo [1] 开始训练 (1000 episodes)
echo [2] 开始训练 (快速测试, 50 episodes)
echo [3] 评估模型
echo [4] 测试环境
echo [5] 退出
echo.
set /p choice="请输入选项 (1-5): "

if "%choice%"=="1" (
    echo.
    echo ========================================
    echo 开始完整训练...
    echo ========================================
    python train.py --mode train --episodes 1000 --max-steps 1800 --update-freq 10 --save-freq 100
    goto end
)

if "%choice%"=="2" (
    echo.
    echo ========================================
    echo 开始快速测试训练...
    echo ========================================
    python train.py --mode train --episodes 50 --max-steps 600 --update-freq 5 --save-freq 10
    goto end
)

if "%choice%"=="3" (
    echo.
    echo ========================================
    echo 评估模型...
    echo ========================================
    python train.py --mode eval --eval-model models/model_final.pth --eval-episodes 10
    goto end
)

if "%choice%"=="4" (
    echo.
    echo ========================================
    echo 测试环境...
    echo ========================================
    python rl_environment.py
    goto end
)

if "%choice%"=="5" (
    echo.
    echo 再见！
    goto end
)

echo.
echo 无效选项，请重新运行脚本。
echo.

:end
pause
