"""
环境自检脚本
对照调研报告 §10.2 的环境要求：Python 3.10+ / CUDA GPU / Blender 4.x / UE5.3+

用法：
    python scripts/check_env.py

退出码：0 = 全部 OK；非 0 = 有阻断项（见输出 [FAIL]）
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Windows 注册表查询（可选，仅 Windows）
_is_windows = sys.platform.startswith("win")


def _ok(msg: str) -> None:
    print(f"  [ OK ] {msg}")


def _warn(msg: str) -> None:
    print(f"  [WARN] {msg}")


def _fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")


def _reg_query(key: str) -> str | None:
    """读 HKLM 注册表值，非 Windows 或失败返回 None。"""
    if not _is_windows:
        return None
    try:
        out = subprocess.check_output(
            ["reg", "query", key], stderr=subprocess.DEVNULL, text=True
        )
        return out
    except Exception:
        return None


def check_python() -> bool:
    print("\n[1/5] Python")
    v = sys.version_info
    if v >= (3, 10):
        _ok(f"Python {v.major}.{v.minor}.{v.micro}")
        return True
    _fail(f"Python {v.major}.{v.minor} 过低，需要 3.10+")
    return False


def check_torch_cuda() -> bool:
    print("\n[2/5] PyTorch + CUDA")
    try:
        import torch
    except ImportError:
        _fail("未安装 torch。先 pip install -r scripts/requirements-p0.txt")
        return False

    cuda_ok = torch.cuda.is_available()
    if cuda_ok:
        _ok(f"torch {torch.__version__} | CUDA OK | {torch.cuda.get_device_name(0)}")
        return True
    # CPU 版 torch
    if "+cpu" in torch.__version__ or "cu" not in torch.__version__:
        _fail(
            f"torch 是 CPU 版（{torch.__version__}），SAM3DBody 需要 CUDA。"
            "重装：pip install torch --index-url "
            "https://download.pytorch.org/whl/cu126"
        )
    else:
        _fail(f"torch 装了 CUDA 版但 cuda.is_available()=False，查驱动")
    return False


def check_nvidia_smi() -> bool:
    print("\n[3/5] NVIDIA GPU")
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        _warn("nvidia-smi 不在 PATH，跳过显存检查")
        return True
    try:
        out = subprocess.check_output(
            [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            text=True,
        ).strip()
        name, mem = [x.strip() for x in out.split(",", 1)]
        mem_mib = int(re.sub(r"\D", "", mem))
        _ok(f"{name} | {mem_mib} MiB")
        if mem_mib < 12000:
            _warn(f"显存 {mem_mib} MiB < 12GB 建议，SAM3DBody 可能 OOM")
            return True
        return True
    except Exception as e:
        _warn(f"nvidia-smi 解析失败：{e}")
        return True


def _find_blender() -> str | None:
    """顺序：PATH → 常见路径 → 注册表。"""
    p = shutil.which("blender")
    if p:
        return p
    candidates = [
        r"C:\Program Files\Blender Foundation\Blender\blender.exe",
        r"D:\Blender\blender.exe",
        r"E:\blender\blender.exe",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def check_blender() -> bool:
    print("\n[4/5] Blender")
    p = _find_blender()
    if not p:
        _warn("未找到 blender.exe，环② BVH→FBX 烘焙需要它")
        return False
    try:
        out = subprocess.check_output([p, "--version"], text=True).splitlines()[0]
        m = re.search(r"(\d+)\.(\d+)", out)
        if m and (int(m.group(1)), int(m.group(2))) >= (4, 0):
            _ok(f"{out}  @ {p}")
            return True
        _warn(f"{out} @ {p}（建议 4.x+）")
        return False
    except Exception as e:
        _warn(f"无法读取 blender 版本：{e}")
        return False


def _find_ue() -> tuple[str, str] | None:
    """返回 (版本, 根目录) 或 None。"""
    out = _reg_query(r"HKLM\SOFTWARE\EpicGames\Unreal Engine")
    if not out:
        return None
    versions: list[tuple[str, str]] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        # 形如 "5.4" 顶层键 / 或子键里的 InstalledDirectory
        m = re.match(r"^HKEY_LOCAL_MACHINE\\.*\\Unreal Engine\\(\d+\.\d+)$", line)
        if m:
            versions.append((m.group(1), ""))  # 占位，下面读子键值
    # 重新查每个版本的 InstalledDirectory
    for v, _ in versions:
        sub = _reg_query(rf"HKLM\SOFTWARE\EpicGames\Unreal Engine\{v}")
        if not sub:
            continue
        for line in sub.splitlines():
            if "InstalledDirectory" in line:
                root = line.split("REG_SZ")[-1].strip()
                if root and os.path.exists(
                    os.path.join(root, "Engine", "Binaries", "Win64", "UnrealEditor.exe")
                ):
                    return (v, root)
    return None


def check_ue() -> bool:
    print("\n[5/5] Unreal Engine")
    found = _find_ue()
    if not found:
        _warn("未在注册表找到 UE（环③ 才需要，可后续补装）")
        return False
    v, root = found
    major, minor = (int(x) for x in v.split("."))
    if (major, minor) >= (5, 3):
        _ok(f"UE {v} @ {root}")
        return True
    _warn(f"UE {v} @ {root}（建议 5.3+，5.7 最佳）")
    return False


def main() -> int:
    print("=" * 60)
    print("2D→3D 项目环境自检")
    print("=" * 60)

    results = {
        "python": check_python(),
        "torch_cuda": check_torch_cuda(),
        "nvidia": check_nvidia_smi(),
        "blender": check_blender(),
        "ue": check_ue(),
    }

    print("\n" + "=" * 60)
    blockers = [k for k, v in results.items() if not v]
    if "torch_cuda" in blockers or "python" in blockers:
        print(f"❌ 阻断项：{', '.join(blockers)} → P0 无法开始，先修环境")
        return 1
    if blockers:
        print(f"⚠️  非阻断但需注意：{', '.join(blockers)}")
    else:
        print("✅ 全部就绪，可以开 P0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
