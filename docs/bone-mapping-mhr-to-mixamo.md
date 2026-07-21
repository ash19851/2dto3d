# 骨骼映射：MHR → Mixamo → UE Mannequin

> 状态：**待写** — 依赖 `mhr-skeleton-spec.md` 完成。这是**扩展 #1**的核心交付物，也是整个 B 类管线的最大空白（调研报告 §5）。

## 为什么需要这张表

SAM 3D Body 输出 **MHR**，DeepMotion / Mixamo / UE Manny 都是 **Mixamo 命名**。两套骨骼命名和层级都不同，直接喂 UE 会骨骼不匹配。

> 中间层选 **Mixamo 命名**而非直接对 Mannequin，是因为 Mixamo 命名是行业事实标准，DeepMotion、Rokoko、Blender 的 Rigify 都能对上（调研报告 §6 风险表）。

## Mixamo / Mannequin 主链骨骼命名（参考侧，已知）

| 部位 | Mixamo 名 | UE5 Manny 名 |
|---|---|---|
| 髋（根下）| `mixamorig:Hips` | `pelvis` |
| 脊椎 | `mixamorig:Spine` | `spine_01` |
| 胸 | `mixamorig:Spine1`/`Spine2` | `spine_02`/`spine_03` |
| 颈 | `mixamorig:Neck` | `neck_01` |
| 头 | `mixamorig:Head` | `head` |
| 肩 L/R | `mixamorig:LeftShoulder` | `clavicle_l`/`r` |
| 上臂 L/R | `mixamorig:LeftArm` | `upperarm_l`/`r` |
| 前臂 L/R | `mixamorig:LeftForeArm` | `lowerarm_l`/`r` |
| 手 L/R | `mixamorig:LeftHand` | `hand_l`/`r` |
| 大腿 L/R | `mixamorig:LeftUpLeg` | `thigh_l`/`r` |
| 小腿 L/R | `mixamorig:LeftLeg` | `calf_l`/`r` |
| 脚 L/R | `mixamorig:LeftFoot` | `foot_l`/`r` |

> L/R 在 UE Mannequin 里靠后缀 `_l`/`_r`，Mixamo 靠 `Left`/`Right` 前缀。

## MHR 关节名（左侧待填）

待 `mhr-skeleton-spec.md` 完成后填入。

| MHR 名 | Mixamo 名 | UE Manny 名 | 备注 |
|---|---|---|---|
| ? | `mixamorig:Hips` | `pelvis` | |
| ? | `mixamorig:Spine` | `spine_01` | |
| ... | ... | ... | |

## 手指映射（扩展 #4 相关）

SAM3DBody 有手指，Mixamo 标准骨骼也有手指，UE MetaHuman 手指命名不同（`index_01_l` 等）。这一块留到扩展 #4 一起做。

## 实现形态

- **首选**：`scripts/mhr_to_mixamo.py`（纯 Python + numpy，依赖 MHR 定义文件）
- **次选**：`nodes/mhr_to_mixamo.py`（ComfyUI 自定义节点，包一层）
- 都依赖本表的数据化版本（YAML/JSON）
