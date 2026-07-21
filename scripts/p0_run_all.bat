@echo off
REM P0 一键运行: 单图 -> npz+obj -> FBX
REM
REM 用法 (Windows cmd / Git Bash):
REM   scripts\p0_run_all.bat test-data\sample.jpg
REM
REM 前置:
REM   1. ComfyUI 的 venv 已装 sam_3d_body (见 scripts/install_sam3dbody.bat)
REM   2. HF 已 login 且申请了 facebook/sam-3d-body-dinov3 的 access
REM   3. ComfyUI 没在跑 (避免抢 GPU/资源)

setlocal enabledelayedexpansion

if "%~1"=="" (
    echo 用法: %~nx0 ^<input.jpg^>
    exit /b 2
)

set COMFY_VENV=E:\qiuyecomfyui\ComfyUI-aki-v3\venv\Scripts\python.exe
set BLENDER=E:\blender\blender.exe
set IMAGE=%~1
set NAME=%~n1

if not exist "%COMFY_VENV%" (
    echo [FAIL] 找不到 ComfyUI venv: %COMFY_VENV%
    exit /b 3
)
if not exist "%BLENDER%" (
    echo [FAIL] 找不到 Blender: %BLENDER%
    exit /b 3
)
if not exist "%IMAGE%" (
    echo [FAIL] 找不到图片: %IMAGE%
    exit /b 3
)

echo ============================================================
echo  P0 端到端: %IMAGE%
echo ============================================================

echo.
echo [1/2] SAM3DBody 推理 -^> npz + obj
"%COMFY_VENV%" "%~dp0p0_sam3d_single_image.py" -i "%IMAGE%" -o out
if errorlevel 1 (
    echo [FAIL] 推理失败
    exit /b 1
)

echo.
echo [2/2] Blender headless 建 armature -^> FBX
"%BLENDER%" --background --python "%~dp0build_fbx.py" -- ^
    --npz "out\%NAME%\%NAME%.npz" ^
    --out  "out\%NAME%\%NAME%.fbx"
if errorlevel 1 (
    echo [FAIL] FBX 构建失败
    exit /b 1
)

echo.
echo ============================================================
echo  完成: out\%NAME%\%NAME%.fbx
echo  下一步: UE5 导入,见 docs\ue5-import-guide.md
echo ============================================================
endlocal
