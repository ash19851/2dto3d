"""
P1b: HMR2.0 视频批量推理 → SMPL 序列 npz

输入:  视频文件 (mp4/mov/avi)
输出:  out/<name>/<name>.smpl_seq.npz
       - global_orient (T,3,3)  根旋转序列
       - body_pose    (T,23,3,3) 身体关节序列
       - betas        (T,10)     shape 序列 (通常稳定)
       - pred_cam_t   (T,3)      相机平移序列
       - pred_vertices (T,6890,3) 顶点序列 (可选, 大)
       - frame_indices (T,)      帧号
       - fps          标量       视频帧率

策略:
- 每帧用 YOLOv8 检测人物 → 取置信度最高的人
- HMR2.0 推理 SMPL 参数
- 全程 person_id 追踪: 简化版用"YOLOv8 内置 track 模式"
  (P0 不接 PHALP, 时序关联靠 YOLOv8 自带 tracker)

环境: 同 p1_hmr2_single_image.py (torch conda env)
用法:
    PYTHON="C:/Users/ash19/miniconda3/envs/torch/python.exe"
    "$PYTHON" scripts/p1_hmr2_video.py -i test-data/sample.mp4

参考: docs/p1-design.md
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HMR2_ROOT = PROJECT_ROOT / "vendor" / "4D-Humans"
sys.path.insert(0, str(HMR2_ROOT))

import cv2
import numpy as np
import torch

# torch.load 兼容补丁 (PT 2.6+ weights_only 默认 True)
_orig_torch_load = torch.load


def _patched_torch_load(*args, **kwargs):
    if "weights_only" not in kwargs:
        kwargs["weights_only"] = False
    return _orig_torch_load(*args, **kwargs)


torch.load = _patched_torch_load


def parse_args():
    ap = argparse.ArgumentParser(description="P1b: HMR2 视频推理 → SMPL 序列")
    ap.add_argument("-i", "--video", required=True, help="输入视频")
    ap.add_argument("-o", "--out", default="out", help="输出根目录")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--yolo", default="yolov8x.pt")
    ap.add_argument(
        "--max-frames", type=int, default=0,
        help="最多处理多少帧 (0 = 全部)",
    )
    ap.add_argument(
        "--save-vertices", action="store_true",
        help="保存顶点序列 (大文件, 默认不存)",
    )
    ap.add_argument(
        "--verbose-every", type=int, default=10,
        help="每 N 帧打印一次进度",
    )
    return ap.parse_args()


def load_hmr2(checkpoint, device):
    from hmr2.models import load_hmr2, DEFAULT_CHECKPOINT
    ckpt = checkpoint or DEFAULT_CHECKPOINT
    model, model_cfg = load_hmr2(ckpt)
    return model.to(device).eval(), model_cfg


def run_one_frame(model, model_cfg, image_bgr, boxes, device):
    """对一帧的所有 box 推理, 返回 SMPL 参数 (取第一个人)。"""
    from hmr2.utils import recursive_to
    from hmr2.datasets.vitdet_dataset import ViTDetDataset
    from hmr2.utils.renderer import cam_crop_to_full

    if len(boxes) == 0:
        return None

    dataset = ViTDetDataset(model_cfg, image_bgr, boxes)
    loader = torch.utils.data.DataLoader(
        dataset, batch_size=8, shuffle=False, num_workers=0
    )

    out_list = []
    for batch in loader:
        batch = recursive_to(batch, device)
        with torch.no_grad():
            out = model(batch)
        pred_cam = out["pred_cam"]
        box_center = batch["box_center"].float()
        box_size = batch["box_size"].float()
        img_size = batch["img_size"].float()
        scaled_fl = (
            model_cfg.EXTRA.FOCAL_LENGTH / model_cfg.MODEL.IMAGE_SIZE * img_size.max()
        )
        pred_cam_t = cam_crop_to_full(
            pred_cam, box_center, box_size, img_size, scaled_fl
        ).detach().cpu().numpy()

        params = out["pred_smpl_params"]
        n = params["global_orient"].shape[0]
        for i in range(n):
            out_list.append({
                "global_orient": params["global_orient"][i, 0].cpu().numpy(),
                "body_pose": params["body_pose"][i].cpu().numpy(),
                "betas": params["betas"][i].cpu().numpy(),
                "pred_cam_t": pred_cam_t[i],
                "pred_vertices": out["pred_vertices"][i].cpu().numpy(),
                "pred_keypoints_3d": out["pred_keypoints_3d"][i].cpu().numpy(),
            })
    # 取第一个 (后续可改成最大置信度)
    return out_list[0] if out_list else None


def main():
    args = parse_args()
    video_path = Path(args.video).resolve()
    if not video_path.exists():
        print(f"[FAIL] 视频不存在: {video_path}", file=sys.stderr)
        return 2

    name = video_path.stem
    out_dir = Path(args.out) / name
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print(f"P1b 视频推理: {video_path.name}")
    print(f"输出目录: {out_dir}")
    print("=" * 60)

    # --- 1. 加载模型 ---
    print("\n[1/3] 加载 HMR2 + YOLOv8...")
    from ultralytics import YOLO
    model, model_cfg = load_hmr2(None, args.device)
    yolo = YOLO(args.yolo)
    print(f"  [OK] 模型就绪")

    # --- 2. 打开视频 ---
    print("\n[2/3] 打开视频...")
    # cv2 中文路径问题,用 numpy 读元信息不一定能拿 VideoCapture;先试原生
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"[FAIL] 打不开视频: {video_path}", file=sys.stderr)
        return 2
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    print(f"  [OK] {total} 帧, {fps:.1f} fps")

    # --- 3. 逐帧推理 ---
    print(f"\n[3/3] 推理 (每 {args.verbose_every} 帧打一次进度)...")
    seq = []  # 每元素一帧的 SMPL 参数 dict
    frame_idx = 0
    skipped = 0
    try:
        while True:
            ret, frame_bgr = cap.read()
            if not ret:
                break
            if args.max_frames and frame_idx >= args.max_frames:
                break

            # YOLOv8 检测 person
            res = yolo(frame_bgr, classes=[0], conf=0.3, verbose=False)
            if len(res) == 0 or len(res[0].boxes) == 0:
                skipped += 1
                # 用上一帧的结果 (时序连续性)
                if seq:
                    seq.append(seq[-1])
                else:
                    seq.append(None)
                frame_idx += 1
                continue

            boxes = res[0].boxes.xyxy.cpu().numpy().astype(np.float32)
            # 多人时取面积最大的 box
            if len(boxes) > 1:
                areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
                boxes = boxes[[areas.argmax()]]

            out = run_one_frame(model, model_cfg, frame_bgr, boxes, args.device)
            seq.append(out)
            frame_idx += 1

            if frame_idx % args.verbose_every == 0:
                print(f"  帧 {frame_idx}/{total} ({frame_idx/total*100:.1f}%)")
    finally:
        cap.release()

    valid = [s for s in seq if s is not None]
    print(f"\n  完成: {len(seq)} 帧, 其中 {len(valid)} 帧成功检测, {skipped} 帧无检测")

    if not valid:
        print("[FAIL] 一帧都没检测到人", file=sys.stderr)
        return 1

    # --- 4. 持久化 ---
    # 对缺失帧用前一帧填充 (None 的位置)
    last = valid[0]
    filled = []
    for s in seq:
        if s is None:
            filled.append(last)
        else:
            last = s
            filled.append(s)

    T = len(filled)
    print(f"\n[4/4] 持久化 {T} 帧到 npz...")
    global_orient = np.stack([s["global_orient"] for s in filled])     # (T,3,3)
    body_pose = np.stack([s["body_pose"] for s in filled])              # (T,23,3,3)
    betas = np.stack([s["betas"] for s in filled])                      # (T,10)
    pred_cam_t = np.stack([s["pred_cam_t"] for s in filled])            # (T,3)
    kp3d = np.stack([s["pred_keypoints_3d"] for s in filled])           # (T,44,3)

    npz_path = out_dir / f"{name}.smpl_seq.npz"
    save_dict = dict(
        global_orient=global_orient,
        body_pose=body_pose,
        betas=betas,
        pred_cam_t=pred_cam_t,
        pred_keypoints_3d=kp3d,
        frame_indices=np.arange(T),
        fps=np.float32(fps),
        source_video=str(video_path),
    )
    if args.save_vertices:
        save_dict["pred_vertices"] = np.stack([s["pred_vertices"] for s in filled])

    np.savez_compressed(str(npz_path), **save_dict)
    size_mb = npz_path.stat().st_size / 1024 / 1024
    print(f"  [OK] → {npz_path}  ({size_mb:.1f} MB)")

    # --- 5. 总结 ---
    print("\n" + "=" * 60)
    print(f"完成。SMPL 序列:")
    print(f"  T = {T} 帧  (≈{T/fps:.1f} 秒 @ {fps:.1f} fps)")
    print(f"  global_orient: {global_orient.shape}")
    print(f"  body_pose:     {body_pose.shape}")
    print(f"  betas:         {betas.shape}")
    print(f"\n下一步:")
    print(f"  python scripts/smpl_to_bvh.py --npz {npz_path} --out {out_dir}/{name}.bvh")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
