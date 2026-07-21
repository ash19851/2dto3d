# P0 设计：SAM3DBody 单图 → 带骨骼 FBX → UE5

> 状态：**已设计，待实现**
> 目标：跑通"一张人像图 → 带骨骼/蒙皮的 FBX → 进 UE5 IK Retargeter"的最短链路。
> 调研报告 §7 把这步估为"半天"，实测后修正。

## 环境核实结论（2026-07-21）

- 复用 ComfyUI 的 venv：`E:\qiuyecomfyui\ComfyUI-aki-v3\venv\Scripts\python.exe`（torch 2.9.1+cu128、CUDA 可用）
- 本机 ComfyUI **未安装** ComfyUI-SAM3DBody 节点包
- Blender 5.1.2 在 `E:\blender\blender.exe`
- UE 5.4.4 在 `E:\unreal\UE_5.4`

## 关键约束（调研后修正）

原以为 P0 只需"调 SAM3DBody 官方接口 + ExportFBX"，核实后发现 **3 个硬伤必须绕过**：

| 问题 | 来源 | 影响 |
|---|---|---|
| 官方仓库**没有 FBX 导出** | sam-3d-body 源码 grep 结果 | 只能用 trimesh 写 PLY/OBJ/GLB |
| ComfyUI-SAM3DBody 的 FBX **缺 rest pose** | issue #59，骨骼 head==tail，未应用 global_rot 到 rest | 导入 UE 不是人形骨架，无法 IK 重定向 |
| bpy wheel 在 Win + Py3.12 装不上 | issue #35 | 不能 `pip install bpy`，必须用本机 Blender headless |

**结论**：P0 必须自己写"用本机 Blender headless 导出带 rest pose 的 FBX"这一步。

## P0 数据流（修正版）

```
input.jpg
  │
  ├─ [1] SAM3DBody 推理（ComfyUI venv）
  │     └→ pred_vertices (18439,3) + pred_global_rots (127,3,3)
  │        + pred_joint_coords (127,3) + joint_parents (127,)
  │        + faces (36874,3) + skin weights (从 mhr_model.pt)
  │     持久化为 out/<name>.npz
  │
  ├─ [2] 转 OBJ（trimesh，纯网格，无骨骼）
  │     └→ out/<name>.obj  （给 Blender 导入用）
  │
  ├─ [3] Blender headless 建 armature + 蒙皮 + 导出 FBX
  │     scripts/build_fbx.py 用 bpy:
  │       - 导入 OBJ
  │       - 按 joint_parents 建 127 bone armature
  │       - **应用 pred_global_rots 到每个 bone 的 rest rotation**（修 #59）
  │       - 用 skin weights 建 vertex groups → 蒙皮
  │       - 导出 FBX（Z-up、Y-forward、cm 单位）
  │     └→ out/<name>.fbx
  │
  └─ [4] UE5 导入 + IK Rig + IK Retargeter（手动验证）
        流程见 docs/ue5-import-guide.md
```

## 脚本清单

| 脚本 | 作用 | Python 环境 |
|---|---|---|
| `scripts/p0_sam3d_single_image.py` | 步骤 [1]+[2]：推理 + 转 OBJ | ComfyUI venv |
| `scripts/build_fbx.py` | 步骤 [3]：Blender headless 建 armature 导 FBX | 本机 Blender 自带 python |
| `scripts/p0_run_all.bat` | 串起来一键跑 | - |
| `scripts/check_env.py` | 环境自检（已完成） | 任意 |

## 待解风险（P0 跑通前无法确定）

- [ ] `pred_global_rots` 是不是直接当 rest rotation 就对——还是需要逆（inverse）？
- [ ] `mhr_model.pt` 里的 skin weights 维度和 pred_vertices 是否对得上（18439 顶点 × 4 权重？）
- [ ] MHR 坐标系 → Blender 坐标系的 `Y→-Z, Z→-Y` flip 应用在顶点还是骨骼？
- [ ] UE 5.4 导入这种"非标准命名"骨骼，IK Rig 能不能手动建链（127 关节太多了，需要挑主链 ~20 个）
- [ ] rest pose 修好后，导入 UE 是否能正确识别 A-pose 人形

## 失败回退路径

如果 P0 的"带骨骼 FBX"走不通（rest pose 修不好 / skin weights 对不上），退而求其次：

- **退路 A**：只出网格 FBX（无骨骼），在 UE 里用 Control Rig 手动绑骨骼——慢但稳。
- **退路 B**：P0 不追求 UE 端可用，只验证"推理能跑、网格能看、骨骼数据有"——把"UE 可用"推到 P1。这是调研报告 §7 原本估计的半天能到的程度。

## 下一步行动

1. ✅ 本设计文档
2. ⏳ 写 `scripts/p0_sam3d_single_image.py`
3. ⏳ 写 `scripts/build_fxb.py`（Blender）
4. ⏳ 写 UE5 导入手册
5. ⏳ 等 ComfyUI 空后实际跑 P0
