"""
P0 步骤 [1]+[2]: SAM3DBody 单图推理 → 持久化 npz + 导出 OBJ 网格

输入:  一张人像图片 (jpg/png)
输出:  out/<name>/<name>.npz   — 全部 SAM3DBody 输出 (vertices/joints/rots/faces/...)
       out/<name>/<name>.obj   — 纯网格 (给后续 Blender 建 armature 用)
       out/<name>/<name>.ply   — 带颜色的网格 (可视化用)

不输出 FBX — 那是 scripts/build_fbx.py 的事 (用本机 Blender headless)。

环境要求:
- ComfyUI 的 venv (torch 2.9.1+cu128 已装)
- sam_3d_body 包已装 (从 facebookresearch/sam-3d-body git clone + pip install -e)
- HF 权重 facebook/sam-3d-body-dinov3 已申请 access 并 huggingface-cli login

用法:
    # Windows Git Bash 下，用 ComfyUI 的 python:
    PYTHON=/e/qiuyecomfyui/ComfyUI-aki-v3/venv/Scripts/python.exe
    "$PYTHON" scripts/p0_sam3d_single_image.py --image test-data/sample.jpg

    # 或设环境变量
    export PYTHONPATH=""  # 避免被当前 shell 干扰
    "$PYTHON" scripts/p0_sam3d_single_image.py -i test-data/sample.jpg -o out/

参考: docs/p0-design.md
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import cv2
import numpy as np


# --------------- SAM3DBody 调用 ---------------

def load_estimator(
    device: str = "cuda",
    ckpt_path: str | None = None,
    mhr_path: str | None = None,
):
    """
    加载 SAM3DBody 模型。

    权重来源优先级（中国大陆默认走本地，因为 HF 是 gated 且限区）:
      1. 显式传入的 ckpt_path / mhr_path
      2. 项目内默认路径 ./checkpoints/sam-3d-body-dinov3/
         (用 scripts/download_weights.py 从 ModelScope 下)
      3. 环境变量 SAM3D_CKPT_PATH / SAM3D_MHR_PATH
      4. 退回 HF load_sam_3d_body_hf (国内通常走不通)

    不再默认尝试 HF——之前的设计是 HF 优先本地兜底，但 HF 失败的网络超时
    会让用户误以为脚本卡死，反而本地路径是默认路径更直观。
    """
    from sam_3d_body import load_sam_3d_body, load_sam_3d_body_hf, SAM3DBodyEstimator

    # 解析路径：参数 > 环境变量 > 项目默认
    ckpt_path = ckpt_path or os.environ.get("SAM3D_CKPT_PATH") or \
        "./checkpoints/sam-3d-body-dinov3/model.ckpt"
    mhr_path = mhr_path or os.environ.get("SAM3D_MHR_PATH") or \
        "./checkpoints/sam-3d-body-dinov3/assets/mhr_model.pt"

    if Path(ckpt_path).exists():
        print(f"[INFO] 从本地加载: {ckpt_path}")
        model, model_cfg = load_sam_3d_body(
            checkpoint_path=ckpt_path, device=device, mhr_path=mhr_path
        )
    else:
        # 退回 HF（海外用户或已 login 的场景）
        print(f"[INFO] 本地未找到 {ckpt_path}, 尝试 HF...", file=sys.stderr)
        try:
            model, model_cfg = load_sam_3d_body_hf(
                "facebook/sam-3d-body-dinov3", device=device
            )
        except Exception as e:
            raise FileNotFoundError(
                f"既无本地 checkpoint ({ckpt_path}), HF 也加载失败 ({e})。\n"
                "国内用户请先跑 scripts/download_weights.py 从 ModelScope 下载。"
            ) from e

    # detector/segmentor/fov 都传 None → 整图当 bbox,最小验证用
    # (官方 demo.py 里用 vitdet+sam2+moge2,但 P0 验证用整图 bbox 就够)
    estimator = SAM3DBodyEstimator(
        sam_3d_body_model=model,
        model_cfg=model_cfg,
        human_detector=None,
        human_segmentor=None,
        fov_estimator=None,
    )
    return estimator


def run_inference(estimator, image_path: str) -> dict:
    """对单张图跑推理,返回第一个检测到的人的输出 dict。"""
    # cv2.imread 在 Windows 中文路径下会失败,用 imdecode+np.fromfile 绕过
    img_bgr = cv2.imdecode(
        np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR
    )
    if img_bgr is None:
        raise FileNotFoundError(f"读不到图(或图损坏): {image_path}")
    img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)

    # process_one_image 接收 numpy 时必须 RGB (见 docs/p0-design.md 核实记录)
    outputs = estimator.process_one_image(img_rgb)
    if not outputs:
        raise RuntimeError("未检测到人,换张明显人像图")
    if len(outputs) > 1:
        print(
            f"[WARN] 检测到 {len(outputs)} 个人,只取第一个 (P0 不处理多人)",
            file=sys.stderr,
        )
    return outputs[0]


# --------------- 持久化 ---------------

def save_outputs(
    out_dir: Path,
    name: str,
    person_out: dict,
    estimator,
    image_path: str,
) -> dict:
    """把推理结果存成 npz + obj + ply。返回各产物路径。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    # --- npz: 全部字段 ---
    # 注意 faces 不在 person_out 里,挂在 estimator 上
    npz_path = out_dir / f"{name}.npz"
    np.savez_compressed(
        str(npz_path),
        # 网格
        vertices=person_out["pred_vertices"],      # (18439, 3) float32, 相机系
        faces=estimator.faces,                      # (36874, 3) int64
        cam_t=person_out["pred_cam_t"],             # (3,) float32
        # 骨骼
        joint_coords=person_out["pred_joint_coords"],     # (127, 3)
        global_rots=person_out["pred_global_rots"],        # (127, 3, 3) ← rest pose 关键
        # 关键点
        keypoints_3d=person_out["pred_keypoints_3d"],      # (70, 3)
        keypoints_2d=person_out["pred_keypoints_2d"],      # (70, 2)
        # MHR 参数 (留给 P2 用)
        body_pose=person_out["body_pose_params"],          # (130,)
        hand_pose=person_out["hand_pose_params"],          # (108,)
        shape=person_out["shape_params"],                  # (45,)
        scale=person_out["scale_params"],                  # (28,)
        global_rot=person_out["global_rot"],               # (3,) ZYX 欧拉角
        focal_length=person_out["focal_length"],
        # 元信息
        source_image=str(image_path),
    )
    paths["npz"] = npz_path
    print(f"  [OK] npz → {npz_path}")

    # --- obj: 纯网格 (Blender 导入用) ---
    # 加 cam_t 让网格落到相机系正确位置;坐标系保持 MHR 原系,Blender 里再转
    try:
        import trimesh
        verts_world = person_out["pred_vertices"] + person_out["pred_cam_t"]
        mesh = trimesh.Trimesh(vertices=verts_world, faces=estimator.faces)
        obj_path = out_dir / f"{name}.obj"
        mesh.export(str(obj_path))
        paths["obj"] = obj_path
        print(f"  [OK] obj  → {obj_path}")

        # --- ply: 带颜色的网格 (可视化,可选) ---
        ply_path = out_dir / f"{name}.ply"
        # 给个浅蓝色顶点,方便区分
        mesh.visual.vertex_colors = [180, 200, 230, 255]
        mesh.export(str(ply_path))
        paths["ply"] = ply_path
        print(f"  [OK] ply  → {ply_path}")
    except ImportError:
        print("  [WARN] 没装 trimesh,跳过 obj/ply 导出", file=sys.stderr)

    # --- json: 关键点骨架可视化 (骨架连接关系,给 docs 用) ---
    try:
        import json
        kp = person_out["pred_keypoints_3d"].tolist()
        meta_path = out_dir / f"{name}.keypoints.json"
        meta_path.write_text(
            json.dumps(
                {
                    "keypoints_3d_count": len(kp),
                    "note": "70 个 MHR 关键点,名字见 sam_3d_body/metadata/mhr70.py",
                    "bbox": person_out["bbox"].tolist(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        paths["keypoints_meta"] = meta_path
    except Exception as e:
        print(f"  [WARN] keypoints json 写失败: {e}", file=sys.stderr)

    return paths


# --------------- CLI ---------------

def main():
    ap = argparse.ArgumentParser(description="P0: SAM3DBody 单图 → npz + obj + ply")
    ap.add_argument("-i", "--image", required=True, help="输入图片路径")
    ap.add_argument(
        "-o", "--out", default="out", help="输出根目录 (默认 out/)"
    )
    ap.add_argument(
        "--device", default="cuda", help="cuda 或 cpu (cpu 极慢,仅调试用)"
    )
    ap.add_argument(
        "--ckpt", default=None,
        help="SAM3DBody checkpoint 路径 (默认 ./checkpoints/sam-3d-body-dinov3/model.ckpt)",
    )
    ap.add_argument(
        "--mhr", default=None,
        help="MHR 模型路径 (默认 ./checkpoints/sam-3d-body-dinov3/assets/mhr_model.pt)",
    )
    args = ap.parse_args()

    image_path = Path(args.image).resolve()
    if not image_path.exists():
        print(f"[FAIL] 图片不存在: {image_path}", file=sys.stderr)
        return 2

    name = image_path.stem
    out_dir = Path(args.out) / name

    print("=" * 60)
    print(f"P0 推理: {image_path.name}")
    print(f"输出目录: {out_dir}")
    print("=" * 60)

    print("\n[1/2] 加载 SAM3DBody...")
    estimator = load_estimator(device=args.device, ckpt_path=args.ckpt, mhr_path=args.mhr)
    print(f"  [OK] 模型加载完成,faces shape = {estimator.faces.shape}")

    print("\n[2/2] 推理 + 持久化...")
    person_out = run_inference(estimator, str(image_path))
    paths = save_outputs(out_dir, name, person_out, estimator, str(image_path))

    print("\n" + "=" * 60)
    print("完成。下一步:")
    print(f"  - 检查网格: 用 Blender 打开 {paths.get('obj')}")
    print(f"  - 建 armature + 导 FBX: blender --background --python "
          f"scripts/build_fbx.py -- --npz {paths['npz']} --out {out_dir}/{name}.fbx")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
