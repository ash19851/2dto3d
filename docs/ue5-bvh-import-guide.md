# UE5 BVH 导入 + 重定向手册（P1b 验收）

> 状态：**待你手动验收**
> 测试文件：`out/sample_video/sample_video.bvh`（5.1秒 / 81帧 / 24关节）
> 适用：UE 5.4.4（`E:\unreal\UE_5.4`）

## P1b 验收清单（按这个顺序做）

### 步骤 0：备份当前 UE 项目（可选但推荐）
如果导入出错可能影响 Skeleton 资产，建议在测试项目里做。

---

### 步骤 1：导入 BVH 创建 Skeleton

1. **Content Browser** 右键 → **Import To /...**
2. 选 `D:\glmcodepro\2d转3d\out\sample_video\sample_video.bvh`
3. **FBX Import Options / BVH Options** 按下表设：

| 选项 | 值 | 原因 |
|---|---|---|
| **Mesh** | ❌ 不勾 | BVH 没网格，只要 Skeleton |
| **Animation** | ✓ 勾 | 导入动画 |
| **Skeleton** | （留空 / New）| 第一次会自动建 |
| **Import Mesh** | ❌ | 同上 |
| **Animation Length** | Exported Time | 全部 5.1 秒 |
| **Use Default Sample Rate** | ❌ | 用原 16fps |
| **Custom Sample Rate** | 16 | 和源视频一致 |
| **Convert Scene** | ✓ | 米/cm 统一 |
| **Force Front XAxis** | ❌ | 不要改朝向 |
| **Import Translations** | ✓ | 保留根位移 |
| **Import Rotations** | ✓ | 必选 |

4. 点 **Import All** → **Save**

完成后 Content Browser 里会有：
- `sample_video_Skeleton`（骨骼资产）
- `sample_video_AnimAsset`（动画资产，5.1 秒）

---

### 步骤 2：第一眼检查（双击动画）

双击 `sample_video_AnimAsset`，在 Anim Sequence Editor 里：

- [ ] 能看到**人形骨架**（24 关节，命名 `mixamorig:Hips/LeftArm/...`）
- [ ] 按 ▶ 能播放 5 秒动画
- [ ] 动作和原视频**大体相似**（人是站着的，有动作）

**如果骨架乱七八糟** → 见下"常见坑"。

---

### 步骤 3：建 IK Rig（源骨架）

1. Content Browser 右键 → **Animation → IK Rig** → 命名 `IKR_SMPL`
2. 打开 `IKR_SMPL`，左上角选 Skeleton → 选 `sample_video_Skeleton`
3. 在左侧 bone tree 里**逐个加主链**：

| 链名 | bone 顺序（从父到子）|
|---|---|
| **body** | mixamorig:Hips → Spine → Spine1 → Spine2 → Neck → Head |
| **leg_left** | LeftUpLeg → LeftLeg → LeftFoot → LeftToeBase |
| **leg_right** | RightUpLeg → RightLeg → RightFoot → RightToeBase |
| **arm_left** | LeftShoulder → LeftArm → LeftForeArm → LeftHand |
| **arm_right** | RightShoulder → RightArm → RightForeArm → RightHand |

4. 选中 root bone `mixamorig:Hips` → 右键 **Set Retarget Root**

> **关键**：每条链都要点 "Add Bone Chain" 输入名字，5 条全建好。

---

### 步骤 4：建 IK Rig（目标 = Manny）

1. 你的 UE 项目里要已有 Manny 骨架（`SKM_Manny_Skeleton`）
2. 新建 `IKR_Manny`
3. 同样建 5 条链，bone 名换成 Manny 的：

| 链名 | Manny bone 顺序 |
|---|---|
| **body** | pelvis → spine_01 → spine_02 → spine_03 → neck_01 → head |
| **leg_left** | thigh_l → calf_l → foot_l → ball_l |
| **leg_right** | thigh_r → calf_r → foot_r → ball_r |
| **arm_left** | clavicle_l → upperarm_l → lowerarm_l → hand_l |
| **arm_right** | clavicle_r → upperarm_r → lowerarm_r → hand_r |

4. 选 `pelvis` → Set Retarget Root

> **链名必须和 IKR_SMPL 完全一致**，否则下一步映射不上。

---

### 步骤 5：IK Retargeter

1. Content Browser 右键 → **Animation → IK Retargeter**
2. Source IK Rig 选 `IKR_SMPL`
3. 打开 retargeter，右上角 Target 选 `IKR_Manny`
4. 自动映射（同名链会自动连）
5. 左侧 preview 看 Manny 是否跟着摆出对应姿态

---

### 步骤 6：导出 Manny 动画

1. 在 retargeter 里 **File → Export Selected Animations**
2. 选 sample_video 这条动画
3. 输出 FBX 到 `out/sample_video/sample_video_manny.fbx`

---

### 步骤 7：在 Manny 上播放

1. 准备一个 Manny 蓝图（或直接用 SK_Mannequin）
2. 把导出的动画资产拖到 AnimBP
3. 在视口看 Manny 跟着原视频动作

---

## P1b 验收标准

**最低通过（必达）**：
- [ ] BVH 能导入 UE，不报错
- [ ] 24 个骨骼正确建立
- [ ] 动画能播放 5 秒

**期望通过**：
- [ ] 骨架是人形（不是乱码）
- [ ] 动作和原视频大体相似（人不是 T-pose 一动不动）

**理想通过**：
- [ ] IK Retargeter 能正确把动作投到 Manny
- [ ] Manny 播放的动作肉眼可识别为原视频动作

---

## 常见坑（按踩坑概率排序）

| 现象 | 原因 | 修法 |
|---|---|---|
| 骨架朝向错（侧身/背身）| MHR/SMPL 是 +Y forward，UE Manny 是 +Y forward，理论一致；实测可能旋转矩阵算错 | 改 `smpl_to_bvh.py` 的 `FLIP` 矩阵 |
| 角色陷地或浮空 | 根位移 cam_t 单位/坐标系错 | 改 `smpl_to_bvh.py` 的根位移计算 |
| 动画像"机械舞"（jitter）| HMR2 单帧模型 + 没 smoothing | backlog B-010 加 OneEuro filter |
| IK Rig 主链选不出 bone | SMPL 命名对不上 UE | 用我表里给的 mixamorig: 命名 |
| Manny 动作"缩水"（手臂短截）| 重定向时 chain mapping 没全 | 检查 5 条链都映射了 |
| 导入时报"Rotation out of range" | gimbal lock | backlog B-008 检查 euler 跳变 |
| BVH 没动画只有骨架 | 导入选项 Animation 没勾 | 见步骤 1 的表 |

---

## 如果走不下去

P1b 失败时**退路**：

1. **退路 A**：BVH 进 UE 麻烦 → 我写 BVH→FBX 转换脚本（带 Manny 骨骼重命名）
2. **退路 B**：BVH 结构本身有问题 → 先在 Blender 里检查（双击 BVH 文件能直接开）
3. **退路 C**：动作质量太差 → 进 P2 打磨（B-006 精确 rest pose + B-010 时序平滑）
