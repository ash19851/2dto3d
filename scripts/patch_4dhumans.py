"""
对 vendor/4D-Humans 做最小化 patch,让它在 Windows + Py3.11 + PT2.11+cu128 跑通。

不修改原仓库的 git 历史 (改动以 patch 文件形式记录),只动必要的几行。
patch 完成后再次运行会跳过已 patch 的项。

改动清单 (来自 docs/p1-design.md "代码 patch 清单"):
1. hmr2/utils/renderer.py:
   - Windows 上不用 EGL (改用 pyopengl 默认平台)
   - 因为我们在 P1 推理脚本里根本不渲染,只要能 import 就行
2. hmr2/models/hmr2.py:
   - torch.load 加 weights_only=False (PT 2.6+ 默认 True)
3. hmr2/models/backbones/vit.py:
   - timm.models.layers → timm.layers (新版 timm 路径)

用法:
    python scripts/patch_4dhumans.py
    python scripts/patch_4dhumans.py --check     # 只检查不修改
    python scripts/patch_4dhumans.py --revert    # 还原所有 patch
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

VENDOR_DIR = Path(__file__).resolve().parent.parent / "vendor" / "4D-Humans"
MARKER = "# [PATCHED BY scripts/patch_4dhumans.py]"


def patch_file(path: Path, transform):
    """读 → 改 → 写。transform(text) -> new_text。如果已 patch 则跳过。"""
    if not path.exists():
        print(f"[SKIP] 不存在: {path}")
        return False
    text = path.read_text(encoding="utf-8")
    if MARKER in text:
        print(f"[SKIP] 已 patch: {path.name}")
        return False
    new_text = transform(text)
    if new_text == text:
        print(f"[NOOP] 无改动: {path.name}")
        return False
    path.write_text(new_text, encoding="utf-8")
    print(f"[ OK ] patched: {path}")
    return True


def revert_file(path: Path, transform):
    """读 → 还原 → 写。transform 把 patch 的内容改回去。"""
    if not path.exists():
        print(f"[SKIP] 不存在: {path}")
        return False
    text = path.read_text(encoding="utf-8")
    if MARKER not in text:
        print(f"[SKIP] 未 patch: {path.name}")
        return False
    new_text = transform(text)
    path.write_text(new_text, encoding="utf-8")
    print(f"[ OK ] reverted: {path}")
    return True


def patch_renderer(text: str) -> str:
    """Windows 上不用 EGL,让 pyrender 走默认 (pyopengl) 平台。"""
    old = (
        "if 'PYOPENGL_PLATFORM' not in os.environ:\n"
        "    os.environ['PYOPENGL_PLATFORM'] = 'egl'"
    )
    new = (
        f"# {MARKER}\n"
        "# Windows 上没有 EGL, 走默认 pyopengl 平台\n"
        "# Linux/macOS 仍用 egl; Windows 让它 fall through 到默认\n"
        "import sys as _sys\n"
        "if 'PYOPENGL_PLATFORM' not in os.environ and _sys.platform != 'win32':\n"
        "    os.environ['PYOPENGL_PLATFORM'] = 'egl'"
    )
    return text.replace(old, new)


def revert_renderer(text: str) -> str:
    """还原 renderer.py。"""
    pattern = re.compile(
        r"# \[PATCHED[^\n]*\n(?:#[^\n]*\n)*import sys as _sys\n[^\n]*\n[^\n]*\n",
        re.MULTILINE,
    )
    restored = (
        "if 'PYOPENGL_PLATFORM' not in os.environ:\n"
        "    os.environ['PYOPENGL_PLATFORM'] = 'egl'\n"
    )
    text2 = pattern.sub(restored, text)
    return text2


def patch_mesh_renderer(text: str) -> str:
    """关键 patch: MeshRenderer 延迟初始化 OffscreenRenderer。

    原版在 __init__ 里立刻建 OffscreenRenderer,但这个需要 EGL (Windows 没有),
    导致 HMR2 模型加载就崩。改成: __init__ 不建,visualize() 首次调用时才建。
    推理流程 (model.forward) 根本不调 visualize,所以完全不会触碰 EGL。
    """
    # patch __init__: 不立刻建 renderer
    old_init = (
        "    def __init__(self, cfg, faces=None):\n"
        "        self.cfg = cfg\n"
        "        self.focal_length = cfg.EXTRA.FOCAL_LENGTH\n"
        "        self.img_res = cfg.MODEL.IMAGE_SIZE\n"
        "        self.renderer = pyrender.OffscreenRenderer(viewport_width=self.img_res,\n"
        "                                       viewport_height=self.img_res,\n"
        "                                       point_size=1.0)\n"
        "        \n"
        "        self.camera_center = [self.img_res // 2, self.img_res // 2]\n"
        "        self.faces = faces"
    )
    new_init = (
        f"# {MARKER}\n"
        "    def __init__(self, cfg, faces=None):\n"
        "        self.cfg = cfg\n"
        "        self.focal_length = cfg.EXTRA.FOCAL_LENGTH\n"
        "        self.img_res = cfg.MODEL.IMAGE_SIZE\n"
        "        # 延迟初始化: Windows 没 EGL, 推理流程根本不渲染\n"
        "        self.renderer = None\n"
        "        \n"
        "        self.camera_center = [self.img_res // 2, self.img_res // 2]\n"
        "        self.faces = faces\n"
        "        self._ensure_renderer = lambda: pyrender.OffscreenRenderer(\n"
        "            viewport_width=self.img_res,\n"
        "            viewport_height=self.img_res,\n"
        "            point_size=1.0,\n"
        "        )"
    )
    if old_init not in text:
        print("  [WARN] mesh_renderer.py __init__ 未匹配, 可能版本变了")
        return text
    text = text.replace(old_init, new_init)

    # patch visualize(): 首次调用时建 renderer
    # 找 visualize 方法体里第一个用到 self.renderer 的地方
    # 简化做法: 在 visualize 开头插入一段
    old_vis = (
        "    def visualize(self, vertices, camera_translation, images, focal_length=None, nrow=3, padding=2):"
    )
    new_vis = old_vis + (
        f"\n        # {MARKER}\n"
        "        if self.renderer is None:\n"
        "            self.renderer = self._ensure_renderer()"
    )
    if old_vis in text:
        text = text.replace(old_vis, new_vis, 1)
    return text


def revert_mesh_renderer(text: str) -> str:
    """还原 mesh_renderer.py。简单做法: 把 lazy 相关代码块整段去掉。"""
    # 去 __init__ 里的 patch
    pattern_init = re.compile(
        r"# \[PATCHED[^\n]*\n"
        r"    def __init__\(self, cfg, faces=None\):.*?"
        r"point_size=1\.0,\s*\n\s*\)\s*\n",
        re.DOTALL,
    )
    restored_init = (
        "    def __init__(self, cfg, faces=None):\n"
        "        self.cfg = cfg\n"
        "        self.focal_length = cfg.EXTRA.FOCAL_LENGTH\n"
        "        self.img_res = cfg.MODEL.IMAGE_SIZE\n"
        "        self.renderer = pyrender.OffscreenRenderer(viewport_width=self.img_res,\n"
        "                                       viewport_height=self.img_res,\n"
        "                                       point_size=1.0)\n"
    )
    text = pattern_init.sub(restored_init, text)
    # 去 visualize 里的 lazy 钩子
    text = text.replace(
        "\n        # " + MARKER + "\n"
        "        if self.renderer is None:\n"
        "            self.renderer = self._ensure_renderer()",
        "",
    )
    return text


def patch_hmr2_load(text: str) -> str:
    """torch.load 加 weights_only=False (PT 2.6+ 默认 True 会拒绝非 tensor)。

    只匹配有 'state_dict' key 的那种 load,不动其他无关的 torch.load。
    """
    # 原始: torch.load(cfg.MODEL.BACKBONE.PRETRAINED_WEIGHTS, map_location='cpu')['state_dict']
    # 新: torch.load(..., map_location='cpu', weights_only=False)['state_dict']
    old = "torch.load(cfg.MODEL.BACKBONE.PRETRAINED_WEIGHTS, map_location='cpu')['state_dict']"
    new = (
        f"# {MARKER}\n"
        "torch.load(cfg.MODEL.BACKBONE.PRETRAINED_WEIGHTS, map_location='cpu', weights_only=False)['state_dict']"
    )
    if old not in text:
        # 可能是其他形式的 torch.load,记录但不动
        print("  [WARN] hmr2.py 里没找到预期的 torch.load 行,可能版本变了")
        return text
    return text.replace(old, new)


def revert_hmr2_load(text: str) -> str:
    pattern = re.compile(
        r"# \[PATCHED[^\n]*\n"
        r"torch\.load\(cfg\.MODEL\.BACKBONE\.PRETRAINED_WEIGHTS, "
        r"map_location='cpu', weights_only=False\)\['state_dict'\]",
        re.MULTILINE,
    )
    restored = "torch.load(cfg.MODEL.BACKBONE.PRETRAINED_WEIGHTS, map_location='cpu')['state_dict']"
    return pattern.sub(restored, text)


def patch_timm_import(text: str) -> str:
    """timm 0.9+ 把 models.layers 迁移到 timm.layers。"""
    old = "from timm.models.layers import drop_path, to_2tuple, trunc_normal_"
    if old not in text:
        print("  [INFO] vit.py 里没找到老 timm import,可能已更新")
        return text
    new = (
        f"# {MARKER}\n"
        "try:\n"
        "    from timm.layers import drop_path, to_2tuple, trunc_normal_\n"
        "except ImportError:\n"
        "    from timm.models.layers import drop_path, to_2tuple, trunc_normal_"
    )
    return text.replace(old, new)


def revert_timm_import(text: str) -> str:
    pattern = re.compile(
        r"# \[PATCHED[^\n]*\n"
        r"try:\n"
        r"    from timm\.layers import drop_path[^\n]*\n"
        r"except ImportError:\n"
        r"    from timm\.models\.layers import drop_path[^\n]*\n",
        re.MULTILINE,
    )
    restored = "from timm.models.layers import drop_path, to_2tuple, trunc_normal_\n"
    return pattern.sub(restored, text)


def main():
    ap = argparse.ArgumentParser(description="Patch 4D-Humans for Windows")
    ap.add_argument("--check", action="store_true", help="只检查不修改")
    ap.add_argument("--revert", action="store_true", help="还原所有 patch")
    args = ap.parse_args()

    print(f"4D-Humans 目录: {VENDOR_DIR}")
    if not VENDOR_DIR.exists():
        print(f"[FAIL] vendor/4D-Humans 不存在", file=sys.stderr)
        return 2

    targets = [
        ("hmr2/utils/renderer.py", patch_renderer, revert_renderer),
        ("hmr2/utils/mesh_renderer.py", patch_mesh_renderer, revert_mesh_renderer),
        ("hmr2/models/hmr2.py", patch_hmr2_load, revert_hmr2_load),
        ("hmr2/models/backbones/vit.py", patch_timm_import, revert_timm_import),
    ]

    if args.check:
        print("\n=== 检查 patch 状态 ===")
        for rel, _, _ in targets:
            p = VENDOR_DIR / rel
            if not p.exists():
                print(f"  [MISS] {rel}")
                continue
            text = p.read_text(encoding="utf-8")
            status = "PATCHED" if MARKER in text else "original"
            print(f"  [{status:9}] {rel}")
        return 0

    print()
    if args.revert:
        print("=== 还原 patch ===")
        for rel, _, rev in targets:
            revert_file(VENDOR_DIR / rel, rev)
    else:
        print("=== 应用 patch ===")
        for rel, pf, _ in targets:
            patch_file(VENDOR_DIR / rel, pf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
