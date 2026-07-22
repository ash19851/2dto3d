"""
迁移到新机后的重建 + 验证脚本

本机环境打包时假设的"标准路径" (这台机):
  项目:     D:/glmcodepro/2d转3d/
  torch env: C:/Users/<user>/miniconda3/envs/torch/python.exe
  4DHumans:  C:/Users/<user>/.cache/4DHumans/
  torch hub: C:/Users/<user>/.cache/torch/hub/
  ComfyUI:   E:/qiuyecomfyui/ComfyUI-aki-v3/venv/

新机器上, 如果用户名/盘符不同, 需要调整这些路径。
本脚本会:
  1. 自动检测当前用户路径
  2. 检查所有依赖是否就位
  3. 跑一遍 import + 加载测试, 验证环境可用
  4. 报告需要修的地方

用法 (新机器上):
    python scripts/restore_after_migration.py
    python scripts/restore_after_migration.py --check    # 只检查不报修复建议
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def _ok(msg):
    print(f"  [ OK ] {msg}")


def _warn(msg):
    print(f"  [WARN] {msg}")


def _fail(msg):
    print(f"  [FAIL] {msg}")


def check_paths():
    """检查所有路径是否就位。"""
    print("\n[1/4] 路径检查")
    user = Path.home()
    project_root = Path(__file__).resolve().parent.parent

    checks = [
        ("项目根目录", project_root, True),
        ("scripts/", project_root / "scripts", True),
        ("docs/", project_root / "docs", True),
        ("vendor/sam-3d-body/", project_root / "vendor" / "sam-3d-body", True),
        ("vendor/4D-Humans/", project_root / "vendor" / "4D-Humans", True),
        ("checkpoints/sam-3d-body-dinov3/", project_root / "checkpoints" / "sam-3d-body-dinov3", True),
        ("yolov8x.pt", project_root / "yolov8x.pt", True),
        ("HMR2 cache", user / ".cache" / "4DHumans", True),
        ("HMR2 ckpt", user / ".cache" / "4DHumans" / "logs" / "train" / "multiruns" / "hmr2" / "0" / "checkpoints" / "epoch=35-step=1000000.ckpt", True),
        ("SMPL_NEUTRAL.pkl", user / ".cache" / "4DHumans" / "data" / "smpl" / "SMPL_NEUTRAL.pkl", True),
        ("torch hub cache (DINOv3)", user / ".cache" / "torch" / "hub", False),
    ]
    missing = []
    for name, p, required in checks:
        if p.exists():
            _ok(f"{name}: {p}")
        elif required:
            _fail(f"{name}: 不存在 {p}")
            missing.append((name, p))
        else:
            _warn(f"{name}: 不存在 {p} (可选)")
    return missing


def find_torch_python():
    """找 torch conda env 的 python.exe。"""
    print("\n[2/4] Python 环境 (torch conda env)")
    candidates = [
        Path.home() / "miniconda3" / "envs" / "torch" / "Scripts" / "python.exe",
        Path.home() / "miniconda3" / "envs" / "torch" / "python.exe",  # Windows 有时这样
        Path("C:/ProgramData/miniconda3/envs/torch/python.exe"),
        Path("C:/ProgramData/miniconda3/envs/torch/Scripts/python.exe"),
    ]
    for c in candidates:
        if c.exists():
            _ok(f"找到: {c}")
            return c
    _fail("未找到 torch conda env (期望 ~/miniconda3/envs/torch/)")
    _warn("提示: 检查 conda env list 看实际名字; 或在新机用 conda create -n torch python=3.11")
    return None


def check_torch_env(python_path: Path | None):
    """在 torch env 里跑 import 测试。"""
    print("\n[3/4] torch env 内容验证")
    if not python_path:
        _warn("跳过 (上一步没找到 python)")
        return False
    project_root = Path(__file__).resolve().parent.parent
    hmr2_root = project_root / "vendor" / "4D-Humans"
    test_script = f"""
import sys
print('Python:', sys.version.split()[0])
sys.path.insert(0, r'{hmr2_root}')
import warnings; warnings.filterwarnings('ignore')

mods = [
    ('torch', None),
    ('numpy', None),
    ('cv2', None),
    ('smplx', None),
    ('timm', None),
    ('einops', None),
    ('yacs', None),
    ('pytorch_lightning', None),
    ('pyrender', None),
    ('trimesh', None),
    ('omegaconf', None),
    ('chumpy', None),
    ('webdataset', None),
    ('ultralytics', 'YOLO'),
]
missing = []
for name, attr in mods:
    try:
        m = __import__(name)
        if attr:
            getattr(m, attr)
        print(f'  [ OK ] {{name}}')
    except Exception as e:
        print(f'  [FAIL] {{name}}: {{e}}')
        missing.append(name)

# HMR2 import
try:
    from hmr2.models import load_hmr2, DEFAULT_CHECKPOINT
    print('  [ OK ] hmr2 (4D-Humans)')
except Exception as e:
    print(f'  [FAIL] hmr2: {{e}}')
    missing.append('hmr2')

# SAM3DBody (P0 用的,在 ComfyUI venv 不在 torch env,这里预期失败)
# torch.cuda
try:
    import torch
    print(f'  torch CUDA: {{torch.cuda.is_available()}} | {{torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"no-gpu\"}}')
except Exception as e:
    print(f'  [WARN] torch.cuda 检查失败: {{e}}')

if missing:
    print(f'\\n缺失 {{len(missing)}} 个: {{missing}}')
    sys.exit(1)
print('\\n[OK] 所有依赖 import 成功')
"""
    try:
        result = subprocess.run(
            [str(python_path), "-c", test_script],
            capture_output=True,
            text=True,
            timeout=60,
        )
        print(result.stdout)
        if result.stderr:
            # 过滤 warning
            for line in result.stderr.splitlines():
                if "Warning" not in line and "warn" not in line.lower():
                    print(f"  stderr: {line}")
        return result.returncode == 0
    except Exception as e:
        _fail(f"subprocess 执行失败: {e}")
        return False


def check_comfyui_venv():
    """检查 ComfyUI venv (P0 SAM3DBody 用)。"""
    print("\n[4/4] ComfyUI venv (P0 SAM3DBody 用)")
    candidates = [
        Path("E:/qiuyecomfyui/ComfyUI-aki-v3/venv/Scripts/python.exe"),
        Path("C:/qiuyecomfyui/ComfyUI-aki-v3/venv/Scripts/python.exe"),
        Path("D:/qiuyecomfyui/ComfyUI-aki-v3/venv/Scripts/python.exe"),
    ]
    comfy = next((c for c in candidates if c.exists()), None)
    if not comfy:
        _warn("未找到 ComfyUI venv (P0 SAM3DBody 跑不了, P1 不受影响)")
        _warn("提示: 从秋叶整合包重装 ComfyUI, 或在新机搭建独立 venv 装 sam_3d_body")
        return False
    _ok(f"找到: {comfy}")
    # 简单验证 torch + CUDA
    try:
        r = subprocess.run(
            [str(comfy), "-c", "import torch; print(torch.__version__, torch.cuda.is_available())"],
            capture_output=True, text=True, timeout=30,
        )
        print(f"  {r.stdout.strip()}")
        return True
    except Exception as e:
        _warn(f"验证失败: {e}")
        return False


def print_migration_notes():
    """打印迁移注意事项。"""
    print("\n" + "=" * 60)
    print("迁移注意事项 (路径 / 配置)")
    print("=" * 60)
    print("""
新机器上这些路径假设了"用户名"和"盘符", 如果不同要改:

1. 项目根目录: D:/glmcodepro/2d转3d/
   - 脚本里硬编码的相对路径 ./vendor ./checkpoints 等都从这里算
   - 移到别的盘/目录, 跑脚本时 cd 到项目根即可

2. torch conda env: ~/miniconda3/envs/torch/
   - 这是 conda 环境, 新机如果用户名不同, ~/miniconda3 仍指向新用户目录
   - 但 miniconda3 安装路径可能不同 (C:/Users/X/miniconda3 vs C:/ProgramData/miniconda3)
   - 跑脚本前先 conda env list 确认 env 名是 'torch'

3. 4DHumans cache: ~/.cache/4DHumans/
   - Path.home() 在新机会指向新用户目录, 通常自动对上
   - 但 Windows 的 .cache 目录可能要先创建

4. PYTHONPATH:
   - 跑 P1 脚本要加: PYTHONPATH=vendor/4D-Humans
   - 跑 P0 脚本要加: PYTHONPATH=vendor/sam-3d-body
   - 推荐把 PYTHONPATH 设到环境变量, 或写进 .env

5. ComfyUI venv: E:/qiuyecomfyui/ComfyUI-aki-v3/venv/
   - 这路径完全硬编码, 新机要改 scripts/p0_*.py 里的 PYTHON 变量
""")


def main():
    ap = argparse.ArgumentParser(description="迁移后环境验证")
    ap.add_argument("--check", action="store_true", help="只检查,不打印迁移注意事项")
    args = ap.parse_args()

    print("=" * 60)
    print("  2D→3D 项目迁移验证")
    print("=" * 60)

    missing_paths = check_paths()
    python_path = find_torch_python()
    torch_ok = check_torch_env(python_path)
    comfy_ok = check_comfyui_venv()

    if not args.check:
        print_migration_notes()

    print("\n" + "=" * 60)
    print("总结")
    print("=" * 60)
    if missing_paths:
        print(f"❌ 缺失路径: {len(missing_paths)} 个")
        for n, p in missing_paths:
            print(f"   - {n}: {p}")
    else:
        print("✅ 所有路径就位")
    if torch_ok:
        print("✅ torch env import 通过")
    else:
        print("❌ torch env 有问题")
    if comfy_ok:
        print("✅ ComfyUI venv 可用 (P0 可跑)")
    else:
        print("⚠️  ComfyUI venv 不可用 (P0 跑不了, P1 不受影响)")
    return 0 if (not missing_paths and torch_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
