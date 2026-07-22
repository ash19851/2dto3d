"""
打包项目到 NAS 共享目录 (用 Python 调 robocopy, 避免 bat 编码坑)

用法:
    python scripts/pack_for_migration.py
    python scripts/pack_for_migration.py --steps project,4dhumans    # 只跑指定步骤
    python scripts/pack_for_migration.py --dry-run                   # 只打印不拷

默认目标: \\\\192.168.1.55\\home\\2dt3d
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


DEFAULT_DEST = r"\\192.168.1.55\home\2dt3d"


def run_robocopy(src: str, dst: str, excludes_dirs=None, excludes_files=None, dry=False):
    """跑 robocopy,返回 (成功?, 文件数, 字节数)。"""
    cmd = [
        "robocopy",
        src, dst,
        "/E", "/MT:8", "/R:1", "/W:1",
        "/NFL", "/NDL", "/NP", "/NJH",
    ]
    if excludes_dirs:
        for d in excludes_dirs:
            cmd += ["/XD", d]
    if excludes_files:
        for f in excludes_files:
            cmd += ["/XF", f]
    if dry:
        print(f"  [DRY] robocopy {src} -> {dst}")
        print(f"        excludes: dirs={excludes_dirs}, files={excludes_files}")
        return True, 0, 0
    try:
        # 用 bytes 抓 stdout, 避免 GBK/UTF-8 解码问题 (中文 Windows 默认 cp936)
        result = subprocess.run(cmd, capture_output=True, timeout=None)
        ok = result.returncode < 8
        # 尝试 cp936 解码 (失败就用 latin-1, 不阻塞)
        try:
            stdout_text = result.stdout.decode("cp936", errors="replace")
        except Exception:
            stdout_text = result.stdout.decode("latin-1", errors="replace")
        # 解析末尾的统计行 (兼容中英文)
        n_files = 0
        n_bytes = 0
        for line in stdout_text.splitlines():
            line = line.strip()
            # 中文: "   文件:  123"  英文: "   Files :  123"
            if ("文件" in line or "Files" in line) and ":" in line:
                # 取冒号后第一个数字
                after_colon = line.split(":", 1)[1].strip()
                parts = after_colon.split()
                if parts:
                    try:
                        n_files = int(parts[0].replace(",", ""))
                    except ValueError:
                        pass
            if ("字节" in line or "Bytes" in line) and ":" in line:
                after_colon = line.split(":", 1)[1].strip()
                parts = after_colon.split()
                if parts:
                    try:
                        n_bytes = int(parts[0].replace(",", ""))
                    except ValueError:
                        pass
        if not ok:
            print(f"  [FAIL] robocopy 退出码 {result.returncode}")
            print(stdout_text[-500:])
        return ok, n_files, n_bytes
    except Exception as e:
        print(f"  [FAIL] robocopy 异常: {e}")
        import traceback; traceback.print_exc()
        return False, 0, 0


def main():
    ap = argparse.ArgumentParser(description="打包项目到 NAS")
    ap.add_argument("--dest", default=DEFAULT_DEST, help=f"目标根 (默认 {DEFAULT_DEST})")
    ap.add_argument("--steps", default="all",
                    help="要跑的步骤, 逗号分隔 (project/torch/4dhumans/torchhub/comfyui/scripts/all)")
    ap.add_argument("--dry-run", action="store_true", help="只打印不实际拷")
    args = ap.parse_args()

    dest = Path(args.dest)
    user = Path.home()
    project_root = Path(__file__).resolve().parent.parent

    print("=" * 60)
    print(f"  2D-to-3D 项目打包迁移")
    print(f"  目标: {dest}")
    print(f"  用户: {user}")
    print(f"  项目: {project_root}")
    print("=" * 60)

    if not args.dry_run and not dest.exists():
        print(f"\n[FAIL] 无法访问目标 {dest}")
        return 2

    # 步骤定义: (name, src, dst_subdir, excludes_dirs, excludes_files, requires)
    steps = [
        ("project", str(project_root), "project",
         [".git", "_tmp_probe", ".em_research"], ["*.tmp", "*.bak"], True),
        ("torch", str(user / "miniconda3" / "envs" / "torch"), "torch_env",
         None, None, True),
        ("4dhumans", str(user / ".cache" / "4DHumans"), "cache_4dhumans",
         None, None, True),
        ("torchhub", str(user / ".cache" / "torch" / "hub"), "cache_torch_hub",
         None, None, False),
        ("comfyui", r"E:\qiuyecomfyui\ComfyUI-aki-v3\venv", "comfyui_venv",
         None, None, False),
    ]

    wanted = set(["project", "torch", "4dhumans", "torchhub", "comfyui", "scripts"]) \
        if args.steps == "all" else set(args.steps.split(","))

    # 预先创建子目录 + scripts 总是跑
    if not args.dry_run:
        for _, _, sub, _, _, _ in steps:
            (dest / sub).mkdir(parents=True, exist_ok=True)

    total_t0 = time.time()
    total_bytes = 0
    failed = []

    for i, (name, src, sub, exd, exf, required) in enumerate(steps, 1):
        if name not in wanted:
            continue
        src_path = Path(src)
        print(f"\n[{i}] {name}: {src} -> {dest / sub}")
        if not src_path.exists():
            if required:
                print(f"  [FAIL] 源不存在 (必需)")
                failed.append(name)
            else:
                print(f"  [SKIP] 源不存在 (可选)")
            continue
        t0 = time.time()
        ok, n_files, n_bytes = run_robocopy(
            src, str(dest / sub),
            excludes_dirs=exd, excludes_files=exf,
            dry=args.dry_run,
        )
        elapsed = time.time() - t0
        total_bytes += n_bytes
        if ok:
            gb = n_bytes / 1024**3
            print(f"  [ OK ] {n_files} 文件, {gb:.2f} GB, {elapsed:.0f}s")
        else:
            failed.append(name)

    # scripts 总是跑 (复制验证脚本 + 文档)
    if "scripts" in wanted:
        print(f"\n[*] scripts: 验证脚本 + 文档")
        if not args.dry_run:
            shutil.copy2(
                project_root / "scripts" / "restore_after_migration.py",
                dest / "restore_after_migration.py",
            )
            shutil.copy2(
                project_root / "docs" / "migration-guide.md",
                dest / "_MIGRATION_NOTES.txt",
            )
            # 路径映射
            pathmap = dest / "_PATH_MAP.txt"
            pathmap.write_text(
                f"项目迁移路径映射\n\n"
                f"{project_root}\\           => project\\         => D:\\glmcodepro\\2d转3d\\\n"
                f"{user}\\miniconda3\\envs\\torch\\ => torch_env\\  => C:\\Users\\NEWUSER\\miniconda3\\envs\\torch\\\n"
                f"{user}\\.cache\\4DHumans\\  => cache_4dhumans\\ => C:\\Users\\NEWUSER\\.cache\\4DHumans\\\n"
                f"{user}\\.cache\\torch\\hub\\ => cache_torch_hub\\ => C:\\Users\\NEWUSER\\.cache\\torch\\hub\\\n"
                f"E:\\qiuyecomfyui\\ComfyUI-aki-v3\\venv\\ => comfyui_venv\\ => E:\\qiuyecomfyui\\ComfyUI-aki-v3\\venv\\\n\n"
                f"新机用户名如果不是 {user.name}, 把所有路径里的 {user.name} 换成实际用户名。\n",
                encoding="utf-8",
            )
            print(f"  [ OK ] 复制完成")

    total_elapsed = time.time() - total_t0
    gb = total_bytes / 1024**3

    print("\n" + "=" * 60)
    print(f"完成。总耗时 {total_elapsed/60:.1f} 分钟, 总拷贝 {gb:.2f} GB")
    if failed:
        print(f"❌ 失败步骤: {failed}")
        return 1
    print("✅ 全部成功")
    print(f"\n新机操作:")
    print(f"  1. 按 {dest}\\_PATH_MAP.txt 拷贝到对应位置")
    print(f"  2. 跑 {dest}\\restore_after_migration.py 验证")
    print(f"  3. 详见 {dest}\\_MIGRATION_NOTES.txt")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
