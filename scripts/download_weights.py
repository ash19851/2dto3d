"""
从 ModelScope 下载 SAM3DBody 权重（中国大陆可用，HF 受限时的替代方案）。

为什么走 ModelScope 而不是 HF：
- facebook/sam-3d-body-dinov3 在 HF 是 gated 模型，对中国大陆用户基本不批
- 第三方用户已把权重完整搬运到 ModelScope，文件大小与官方一致
- ModelScope 在国内 CDN 速度快，下载稳定

合规说明：
- 这是第三方上传的镜像副本，非 Meta 官方分发渠道
- 文件大小 (model.ckpt 2.11GB / mhr_model.pt 696MB) 和 LICENSE 与官方一致
- 适用 SAM License；商用必须向下游分发同 License；禁军事/武器用途
- 若你的项目要严格走官方授权链路，请改用 HF（需海外账号申请 access）

用法:
    python scripts/download_weights.py
    # 或指定输出目录
    python scripts/download_weights.py --out /path/to/checkpoints

输出:
    <out>/sam-3d-body-dinov3/
        ├── model.ckpt              (2.11 GB)
        ├── model_config.yaml
        ├── assets/mhr_model.pt     (696 MB)
        ├── LICENSE
        └── README.md
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="从 ModelScope 下载 SAM3DBody 权重")
    ap.add_argument(
        "--out", default="./checkpoints",
        help="输出根目录 (默认 ./checkpoints)",
    )
    ap.add_argument(
        "--model", default="facebook/sam-3d-body-dinov3",
        help="ModelScope 上的模型 ID (默认 dinov3 主干版本)",
    )
    args = ap.parse_args()

    out_dir = Path(args.out).resolve()
    target_dir = out_dir / args.model.split("/")[-1]
    if (target_dir / "model.ckpt").exists():
        print(f"[OK] 已存在: {target_dir / 'model.ckpt'}")
        print("     如需重下, 先删除该目录")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print(f"  ModelScope 下载: {args.model}")
    print(f"  目标目录: {target_dir}")
    print("=" * 60)
    print("\n注意:")
    print("  这是第三方上传的镜像副本, 非 Meta 官方渠道。")
    print("  文件大小与官方一致, 适用 SAM License。")
    print("  仅供 PoC/学习用途; 商用请走 Meta 官方授权链路。\n")

    try:
        from modelscope.hub.snapshot_download import snapshot_download
    except ImportError:
        print("[FAIL] 未装 modelscope。先: pip install modelscope", file=sys.stderr)
        return 2

    print("开始下载...")
    path = snapshot_download(
        args.model,
        cache_dir=str(out_dir / ".ms_cache"),
        local_dir=str(target_dir),
    )
    print(f"\n[OK] 下载完成: {path}")
    print(f"\n下一步: python scripts/p0_sam3d_single_image.py -i <image> --ckpt "
          f"{target_dir / 'model.ckpt'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
