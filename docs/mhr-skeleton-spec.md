# MHR (Momentum Human Rig) 骨骼定义

> 状态：**待调研** — 调研报告 §3.3 列出关键事实，本文件待 P2 阶段实地打开模型权重后填充。

## 已知事实（来自调研报告 §3）

- **来源**：SAM 3D Body（Meta, 2025-11-19, CVPR 2026）
- **参数化表示**：MHR = Momentum Human Rig
- **设计**：骨骼结构和表面形状解耦（区别于 SMPL 的耦合设计）
- **输出**：全身网格 + 脚 + 手指 + 70 个 3D 关键点 + MHR 参数
- **官方仓库**：https://github.com/facebookresearch/sam-3d-body
- **HF 模型**：facebook/sam-3d-body-dinov3

## 关键差异（vs SMPL）

| 维度 | SMPL | MHR |
|---|---|---|
| 骨骼点数 | 24 关节 | ?（待查）|
| 手指 | 无（需 SMPL-H / SMPL-X）| 内置 |
| 脚 | 简化 | 内置 |
| 形状参数 | β(10/300) | ? |
| 姿态参数 | θ(72) | ? |
| 表面/骨骼耦合 | 耦合 | 解耦 |

## 待办

- [ ] 打开 `facebook/sam-3d-body-dinov3` 模型卡片，记录 MHR 参数维度
- [ ] 找官方仓库里的 `rig.py` / `momentum_human_rig.py` 定义文件
- [ ] 输出 MHR 关节名列表（对应 `bone-mapping-mhr-to-mixamo.md` 左列）
- [ ] 确认 license 条款对商用的影响
- [ ] 评估逐帧 jitter 严重程度（调研报告 §3.3 / §6）
