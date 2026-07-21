@echo off
REM 把 sam_3d_body 装到 ComfyUI 的 venv (一次性)
REM
REM 前置:
REM   - ComfyUI 没在跑 (避免冲突)
REM   - 已 huggingface-cli login 且在 HF 上申请了
REM     https://huggingface.co/facebook/sam-3d-body-dinov3 的 access
REM
REM 装完会占约 200MB 磁盘 + 840MB 权重 (HF cache)

setlocal

set COMFY_VENV=E:\qiuyecomfyui\ComfyUI-aki-v3\venv\Scripts\python.exe
set SAM3D_REPO=https://github.com/facebookresearch/sam-3d-body.git
set CLONE_DIR=%~dp0..\vendor\sam-3d-body

if not exist "%COMFY_VENV%" (
    echo [FAIL] 找不到 ComfyUI venv: %COMFY_VENV%
    exit /b 3
)

echo [1/3] clone sam-3d-body
if not exist "%CLONE_DIR%" (
    git clone --depth 1 "%SAM3D_REPO%" "%CLONE_DIR%"
) else (
    echo 已存在,跳过 clone: %CLONE_DIR%
)

echo.
echo [2/3] pip install -e (装到 ComfyUI venv)
"%COMFY_VENV%" -m pip install -e "%CLONE_DIR%"

echo.
echo [3/3] 预下载 HF 权重 (需要已 login)
"%COMFY_VENV%" -m huggingface_hub.commands.huggingface_cli ^
    download facebook/sam-3d-body-dinov3 ^
    --local-dir "%~dp0..\checkpoints\sam-3d-body-dinov3"

echo.
echo 完成。可以跑:
echo   scripts\p0_run_all.bat test-data\sample.jpg
endlocal
