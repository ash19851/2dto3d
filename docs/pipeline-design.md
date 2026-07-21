# 管线设计 (Pipeline Design)

> 状态：**草案** — 基于调研报告 §4 三条管线（A/B/C），落地待 P0/P1 验证后细化。

## 三条候选管线

### A. 务实快跑（先用这条验证）
```
2D 动作视频
  → DeepMotion Animate 3D（云端，几秒出 FBX）
  → Blender 检查/清理（可选）
  → UE5 IK Retargeter 重定向到 Manny/MetaHuman
  → 角色可用
```
零代码，当天出第一条动画。**主链路不含 ComfyUI**。

### B. ComfyUI 编排 + 开源（扩展项目主推）
```
2D 动作视频
  → ComfyUI + ComfyUI-SAM3DBody / ComfyUI-MotionCapture 节点
     （内部跑 SAM 3D Body / VIBE，输出 MHR/SMPL/BVH）
  → 自定义节点：MHR/SMPL → Mixamo 命名 → FBX
  → UE5 IK Retargeter
  → 角色可用
```
完全本地、可批处理、可二次开发。**要自己处理 MHR→UE 骨骼映射**。

### C. 端到端自动化（终极目标，扩展 #3）
```
2D 动作视频
  → ComfyUI（DWPose 提骨架 / SAM3DBody 提 3D）
  → 自定义节点（MHR→Mannequin 重定向）
  → 通过 UE5 MCP 直接推送 FBX 进 UE 编辑器
  → 自动创建 AnimSequence 绑到 Manny
```
**市面上还没人做这条端到端链路** — 产品级差异点。

## 阶段性选型建议

| 阶段 | 管线 | 关键产出 |
|---|---|---|
| P0（半天）| B 的子集 | SAM3DBody 单图 → FBX → UE5 验证 |
| P1（1–2 天）| B 完整 | ComfyUI-MotionCapture 视频→BVH→UE |
| P2（2–3 天）| B + 扩展 #1 | MHR→Mixamo 命名映射 |
| P3（1 周+）| C | UE5 MCP 端到端 |

## 数据流约定（待定）

- **中间格式优先级**：FBX > BVH > GLB > SMPL/MHR 参数（.npz）
- **坐标系**：UE 用 Z-up、Y-forward；导出前在 Blender/脚本里统一
- **骨骼命名中间层**：Mixamo 命名（详见 `bone-mapping-mhr-to-mixamo.md`）
- **单位**：UE 用厘米（cm）；SMPL 默认米（m），导入时 ×100

## 决策记录

- [ ] P0 完成后定：B 类管线是否够稳，要不要回退到 A
- [ ] P1 完成后定：视频链路用 VIBE 还是 4D-Humans
- [ ] P2 完成后定：MHR→Mixamo 映射是 ComfyUI 节点还是独立脚本
