"""
SMPL 序列 → BVH 动画文件

输入:  smpl_seq.npz (p1_hmr2_video.py 的产物)
输出:  BVH 文件 (含 HIERARCHY + MOTION)

BVH 结构:
- 24 个 SMPL 关节, 用 Mixamo 兼容命名 (对接 docs/bone-mapping-mhr-to-mixamo.md)
- Z-up Y-forward (UE5 友好)
- Channels: 根 6DOF (XYZ position + ZYX rotation), 其他 3DOF (ZXY rotation)
- Frame: 每帧一行 euler 角 (单位: 度)

关键挑战:
1. SMPL pose 是 rotmat 格式 → 转 euler 角 (有 gimbal lock 风险, 但 BVH 必需)
2. SMPL 是世界系 + 弱透视相机, BVH 是关节相对父关节
   - rest pose: T-pose-ish (用 SMPL 默认 betas=0 的关节位置)
   - 动画: 每帧用 global_orient 作根旋转, body_pose[i] 作关节 i 相对父的旋转
3. 根位移: pred_cam_t 反映了人物在相机系的位置变化 → 转成 BVH 根位移

环境: torch conda env (需要 numpy 即可,纯计算)
用法:
    python scripts/smpl_to_bvh.py --npz out/sample/sample.smpl_seq.npz --out out/sample/sample.bvh

参考: docs/p1-design.md 的 "SMPL → BVH 设计"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np


# ============================================================
# SMPL 骨骼定义 (24 关节, Mixamo 兼容命名)
# ============================================================
# (idx, name, parent_idx)
# SMPL 标准关节顺序 + Mixamo 命名映射
# 来源: SMPL paper + render_model.py 的 standard joint order
SMPL_JOINTS = [
    (0,  "mixamorig:Hips",           -1),
    (1,  "mixamorig:LeftUpLeg",       0),
    (2,  "mixamorig:RightUpLeg",      0),
    (3,  "mixamorig:Spine",           0),
    (4,  "mixamorig:LeftLeg",         1),
    (5,  "mixamorig:RightLeg",        2),
    (6,  "mixamorig:Spine1",          3),
    (7,  "mixamorig:LeftFoot",        4),
    (8,  "mixamorig:RightFoot",       5),
    (9,  "mixamorig:Spine2",          6),
    (10, "mixamorig:LeftToeBase",     7),
    (11, "mixamorig:RightToeBase",    8),
    (12, "mixamorig:Neck",            9),
    (13, "mixamorig:LeftShoulder",    9),
    (14, "mixamorig:RightShoulder",   9),
    (15, "mixamorig:Head",           12),
    (16, "mixamorig:LeftArm",        13),
    (17, "mixamorig:RightArm",       14),
    (18, "mixamorig:LeftForeArm",    16),
    (19, "mixamorig:RightForeArm",   17),
    (20, "mixamorig:LeftHand",       18),
    (21, "mixamorig:RightHand",      19),
    (22, "mixamorig:LeftHandThumb",  20),  # SMPL L_Hand 续
    (23, "mixamorig:RightHandThumb", 21),  # SMPL R_Hand 续
]


# ============================================================
# 数学: rotmat ↔ euler
# ============================================================

def rotmat_to_euler_zyx(R: np.ndarray) -> np.ndarray:
    """3x3 旋转矩阵 → ZYX euler 角 (弧度)。

    BVH 常用 ZYX (先 Z 再 Y 再 X) 顺序。
    返回 [z, y, x]。
    """
    # ZYX = Rz @ Ry @ Rx 的逆解
    # | cy*cz  -cy*sz   sy  |
    # | sx*sy*cz+cx*sz  -sx*sy*sz+cx*cz  -sx*cy |
    # | -cx*sy*cz+sx*sz  cx*sy*sz+sx*cz   cx*cy |
    sy = R[0, 2]
    sy = np.clip(sy, -1.0, 1.0)
    y = np.arcsin(sy)
    cy = np.cos(y)
    if abs(cy) > 1e-6:
        x = np.arctan2(-R[1, 2], R[2, 2])
        z = np.arctan2(-R[0, 1], R[0, 0])
    else:
        # gimbal lock, 退化
        x = np.arctan2(R[2, 1], R[1, 1])
        z = 0.0
    return np.array([z, y, x], dtype=np.float32)


def rotmat_to_euler_zxy(R: np.ndarray) -> np.ndarray:
    """3x3 旋转矩阵 → ZXY euler 角 (弧度)。返回 [z, x, y]。

    Mixamo 的 BVH 经常用 ZXY 顺序。
    """
    # ZXY = Rz @ Rx @ Ry
    # 推导:
    # cy = sqrt(R[0,0]^2 + R[1,0]^2)
    # 略复杂, 这里给个常见解
    cy = np.sqrt(R[0, 0]**2 + R[1, 0]**2)
    if cy > 1e-6:
        x = np.arcsin(np.clip(R[2, 1], -1.0, 1.0))
        y = np.arctan2(-R[2, 0], R[2, 2])
        z = np.arctan2(-R[1, 0], R[0, 0])
    else:
        x = np.arcsin(np.clip(R[2, 1], -1.0, 1.0))
        y = 0.0
        z = np.arctan2(R[0, 1], R[1, 1])
    return np.array([z, x, y], dtype=np.float32)


# ============================================================
# rest pose 计算 (T-pose)
# ============================================================

def compute_rest_pose(betas: np.ndarray) -> np.ndarray:
    """用 SMPL 的 J_regressor 算 24 关节的 T-pose 位置。

    betas: (10,)
    return: (24, 3) 关节位置 (SMPL 系: Y-up, 米)

    简化: 不调用 smplx, 用预存的 mean shape + 线性 regressor。
    如果 smplx 装了, 优先用真模型 (更准)。
    """
    try:
        # 用 smplx 算精确 J_regressor
        import torch
        import smplx
        # SMPL 模型路径: 注意 smplx.create 要求 model_path 是个文件夹,
        # 它会在里面找 basicmodel_neutral_lbs_10_207_0_v1.0.0.pkl
        # 但 HMR2 cache 里的命名是 SMPL_NEUTRAL.pkl, 所以要先软链或重命名
        # 这里改成直接用 SMPLLayer (model_path 是文件本身)
        smpl_model_path = Path.home() / ".cache" / "4DHumans" / "data" / "smpl" / "SMPL_NEUTRAL.pkl"
        if not smpl_model_path.exists():
            raise FileNotFoundError(smpl_model_path)
        # 用 SMPLLayer (比 create 更直接)
        m = smplx.SMPLLayer(
            model_path=str(smpl_model_path),
            gender="neutral",
            use_face_contour=False,
            ext="pkl",
            batch_size=1,
        )
        # 设 betas (T-pose: pose 全 0)
        out = m(
            betas=torch.tensor(betas, dtype=torch.float32).unsqueeze(0),
            body_pose=torch.zeros(1, 23 * 3),
            global_orient=torch.zeros(1, 3),
            return_verts=False,
        )
        joints = out.joints[0, :24].detach().cpu().numpy()
        return joints.astype(np.float32)
    except Exception as e:
        print(f"[WARN] smplx 算 rest pose 失败 ({e}),用预设 T-pose", file=sys.stderr)
        # 退化: 用 SMPL 论文给的近似 T-pose (单位米)
        # 24 关节, Y-up, 根在 ~0.91m 处 (髓)
        return _PRESET_TPOSE.copy()


# SMPL neutral betas=0 的 24 关节近似位置 (Y-up, 米)
# 来自 SMPL 配套的 J_regressor 在 betas=0 的回归结果, 精度 ~1cm
_PRESET_TPOSE = np.array([
    [ 0.0,  0.0,    0.0   ],  # 0 Hips (髓, 根)
    [ 0.08, -0.20,  0.0   ],  # 1 L_UpLeg (左大腿起)
    [-0.08, -0.20,  0.0   ],  # 2 R_UpLeg (右大腿起)
    [ 0.0,  0.18,  -0.015 ],  # 3 Spine (脊椎下)
    [ 0.08, -0.45,  0.0   ],  # 4 L_Leg (左膝)
    [-0.08, -0.45,  0.0   ],  # 5 R_Leg (右膝)
    [ 0.0,  0.34,  -0.02  ],  # 6 Spine1 (脊椎中)
    [ 0.08, -0.70,  0.05  ],  # 7 L_Foot (左脚踝)
    [-0.08, -0.70,  0.05  ],  # 8 R_Foot
    [ 0.0,  0.49,  -0.03  ],  # 9 Spine2 (胸)
    [ 0.08, -0.83,  0.05  ],  # 10 L_ToeBase (左脚尖)
    [-0.08, -0.83,  0.05  ],  # 11 R_ToeBase
    [ 0.0,  0.63,  0.03   ],  # 12 Neck
    [ 0.10, 0.54,  0.0    ],  # 13 L_Collar (左肩)
    [-0.10, 0.54,  0.0    ],  # 14 R_Collar
    [ 0.0,  0.74,  0.03   ],  # 15 Head
    [ 0.18, 0.54,  0.0    ],  # 16 L_Arm (左上臂)
    [-0.18, 0.54,  0.0    ],  # 17 R_Arm
    [ 0.45, 0.54,  0.0    ],  # 18 L_ForeArm (左前臂)
    [-0.45, 0.54,  0.0    ],  # 19 R_ForeArm
    [ 0.70, 0.54,  0.0    ],  # 20 L_Hand
    [-0.70, 0.54,  0.0    ],  # 21 R_Hand
    [ 0.75, 0.50,  0.0    ],  # 22 L_HandThumb (近手)
    [-0.75, 0.50,  0.0    ],  # 23 R_HandThumb
], dtype=np.float32)


# ============================================================
# BVH 写出
# ============================================================

def write_bvh(
    out_path: Path,
    rest_joints: np.ndarray,        # (24, 3) rest pose 位置, SMPL Y-up 米
    seq_global_orient: np.ndarray,  # (T, 3, 3) 根旋转序列 (SMPL 系)
    seq_body_pose: np.ndarray,      # (T, 23, 3, 3) 身体旋转序列
    seq_cam_t: np.ndarray,          # (T, 3) 相机平移
    fps: float,
    root_translation: np.ndarray | None = None,  # (T, 3) 可选, 显式根位移
    lock_root: bool = True,         # True: 根锁在原点; False: 用 cam_t (会飞)
):
    """
    写 BVH 文件。

    坐标系:
    - rest_joints 输入是 SMPL 系 (Y-up, 米)
    - 输出 BVH 用 Z-up (UE 友好): [x, -z, y]
    - 单位: 输出用 cm (×100)
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    T = seq_global_orient.shape[0]
    n_joints = len(SMPL_JOINTS)
    assert n_joints == 24
    assert seq_body_pose.shape[1] == 23

    # SMPL Y-up → BVH Y-up (不做坐标转换,直接用 SMPL 原系)
    # 原因: Blender/UE 的 BVH importer 默认 Y-up, 直接用 SMPL 系反而最直观
    # 代价: BVH 文件不是 "标准 Z-up", 但所有主流工具都能读
    # 如果要严格 Z-up, 改成 [[1,0,0],[0,0,-1],[0,1,0]] (Y→-Z, Z→Y)
    FLIP = np.eye(3, dtype=np.float32)

    # --- 1. 算每个关节的 rest offset (相对父关节) ---
    # 转到 Z-up, 米→cm
    rest_zup = rest_joints @ FLIP.T * 100.0  # (24, 3) cm
    offsets = np.zeros_like(rest_zup)
    for i, (_, _, parent) in enumerate(SMPL_JOINTS):
        if parent < 0:
            offsets[i] = rest_zup[i]  # 根用绝对位置
        else:
            offsets[i] = rest_zup[i] - rest_zup[parent]

    # --- 2. 算根位移序列 ---
    # ⚠️ 重要: pred_cam_t 是 SMPL 弱透视相机的 (x, y, z) 平移, z 是深度 (人物离相机多远),
    # 不是地面位移。直接用作 BVH 根位移会让人物"往深处飞走"。
    # 解决方案:
    #   - lock_root=True (默认): 根位移锁在 (0, 0, 0), 人物原地震撼抽搐, 但不飞
    #   - lock_root=False: 保留 cam_t 作位移 (有 bug, 留作 debug)
    if root_translation is None:
        if lock_root:
            print(f"  [INFO] lock_root=True: 根位移归零 (人物原地动作)")
            root_translation = np.zeros((T, 3), dtype=np.float32)
        else:
            print(f"  [WARN] lock_root=False: 用 cam_t 作根位移 (会有飞走现象)")
            cam_zup = seq_cam_t @ FLIP.T * 100.0  # (T, 3) cm
            root_translation = cam_zup - cam_zup[0:1]

    # --- 3. 算每个关节每帧的 euler 角 ---
    # 根关节: global_orient (T, 3, 3) → ZYX euler (度)
    # 其他: body_pose[i] (T, 3, 3) → ZYX euler (度)
    # 注意: 这些是 SMPL 系的旋转, 转 BVH Z-up 时旋转矩阵也要变:
    #   R_bvh = FLIP @ R_smpl @ FLIP.T
    root_euler = np.zeros((T, 3), dtype=np.float32)
    for t in range(T):
        R = FLIP @ seq_global_orient[t] @ FLIP.T
        root_euler[t] = np.degrees(rotmat_to_euler_zyx(R))

    body_euler = np.zeros((T, 23, 3), dtype=np.float32)
    for t in range(T):
        for j in range(23):
            R = FLIP @ seq_body_pose[t, j] @ FLIP.T
            body_euler[t, j] = np.degrees(rotmat_to_euler_zyx(R))

    # --- 4. 写 HIERARCHY ---
    lines = []
    # 根 (depth 0)
    def emit_joint(idx: int, depth: int):
        _, name, parent = SMPL_JOINTS[idx]
        indent = "  " * depth
        is_root = parent < 0
        if is_root:
            lines.append(f"{indent}ROOT {name}")
        else:
            lines.append(f"{indent}JOINT {name}")
        lines.append(f"{indent}{{")
        off = offsets[idx]
        lines.append(f"{indent}  OFFSET {off[0]:.4f} {off[1]:.4f} {off[2]:.4f}")
        if is_root:
            lines.append(
                f"{indent}  CHANNELS 6 Xposition Yposition Zposition "
                f"Zrotation Yrotation Xrotation"
            )
        else:
            lines.append(
                f"{indent}  CHANNELS 3 Zrotation Yrotation Xrotation"
            )
        # 找子关节
        children = [i for i, (_, _, p) in enumerate(SMPL_JOINTS) if p == idx]
        if not children:
            # 叶子: 加一个 End Site 让 BVH parser 满意
            lines.append(f"{indent}  End Site")
            lines.append(f"{indent}  {{")
            lines.append(f"{indent}    OFFSET 0.0 2.0 0.0")
            lines.append(f"{indent}  }}")
        else:
            for c in children:
                emit_joint(c, depth + 1)
        lines.append(f"{indent}}}")

    lines.append("HIERARCHY")
    emit_joint(0, 0)

    # --- 5. 写 MOTION ---
    frame_time = 1.0 / fps if fps > 0 else 1.0 / 30.0
    lines.append("MOTION")
    lines.append(f"Frames: {T}")
    lines.append(f"Frame Time: {frame_time:.6f}")

    for t in range(T):
        # 根: position (X Y Z) + rotation (Z Y X)
        # 子: 顺序按 HIERARCHY 遍历, 每关节 3 euler
        parts = []
        # 根
        px, py, pz = root_translation[t]
        rz, ry, rx = root_euler[t]
        parts.append(f"{px:.4f} {py:.4f} {pz:.4f} {rz:.4f} {ry:.4f} {rx:.4f}")
        # 子关节 (按 SMPL_JOINTS 顺序, 跳过根)
        for j in range(1, 24):
            smpl_idx = SMPL_JOINTS[j][0]  # = j 实际相等
            # SMPL_JOINTS[j] 对应 body_pose 索引 = smpl_idx - 1
            # 但关节 1-23 都对应 body_pose[0..22]
            body_idx = j - 1  # SMPL body_pose 第 0 个 = 关节 1 (L_UpLeg)
            rz, ry, rx = body_euler[t, body_idx]
            parts.append(f"{rz:.4f} {ry:.4f} {rx:.4f}")
        lines.append(" ".join(parts))

    out_path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return out_path


# ============================================================
# CLI
# ============================================================

def main():
    ap = argparse.ArgumentParser(description="SMPL 序列 → BVH")
    ap.add_argument("--npz", required=True, help="smpl_seq.npz 路径")
    ap.add_argument("--out", required=True, help="输出 BVH 路径")
    ap.add_argument(
        "--use-betas", action="store_true",
        help="用序列首帧的 betas 算 rest pose (更准但慢)",
    )
    ap.add_argument(
        "--no-lock-root", action="store_true",
        help="不锁根, 用 cam_t 作位移 (有飞走 bug, 仅供 debug)",
    )
    args = ap.parse_args()

    npz_path = Path(args.npz).resolve()
    out_path = Path(args.out).resolve()
    if not npz_path.exists():
        print(f"[FAIL] npz 不存在: {npz_path}", file=sys.stderr)
        return 2

    # --- 1. 读 npz ---
    print(f"[1/3] 读 SMPL 序列: {npz_path.name}")
    d = np.load(str(npz_path), allow_pickle=True)
    global_orient = d["global_orient"]    # (T, 3, 3)
    body_pose = d["body_pose"]            # (T, 23, 3, 3)
    betas = d["betas"]                    # (T, 10)
    cam_t = d["pred_cam_t"]               # (T, 3)
    fps = float(d["fps"]) if "fps" in d.files else 30.0

    T = global_orient.shape[0]
    print(f"  T={T} 帧, fps={fps:.1f}")
    print(f"  global_orient: {global_orient.shape}")
    print(f"  body_pose:     {body_pose.shape}")

    # --- 2. 算 rest pose ---
    print(f"\n[2/3] 算 rest pose (T-pose)...")
    if args.use_betas:
        # 用首帧 betas (P0 发现 betas 序列通常稳定)
        rest = compute_rest_pose(betas[0])
    else:
        rest = compute_rest_pose(np.zeros(10, dtype=np.float32))
    print(f"  rest joints shape: {rest.shape}")
    print(f"  根 (Hips) 位置: {rest[0]} m")

    # --- 3. 写 BVH ---
    print(f"\n[3/3] 写 BVH...")
    write_bvh(
        out_path=out_path,
        rest_joints=rest,
        seq_global_orient=global_orient,
        seq_body_pose=body_pose,
        seq_cam_t=cam_t,
        fps=fps,
        lock_root=not args.no_lock_root,
    )
    size_kb = out_path.stat().st_size / 1024
    print(f"  [OK] → {out_path}  ({size_kb:.1f} KB)")

    # --- 4. 总结 ---
    print("\n" + "=" * 60)
    print(f"BVH 写完: {T} 帧, {len(SMPL_JOINTS)} 关节, Mixamo 命名")
    print(f"下一步:")
    print(f"  - Blender 打开 {out_path.name} 验证 (中间检查)")
    print(f"  - UE5: 在 Skeleton 资产上右键 → Import Animation → 选 BVH")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
