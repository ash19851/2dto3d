# UE5 导入手册：把 P0 的 FBX 绑到 Manny/Quinn

> 状态：**待 P0 实测验证**。本文档写好标准流程，等 P0 的 FBX 出来后照着跑一遍、记录坑。
> 适用：UE 5.4.4（本机 `E:\unreal\UE_5.4`）
> 参考：调研报告 §2 环②③

## 前置准备

1. P0 产出：`out/<name>/<name>.fbx`（带 127 bone armature + 蒙皮 + rest pose）
2. UE 项目打开，准备一个 Manny 或 Quinn 角色

## 步骤 1：导入 FBX

1. Content Browser → 右键 → Import To → 选 `out/<name>/<name>.fbx`
2. FBX Import Options 按下表设：

| 选项 | 值 | 原因 |
|---|---|---|
| Mesh | ✓（如果要网格）| P0 先验证骨骼，可只导 Skeleton |
| Skeleton | （新建）| 第一次导入会自动建 Skeleton 资产 |
| Import Mesh | ✓ | |
| Skeletal Mesh | ✓ | |
| **Import Animations** | ✗ | P0 只验证静态 rest pose，无动画 |
| Animation Length | - | |
| **Convert Scene** | ✓ | 把 FBX 的米/cm 统一到 UE 的 cm |
| **Force Front XAxis** | ✗ | MHR 默认面朝 +Y，UE Manny 也朝 +Y，别强制 +X |
| **Import Transforms** | ✓ | build_fbx.py 已规范化坐标（根→原点、脚→Z=0），开启这个保险 |
| **Transform Vertex to Import** | ✗ | |
| Normal Import Method | Compute Normals | |

3. 导入后**第一件事：双击打开 Skeletal Mesh**，看是否是人形 A-pose
   - **如果不是**（骨骼乱七八糟）→ 回去检查 `build_fbx.py` 的 rest pose 逻辑
   - **如果是**（站着的人）→ 进步骤 2

## 步骤 2：建 IK Rig（源 + 目标）

P0 的目标是验证"FBX 进 UE 后能被重定向"，最小验证用 IK Rig。

### 2.1 源 IK Rig（P0 的 FBX 骨架）
1. Content Browser → 右键 → Animation → IK Rig → 命名 `IKR_SAM3DBody`
2. 打开它，左侧选 root bone → **Set Retarget Root** （选 `Joint_000` 或髋部）
3. **关键：MHR 的 127 bone 太多了，UE 只关心主链**
   - 在左侧 bone tree 挑出主链（脊柱/四肢），各自 Add Bone Chain
   - 命名约定：`body` / `leg_left` / `leg_right` / `arm_left` / `arm_right` / `head`
   - 主链 bone 名（参考 SAM3DBody 70 keypoint 列表，挑对应 Joint_xxx）：
     ```
     body:    Joint_??? (髋) → Joint_??? (脊椎1) → Joint_??? (脊椎2) → Joint_??? (颈) → Joint_??? (头)
     leg_*:   髋 → 大腿 → 小腿 → 脚 → 脚尖
     arm_*:   肩 → 上臂 → 前臂 → 手 → 中指尖
     ```
   - 实际 bone 编号待 P0 跑通后填进 `docs/bone-mapping-mhr-to-mixamo.md`

### 2.2 目标 IK Rig（UE5 Manny）
1. 同样新建 `IKR_Manny`
2. 用 Manny 骨架（`SK_Mannequin_Skeleton`）
3. 加同样的链：`body` / `leg_left` / `leg_right` / `arm_left` / `arm_right` / `head`
4. **链名必须和源 IK Rig 完全一致**，否则重定向映射不上

## 步骤 3：IK Retargeter

1. Content Browser → 右键 → Animation → IK Retargeter → 选 `IKR_SAM3DBody` 作源
2. 打开后，右上角 Target 选 `IKR_Manny`
3. 自动映射链（同名的会自动连）→ 检查每条链
4. **Preview** 看 Manny 是否跟着源骨架的 rest pose 摆出对应姿态
5. 如果有动画（P1 才有）：File → Export Selected Animations → FBX

## 步骤 4：验证（P0 通过标准）

P0 成功的判定（按重要度排序）：

- [ ] FBX 能导入 UE，不报骨骼错误
- [ ] 双击 Skeletal Mesh 看到人形 rest pose（不是乱码骨架）
- [ ] 能建 IK Rig 并标记主链
- [ ] IK Retargeter 能把 rest pose 投到 Manny
- [ ] Manny 至少大体姿势对（站立/手臂位置合理）

只要前 3 项通过，就算 **P0 验证通过**——证明"FBX 进 UE 做 IK 重定向"这条链路成立。
后两项的精细度是 P1/P2 的事。

## 常见坑（预期）

| 现象 | 原因 | 修法 |
|---|---|---|
| 导入后角色陷地 | cam_t 没加，或单位错 | 检查 build_fbx.py 的 `apply_unit_scale` |
| 角色面朝错方向 | MHR 默认 +Y，但 FBX 轴转换没做 | 改 build_fbx.py 的 COORD_FLIP |
| 骨骼全是直线（没人形）| rest pose 没应用（#59 复现）| global_rots 没写进 bone rest rotation |
| IK Rig 主链选不出 bone | 127 bone 名是 `Joint_xxx`，得手动找 | 写一个查找表（docs/bone-mapping）|
| 蒙皮破烂（穿模/拉扯）| 最近关节权重近似不准 | P2 换 mhr_model.pt 的精确权重 |

## 失败回退（按调研报告 §2 退路）

- 若 P0 FBX 完全不可用 → 退路 A：只导入网格，用 UE Control Rig 手动绑骨骼
- 若时间不够 → 退路 B：P0 只验证"推理能跑、网格能看"，UE 可用推到 P1
