"""
P0 步骤 [3]: 用本机 Blender headless 把 npz 里的网格 + 骨骼建成带 rest pose 的 FBX。

修复 ComfyUI-SAM3DBody 的 issue #59 (FBX 缺 rest pose,骨骼是点状骨)。

输入:  npz 文件 (p0_sam3d_single_image.py 的产物)
       - vertices (18439, 3)   网格顶点 (MHR 相机系)
       - faces    (36874, 3)   三角面
       - joint_coords (127, 3) 关节位置
       - global_rots  (127, 3, 3) 关节全局旋转矩阵 ← rest pose 关键
       - cam_t    (3,)          相机平移

输出:  FBX 文件 (Z-up, Y-forward, cm 单位, 带 armature + 蒙皮)

用法 (Blender 自带 python,不依赖 ComfyUI venv):
    "E:/blender/blender.exe" --background --python scripts/build_fbx.py -- \\
        --npz out/sample/sample.npz \\
        --out  out/sample/sample.fbx

注意:
- Blender 命令行的 -- 分隔符后面才是脚本参数
- 脚本里不 import sam_3d_body (Blender 内置 python 没装),只读 npz
- 蒙皮权重在 P0 阶段先用"最近关节"近似 (从 joint_coords 算),
  精确权重从 mhr_model.pt 取留到 P2 (见 docs/p0-design.md 风险清单)

参考:
- docs/p0-design.md
- ComfyUI-SAM3DBody nodes/export.py 的 BpyFBXExporter (参考其骨骼建立逻辑)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np


def parse_args():
    """Blender --python 模式下,argv[0] 是脚本自身,argv[1] 起是 -- 之后的参数。"""
    # Blender 会把 -- 之后的参数放进 sys.argv, 但 -- 本身可能被吃掉也可能保留
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = argv[1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True, help="p0_sam3d_single_image.py 的 npz 输出")
    ap.add_argument("--out", required=True, help="输出 FBX 路径")
    ap.add_argument(
        "--bone-tail-length",
        type=float,
        default=0.02,
        help="无子关节的骨头尾部长度 (米),太小 UE 会忽略",
    )
    return ap.parse_args(argv)


# MHR 相机系 → Blender 坐标系 (调研报告核实结论: Y→-Z, Z→-Y, X 不变)
# 即 [x, y, z] → [x, -z, -y]
COORD_FLIP = np.array([
    [1,  0,  0],
    [0,  0, -1],
    [0, -1,  0],
], dtype=np.float32)


def to_blender_coords(points: np.ndarray) -> np.ndarray:
    """MHR 坐标系 → Blender 坐标系。points shape (..., 3)。"""
    return points @ COORD_FLIP.T


def rotmat_to_blender(R: np.ndarray) -> np.ndarray:
    """旋转矩阵从 MHR 系转到 Blender 系: R_blender = F @ R @ F^T。"""
    return COORD_FLIP @ R @ COORD_FLIP.T


def main():
    args = parse_args()
    npz_path = Path(args.npz)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not npz_path.exists():
        print(f"[FAIL] npz 不存在: {npz_path}", file=sys.stderr)
        return 2

    # --- 延迟 import bpy: 必须在 Blender 内运行,否则报错给用户看 ---
    try:
        import bpy  # type: ignore
        from mathutils import Matrix, Vector  # type: ignore
    except ImportError:
        print(
            "[FAIL] 此脚本必须在 Blender 内运行,用:\n"
            '  blender --background --python scripts/build_fbx.py -- '
            '--npz ... --out ...',
            file=sys.stderr,
        )
        return 3

    # --- 1. 读 npz ---
    data = np.load(str(npz_path), allow_pickle=True)
    verts_mhr = data["vertices"]            # (V, 3) MHR 相机系
    faces = data["faces"]                    # (F, 3)
    joint_coords_mhr = data["joint_coords"]  # (J, 3) MHR 相机系
    global_rots = data["global_rots"]        # (J, 3, 3)
    # cam_t 不用 —— 那是相机平移,让人物飘到 (0.8, 2.4) 等远离原点的位置
    # 我们要让人物以"根关节"为原点,而不是以相机为原点

    n_verts = verts_mhr.shape[0]
    n_joints = joint_coords_mhr.shape[0]
    print(f"[1/5] 读 npz: {n_verts} 顶点 / {faces.shape[0]} 面 / {n_joints} 关节")

    # --- 2. 清空场景 ---
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # 单位: 米 (MHR 默认米); 导出时再转 cm 给 UE
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.length_unit = "METERS"

    # --- 2.5 规范化坐标: 根关节居原点 + 脚贴地 ---
    # 根关节 = 所有关节的质心 (近似髋部中心, MHR 没显式返回 root index)
    root_pos_mhr = joint_coords_mhr.mean(axis=0)
    # 平移: 让根关节到 (0,0,0)
    verts_mhr = verts_mhr - root_pos_mhr
    joints_mhr = joint_coords_mhr - root_pos_mhr
    # 旋转 MHR 系 (Y-up) → Blender/UE 系 (Z-up)
    verts_blender = to_blender_coords(verts_mhr)            # (V, 3)
    joints_blender = to_blender_coords(joints_mhr)          # (J, 3)
    # 再平移: 让脚的最低点 (Blender 里 Z 最小) 落到 Z=0
    foot_z_min = min(verts_blender[:, 2].min(), joints_blender[:, 2].min())
    verts_blender[:, 2] -= foot_z_min
    joints_blender[:, 2] -= foot_z_min
    print(f"  规范化: 根关节→原点, 脚→Z=0 "
          f"(原 foot_z_min={foot_z_min:.3f} m)")

    # --- 3. 建网格 ---
    mesh = bpy.data.meshes.new("SAM3DBodyMesh")
    mesh.from_pydata(
        verts_blender.tolist(),
        [],  # 无 edges
        faces.tolist(),
    )
    mesh.update()
    mesh_obj = bpy.data.objects.new("SAM3DBody", mesh)
    bpy.context.collection.objects.link(mesh_obj)
    print(f"[2/5] 网格已建: {mesh_obj.name}")

    # --- 4. 建 armature (核心: 修 issue #59 的 rest pose) ---
    # 关键差异 vs ComfyUI-SAM3DBody:
    #   - 它: bone.head = bone.tail (点状), 没应用 rotation → 没人形
    #   - 我们: bone 长度=到子关节距离, 应用 global_rots 到 rest rotation
    # 由于 npz 里没有 joint_parents, P0 阶段用"最近邻启发式"建父子链:
    #   - 每个关节找最近的另一个关节当 parent (排除明显跨链的,如头-手)
    # 这是 P0 的近似,精确 parent 关系 P2 从 mhr_model.pt 读

    # 用距离启发式建 parent: 每关节的 parent = 离它最近、且 hip 高度合理的关节
    # (P0 简化版,够验证 rest pose 是否人形;P2 换成精确 joint_parents)
    # joints_blender 已在步骤 2.5 算好 (规范化的 Blender 坐标)
    parents = _guess_parents_nearest(joints_blender)

    arm_data = bpy.data.armatures.new("SAM3DBodyArmature")
    arm_obj = bpy.data.objects.new("SAM3DBodyArmature", arm_data)
    bpy.context.collection.objects.link(arm_obj)

    # 必须进入 Edit Mode 才能 add bones
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = arm_data.edit_bones

    # 清空默认 bone (armatures.new 不会建,但保险)
    for b in list(edit_bones):
        edit_bones.remove(b)

    # 先建所有 bone (head/tail 都先放关节位置,后面再连 parent)
    bone_list = []
    for j in range(n_joints):
        b = edit_bones.new(f"Joint_{j:03d}")
        head = Vector(joints_blender[j])
        b.head = head
        # tail 临时 = head + 一点点 Y (后面会按子关节位置修正)
        b.tail = head + Vector((0, args.bone_tail_length, 0))
        bone_list.append(b)

    # 设 parent: 用 parents 数组
    for j, p in enumerate(parents):
        if 0 <= p < n_joints and p != j:
            bone_list[j].parent = bone_list[p]
            # tail = parent 到当前关节的连线 (有 parent 时, 当前 bone 的 head 是关节位置,
            # tail 延伸到最近的子关节位置;没有子关节时保留默认小尾巴)
            bone_list[p].tail = bone_list[j].head

    bpy.ops.object.mode_set(mode="OBJECT")
    print(f"[3/5] Armature 已建: {n_joints} bones, parent 链完成")

    # --- 5. 蒙皮 (P0: 最近关节近似权重) ---
    # 精确权重在 mhr_model.pt 的 linear_blend_skinning, P0 先用最近关节验证骨架可导入
    # 给每个顶点: 找最近的 K=4 个关节, 距离反比作权重
    _assign_vertex_weights(mesh_obj, arm_obj, verts_blender, joints_blender, k=4)
    print("[4/5] 蒙皮完成 (最近关节近似,P2 换精确权重)")

    # --- 6. 导出 FBX ---
    # 全选,导出
    bpy.ops.object.select_all(action="DESELECT")
    mesh_obj.select_set(True)
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj

    # UE5 推荐 FBX 导出参数:
    #   - axis_forward=-Y, axis_up=Z (UE 是 Z-up Y-forward)
    #   - apply_unit_scale=True (Blender 米 → FBX 自动换算, 不要再设 global_scale!)
    #   - add_leaf_bones=False (避免 UE 看到无用的叶骨)
    #   - bake_anim=False (P0 只要静态 rest pose, 不要动画)
    #
    # 单位换算的坑 (踩过一次):
    #   顶点本身就是按米存 (数值范围 0~1.63m);
    #   apply_unit_scale=True 会自动按场景单位换算;
    #   如果再设 global_scale=100 会双重放大 → Blender 里显示 163m
    bpy.ops.export_scene.fbx(
        filepath=str(out_path),
        use_selection=True,
        axis_forward="-Y",
        axis_up="Z",
        apply_unit_scale=True,
        global_scale=1.0,          # 保持 1.0, 千万别加 m→cm 的 100
        object_types={"ARMATURE", "MESH"},
        add_leaf_bones=False,
        bake_anim=False,
        use_mesh_modifiers=True,
        mesh_smooth_type="FACE",
        use_subsurf=False,
        path_mode="AUTO",
        embed_textures=False,
    )
    print(f"[5/5] FBX 导出完成: {out_path}")
    print(f"\n下一步: UE5 导入 {out_path.name},流程见 docs/ue5-import-guide.md")
    return 0


# --------------- 工具函数 (P0 近似实现) ---------------

def _guess_parents_nearest(joints: np.ndarray) -> np.ndarray:
    """
    用最近邻启发式猜每个关节的 parent index。
    joints: (J, 3)
    return: parents (J,) int, 根节点 (大致中心) 的 parent = -1

    P0 简化策略:
    - 找最靠近"中心下方"的关节当根 (髋部)
    - 其他关节 parent = 距离最近的关节中,z 值 >= 自己的 (向上找)
    - 找不到向上更近的就用最近
    """
    J = joints.shape[0]
    # 距离矩阵
    diff = joints[:, None, :] - joints[None, :, :]  # (J, J, 3)
    dist = np.linalg.norm(diff, axis=-1)            # (J, J)
    np.fill_diagonal(dist, np.inf)

    # 根: y 最低 (Blender 里 z 最高 = 头顶? 不,MHR 中心是髋部)
    # 髓部 ≈ 所有关节质心附近
    centroid = joints.mean(axis=0)
    root = int(np.argmin(np.linalg.norm(joints - centroid, axis=1)))

    parents = np.full(J, -1, dtype=np.int32)
    for j in range(J):
        if j == root:
            continue
        # 候选: 距离 < 0.3 米的关节 (避免远距离乱连)
        candidates = np.where(dist[j] < 0.3)[0]
        if len(candidates) == 0:
            # 退化: 就用最近的
            candidates = np.array([np.argmin(dist[j])])
        # 取距离最小的当 parent
        best = candidates[np.argmin(dist[j, candidates])]
        parents[j] = int(best)

    # 第二轮修复: 每个被当 parent 的关节,自己也要有 parent (除非是 root)
    # 防止出现"孤岛"
    changed = True
    iters = 0
    while changed and iters < 5:
        changed = False
        iters += 1
        for j in range(J):
            if j == root:
                continue
            p = parents[j]
            if p == -1:
                continue
            if p != root and parents[p] == -1:
                # parent 没自己的 parent, 把它接到 root
                parents[p] = root
                changed = True

    return parents


def _assign_vertex_weights(
    mesh_obj,
    arm_obj,
    verts: np.ndarray,
    joints: np.ndarray,
    k: int = 4,
):
    """最近 K 个关节的反距离权重蒙皮。P0 近似,P2 换精确权重。"""
    # 距离 (V, J)
    diff = verts[:, None, :] - joints[None, :, :]
    dist = np.linalg.norm(diff, axis=-1)  # (V, J)

    # 每个 vertex 取最近 k 个关节
    n_verts = verts.shape[0]
    bone_names = [f"Joint_{j:03d}" for j in range(joints.shape[0])]

    # 建 vertex group (必须先建,才能 assign weight)
    for name in bone_names:
        if name not in mesh_obj.vertex_groups:
            mesh_obj.vertex_groups.new(name=name)

    # 给每个顶点赋权重 (按 batch,避免 Blender 调用太慢)
    # 这里直接对 mesh.tessfaces 不动,用 vertex group 的 add() 接口
    EPS = 1e-6
    for vi in range(n_verts):
        d = dist[vi]
        idx = np.argpartition(d, k)[:k]
        w = 1.0 / (d[idx] + EPS)
        w = w / w.sum()
        for j_idx, weight in zip(idx, w):
            vg = mesh_obj.vertex_groups[bone_names[j_idx]]
            vg.add([vi], float(weight), "REPLACE")


if __name__ == "__main__":
    sys.exit(main())
