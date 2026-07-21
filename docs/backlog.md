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
