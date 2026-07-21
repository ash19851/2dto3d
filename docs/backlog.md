# 待打磨项 Backlog

> P0 验收通过（2026-07-21），但有已知瑕疵未处理。这里集中记录，后续按需回头打磨。
> P1/P2 进行中时不阻塞，但发现新瑕疵随时补到这里。

## P0 待打磨（骨骼瑕疵相关）

### 🔧 B-001: 用精确 joint_parents 替换启发式
- **现状**：`build_fbx.py::_guess_parents_nearest` 用最近邻启发式猜父子链
- **问题**：距离近不一定是父子（比如手肘和另一只手的手腕可能很近）
- **正确做法**：从 `mhr_model.pt` 读 `character_torch.skeleton.joint_parents`（127 长度 int 数组）
- **难度**：低（torch.load 一下就能拿到）
- **验证**：重建 FBX，UE 里看骨骼层级是否更合理

### 🔧 B-002: 用精确 skin weights 替换最近关节近似
- **现状**：`build_fbx.py::_assign_vertex_weights` 用最近 K=4 关节的反距离权重
- **问题**：穿模、关节弯曲处拉扯不自然
- **正确做法**：从 `mhr_model.pt` 读
  - `linear_blend_skinning.skin_indices_flattened`（顶点→关节索引）
  - `linear_blend_skinning.skin_weights_flattened`（顶点→权重）
  - `linear_blend_skinning.vert_indices_flattened`（顶点映射，可能是稀疏格式）
- **难度**：中（需要搞清楚 flattened 格式：是 CSR 还是 per-vertex-4-weights）
- **验证**：UE 里弯曲手腕，看网格变形是否自然

### 🔧 B-003: 应用 global_rots 到 bone rest rotation
- **现状**：`build_fbx.py` 只用 `joint_coords` 当 bone 位置，没用 `global_rots` 设 rest rotation
- **问题**：rest pose 是用顶点/关节位置"摆出来"的，不是用旋转参数"算出来"的——理论上有微小偏差
- **正确做法**：每个 bone 的 rest rotation = `rotmat_to_blender(global_rots[j])`
- **难度**：低（numpy 算一下 + Blender 的 `bone.matrix` 赋值）
- **注意**：要分清 bone rest matrix vs pose matrix，别把 rest 改坏
- **验证**：UE 里导入后默认姿态应该和原图人物姿态高度一致

### 🔧 B-004: 脚底精确对齐 Z=0
- **现状**：脚 Z=4.8cm（因为有顶点最低点 vs 关节最低点的差异）
- **问题**：地面会浮起一小段
- **正确做法**：直接用网格顶点最低点（不用关节最低点）做对齐
- **难度**：极低（一行代码）
- **验证**：UE 里脚和地面网格贴合

### 🔧 B-005: 朝向统一为 +Y forward（和 UE Manny 一致）
- **现状**：MHR 默认 +Y forward，COORD_FLIP 保留了这个朝向
- **问题**：没实测过 UE 里是否真的朝 +Y（可能侧身/背身）
- **正确做法**：实测后如果朝向不对，加 180° Z 轴旋转
- **难度**：极低
- **验证**：UE 里从顶视图看，人物面朝 +Y

## 待记录

发现新瑕疵直接在下面追加，标 `B-006`/`B-007`...

## P1 待打磨（BVH 精度相关）

### 🔧 B-006: smplx rest pose 路径 bug
- **现状**：`smpl_to_bvh.py::compute_rest_pose` 调用 `smplx.create(smpl_path.parent, ...)`
  时，parent 拼接出 `smpl/smpl` 双目录
- **问题**：当前 fallback 到预设 T-pose，精度 ~1cm
- **修法**：直接传 smpl pkl 文件路径而不是父目录，或者用 `smplx.SMPLLayer(model_path=...)`
- **难度**：低（一行改动 + 测试）
- **验证**：BVH 导入 Blender 后 T-pose 是否是精确 SMPL 标准

### 🔧 B-007: 视频人物 ID 追踪
- **现状**：`p1_hmr2_video.py` 每帧独立检测，多人时取面积最大的 box
- **问题**：人物在画面里忽大忽小时会切人；前后切换不稳定
- **正确做法**：用 YOLOv8 内置 `model.track(persistent=True)` 或上 PHALP
- **难度**：中（YOLOv8 track 是简单方案，PHALP 是麻烦方案）
- **验证**：双人视频中 ID 不切换

### 🔧 B-008: gimbal lock 检查
- **现状**：`smpl_to_bvh.py::rotmat_to_euler_zyx` 有 gimbal lock 退化路径
- **问题**：极端旋转角度下 BVH 动画会跳变
- **正确做法**：监测每帧每关节的 euler 是否突变；或用 6D 表示存中间格式
- **难度**：中
- **验证**：检查整个序列里有没有非连续的 euler 跳

### 🔧 B-009: 根位移用 cam_t 不准
- **现状**：BVH 根位移直接用 SMPL 的 `pred_cam_t`
- **问题**：`pred_cam_t` 是相机系平移，不等于地面位移——人物在画面里平移 ≠ 真实走动
- **正确做法**：用 2D 关键点反投影 + 假设脚贴地 → 算真实根轨迹；或加 foot IK
- **难度**：高（需要时序 + 物理约束）
- **验证**：原地把脚移动 → BVH 里根不移动；走动 → 根位移合理

### 🔧 B-010: 时序抖动平滑
- **现状**：HMR2 是单帧模型，逐帧推理有 jitter
- **问题**：手部、头部小幅抖动
- **正确做法**：OneEuro filter 或滑动窗口平滑（按关节分别）
- **难度**：低（OneEuro filter 是个 ~50 行的小算法）
- **验证**：平滑前后对比，jitter 减少明显

### 🔧 B-011: BVH 中 Blender 5.x fcurves API 验证
- **现状**：BVH 验证脚本里 `'Action' object has no attribute 'fcurves'` 报错
- **原因**：Blender 5.x 改了 API，要从 `action.layers[0].slots[0].fcurves` 取
- **影响**：不影响 BVH 本身，只是验证脚本要更新
- **难度**：极低

