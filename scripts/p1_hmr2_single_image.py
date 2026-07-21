"""
P1a: HMR2.0 单图推理 → SMPL 参数 npz

输入:  一张人像图片 (jpg/png)
输出:  out/<name>/<name>.smpl.npz
       - global_orient (1,3,3)  根全局旋转 (rotmat)
       - body_pose    (23,3,3)  身体 23 关节旋转 (rotmat)
       - betas        (10,)     SMPL shape 参数
       - pred_cam_t   (3,)      相机平移
       - pred_vertices (6890,3) SMPL 顶点
       - pred_keypoints_3d (45,3) 3D 关键点
       - bbox         (4,)      YOLOv8 检测框 xyxy

技术栈:
- 4D-Humans (HMR2.0 模型) — vendor/4D-Humans
- YOLOv8 (替代 detectron2 检测) — ultralytics
- 复用 torch conda 环境 (Py3.11 + torch 2.11+cu128)

环境要求:
- C:/Users/ash19/miniconda3/envs/torch/python.exe
- vendor/4D-Humans/ 已 clone
- ~/.cache/4DHumans/ 已解压 hmr2_data
- vendor/4D-Humans/data/ 已放 SMPL pkl (或 ~/.cache/4DHumans/data/smpl/)

用法:
    PYTHON="C:/Users/ash19/miniconda3/envs/torch/python.exe"
    "$PYTHON" scripts/p1_hmr2_single_image.py -i test-data/sample.png

参考: docs/p1-design.md
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 把 4D-Humans 加到 sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
HMR2_ROOT = PROJECT_ROOT / "vendor" / "4D-Humans"
sys.path.insert(0, str(HMR2_ROOT))

import cv2
import numpy as np
import torch

# --- 兼容补丁: PyTorch 2.6+ 把 torch.load 的 weights_only 默认值改成 True,
# 导致加载含 omegaconfig/numpy 等非纯 tensor 的 checkpoint (如 HMR2 ckpt) 时失败.
# 我们信任本地权重文件 (从官方源 cs.utexas.edu 下的),强制 weights_only=False.
# 必须在 import HMR2 之前做,否则 PL 已经把 pl_load 绑死了.
_orig_torch_load = torch.load


def _patched_torch_load(*args, **kwargs):
    if "weights_only" not in kwargs:
        kwargs["weights_only"] = False
    return _orig_torch_load(*args, **kwargs)


torch.load = _patched_torch_load


def parse_args():
    ap = argparse.ArgumentParser(description="P1a: HMR2.0 单图 → SMPL npz")
    ap.add_argument("-i", "--image", required=True, help="输入图片")
    ap.add_argument("-o", "--out", default="out", help="输出根目录")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--checkpoint", default=None, help="HMR2 ckpt 路径 (默认用 cache)")
    ap.add_argument(
        "--yolo", default="yolov8x.pt",
        help="YOLOv8 权重 (yolov8n/s/m/l/x.pt)",
    )
    return ap.parse_args()


def detect_persons_yolo(image_bgr: np.ndarray, yolo_model_path: str):
    """
    用 YOLOv8 替代 detectron2 检测人物,返回 xyxy boxes [N,4]。

    替代了 demo.py 第 80-93 行的 detectron2 调用。
    接口和 detectron2 输出兼容: ViTDetDataset 只吃 boxes np 数组。
    """
    from ultralytics import YOLO

    model = YOLO(yolo_model_path)
    # classes=[0] 只检测 person (COCO class 0)
    results = model(image_bgr, classes=[0], conf=0.3, verbose=False)
    if len(results) == 0 or len(results[0].boxes) == 0:
        return np.zeros((0, 4), dtype=np.float32)
    # xyxy 格式,和 detectron2 的 pred_boxes.tensor 完全同构
    boxes = results[0].boxes.xyxy.cpu().numpy().astype(np.float32)
    return boxes


def load_hmr2_model(checkpoint_path: str | None, device: str):
    """加载 HMR2.0 模型。"""
    from hmr2.models import load_hmr2, DEFAULT_CHECKPOINT

    ckpt = checkpoint_path or DEFAULT_CHECKPOINT
    print(f"[INFO] 加载 HMR2.0: {ckpt}")
    model, model_cfg = load_hmr2(ckpt)
    model = model.to(device)
    model.eval()
    return model, model_cfg


def run_inference(
    model, model_cfg, image_bgr: np.ndarray, boxes: np.ndarray, device: str
):
    """
    对一张图的所有检测框跑 HMR2.0,返回 list[dict]。
    每个 dict 对应一个人。
    """
    from hmr2.utils import recursive_to
    from hmr2.datasets.vitdet_dataset import ViTDetDataset
    from hmr2.utils.renderer import cam_crop_to_full

    if len(boxes) == 0:
        print("[WARN] YOLOv8 未检测到人", file=sys.stderr)
        return []

    dataset = ViTDetDataset(model_cfg, image_bgr, boxes)
    dataloader = torch.utils.data.DataLoader(
        dataset, batch_size=8, shuffle=False, num_workers=0
    )

    outputs = []
    for batch in dataloader:
        batch = recursive_to(batch, device)
        with torch.no_grad():
            out = model(batch)

        # 把 crop 坐标系下的 cam 转到原图坐标系
        pred_cam = out["pred_cam"]
        box_center = batch["box_center"].float()
        box_size = batch["box_size"].float()
        img_size = batch["img_size"].float()
        scaled_focal_length = (
            model_cfg.EXTRA.FOCAL_LENGTH / model_cfg.MODEL.IMAGE_SIZE * img_size.max()
        )
        pred_cam_t = cam_crop_to_full(
            pred_cam, box_center, box_size, img_size, scaled_focal_length
        ).detach().cpu().numpy()

        smpl_params = out["pred_smpl_params"]
        n = smpl_params["global_orient"].shape[0]
        for i in range(n):
            outputs.append(
                {
                    "global_orient": smpl_params["global_orient"][i, 0].cpu().numpy(),  # (3,3)
                    "body_pose": smpl_params["body_pose"][i].cpu().numpy(),             # (23,3,3)
                    "betas": smpl_params["betas"][i].cpu().numpy(),                     # (10,)
                    "pred_cam_t": pred_cam_t[i],                                        # (3,)
                    "pred_vertices": out["pred_vertices"][i].cpu().numpy(),             # (6890,3)
                    "pred_keypoints_3d": out["pred_keypoints_3d"][i].cpu().numpy(),     # (45,3)
                    "pred_keypoints_2d": out["pred_keypoints_2d"][i].cpu().numpy(),     # (45,2)
                }
            )
    return outputs


def save_outputs(out_dir: Path, name: str, person_out: dict, bbox: np.ndarray, image_path: str):
    """持久化为 npz + obj(可选)。"""
    out_dir.mkdir(parents=True, exist_ok=True)

    npz_path = out_dir / f"{name}.smpl.npz"
    np.savez_compressed(
        str(npz_path),
        # SMPL 参数 (rotmat 格式)
        global_orient=person_out["global_orient"],   # (3,3)
        body_pose=person_out["body_pose"],           # (23,3,3)
        betas=person_out["betas"],                   # (10,)
        # 相机
        pred_cam_t=person_out["pred_cam_t"],         # (3,)
        # 几何
        pred_vertices=person_out["pred_vertices"],   # (6890,3)
        pred_keypoints_3d=person_out["pred_keypoints_3d"],  # (45,3)
        pred_keypoints_2d=person_out["pred_keypoints_2d"],  # (45,2)
        # 检测元信息
        bbox=bbox,                                    # (4,) xyxy
        source_image=str(image_path),
    )
    print(f"  [OK] npz → {npz_path}")

    # 可视化网格 (可选)
    try:
        import trimesh
        # 把 cam_t 加到顶点,让网格落到世界系正确位置
        verts = person_out["pred_vertices"] + person_out["pred_cam_t"]
        # SMPL 的 faces 从模型对象拿
        mesh = trimesh.Trimesh(vertices=verts, faces=SMPL_FACES_PLACEHOLDER)
        mesh.export(str(out_dir / f"{name}.smpl.obj"))
        print(f"  [OK] obj  → {out_dir / f'{name}.smpl.obj'}")
    except Exception as e:
        print(f"  [WARN] obj 导出跳过: {e}", file=sys.stderr)


# SMPL 标准拓扑的 faces (6890 顶点, 13776 面)
# 实际跑时从 model.smpl.faces 拿,这里只是 trimesh 备份用
SMPL_FACES_PLACEHOLDER = None


def main():
    args = parse_args()
    image_path = Path(args.image).resolve()
    if not image_path.exists():
        print(f"[FAIL] 图片不存在: {image_path}", file=sys.stderr)
        return 2

    name = image_path.stem
    out_dir = Path(args.out) / name

    print("=" * 60)
    print(f"P1a 推理: {image_path.name}")
    print(f"输出目录: {out_dir}")
    print("=" * 60)

    # 1. 加载模型
    print("\n[1/3] 加载 HMR2.0 模型...")
    global SMPL_FACES_PLACEHOLDER
    model, model_cfg = load_hmr2_model(args.checkpoint, args.device)
    # 把 SMPL faces 留给 obj 导出用
    try:
        SMPL_FACES_PLACEHOLDER = model.smpl.faces.astype(np.int64)
    except Exception:
        pass
    print(f"  [OK] 模型就绪")

    # 2. 检测人物
    print("\n[2/3] YOLOv8 检测人物...")
    image_bgr = cv2.imdecode(
        np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR
    )
    if image_bgr is None:
        print(f"[FAIL] 读不到图: {image_path}", file=sys.stderr)
        return 2
    boxes = detect_persons_yolo(image_bgr, args.yolo)
    print(f"  [OK] 检测到 {len(boxes)} 个人")

    # 3. 推理 SMPL
    print("\n[3/3] HMR2.0 推理 SMPL...")
    outputs = run_inference(model, model_cfg, image_bgr, boxes, args.device)
    if not outputs:
        print("[FAIL] 推理无输出", file=sys.stderr)
        return 1
    if len(outputs) > 1:
        print(f"[WARN] 检测到 {len(outputs)} 人,只取第一个 (P1a 不处理多人)")

    # 4. 持久化
    save_outputs(out_dir, name, outputs[0], boxes[0], str(image_path))

    # 5. 打印关键信息
    p = outputs[0]
    print("\n" + "=" * 60)
    print("完成。SMPL 参数:")
    print(f"  global_orient shape: {p['global_orient'].shape}  (rotmat)")
    print(f"  body_pose    shape: {p['body_pose'].shape}  (23 关节 rotmat)")
    print(f"  betas        shape: {p['betas'].shape}  (shape 10 维)")
    print(f"  pred_vertices shape: {p['pred_vertices'].shape}  (SMPL 6890 顶点)")
    print(f"  pred_cam_t   : {p['pred_cam_t']}")
    print()
    print("下一步:")
    print(f"  - 视频: python scripts/p1_hmr2_video.py -i video.mp4")
    print(f"  - BVH:  python scripts/smpl_to_bvh.py --npz {out_dir}/{name}.smpl.npz")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
