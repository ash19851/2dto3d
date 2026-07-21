# 2D 动作 → 3D 骨骼动画 → UE 可用动画

把网络上获取的 2D 人物动作素材，转换为 3D 骨骼动画，最终在 Unreal Engine 内绑定给角色使用。

> 起点文档：[`2D动作转3D骨骼动画-调研报告.md`](./2D动作转3D骨骼动画-调研报告.md)
> 调研日期：2026-07-21

---

## 核心链路（三环）

```
环① 2D 视频 → 3D 骨骼数据     （AI 动捕工具：SAM 3D Body / DeepMotion / Rokoko）
环② 3D 骨骼 → UE 动画格式     （格式转换 + 骨骼重定向）
环③ UE 动画 → 角色可用         （UE5 IK Rig / IK Retargeter）
```

**关键认知**：ComfyUI 是生成引擎不是动捕引擎；网上多数 "ComfyUI 3D Pose" 节点是伪 3D（出 2D 图喂 ControlNet），只有 `ComfyUI-SAM3DBody` / `ComfyUI-MotionCapture` 是真 3D（能出 FBX/BVH）。详见调研报告 §1.3。

## 当前阶段

落地路径 P0–P3（见调研报告 §7）：

| 优先级 | 任务 | 状态 |
|---|---|---|
| P0 | SAM3DBody 单图 → FBX → UE5 最短链路 | 🔲 待办 |
| P1 | ComfyUI-MotionCapture 视频→SMPL→BVH→UE 链路 | 🔲 待办 |
| P2 | MHR → Mixamo 命名映射表 | 🔲 待办 |
| P3 | UE5 MCP 端到端自动化 | 🔲 待办 |

## 目录结构

```
2d转3d/
├── 2D动作转3D骨骼动画-调研报告.md   起点调研报告
├── README.md                         本文件
├── docs/                             技术细节文档
│   ├── pipeline-design.md            管线设计
│   ├── bone-mapping-mhr-to-mixamo.md 骨骼映射表
│   └── mhr-skeleton-spec.md          MHR 骨骼定义
├── nodes/                            ComfyUI 自定义节点（扩展 #1/#2）
├── scripts/                          Python 脚本（重定向/转换/环境检查）
├── ue-plugin/                        UE 插件（扩展 #3，可选）
└── test-data/                        测试视频和素材
```

## 环境状态（2026-07-21 实测）

| 项 | 要求 | 实测 | 备注 |
|---|---|---|---|
| Python | 3.10+ | 3.13.13 ✓ | |
| GPU 显存 | 12GB+ | RTX 5090 Laptop 24GB ✓ | |
| PyTorch | CUDA 版 | **CPU 版（2.13.0+cpu）⚠️** | 需重装：`pip install torch --index-url https://download.pytorch.org/whl/cu126` |
| Blender | 4.x | **未在 PATH ⚠️** | 需指定安装路径或加入 PATH |
| UE | 5.3+（5.7 最佳）| **默认目录未见编辑器 ⚠️** | 需确认安装位置 |

环境自检脚本：`python scripts/check_env.py`

## 快速开始

```bash
# 1. 环境自检
python scripts/check_env.py

# 2. 装依赖（P0 阶段）
pip install -r scripts/requirements-p0.txt

# 3. P0 最短链路（待 P0 脚本完成）
# python scripts/p0_sam3d_single_image.py --image test-data/sample.jpg --out out/
```
