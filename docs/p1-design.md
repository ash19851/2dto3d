# P1 设计：4D-Humans 视频 → SMPL → BVH → UE5

> 状态：**已设计，待实现**
> 目标：把一段人物动作视频转成带骨骼动画的 BVH，最终在 UE5 里重定向到 Manny。
> 调研报告 §7 把 P1 估为"1-2 天"，基于 P0 经验和 4D-Humans 核实结果调整。

## 选型理由

经核实（VIBE/4D-Humans/video2bvh/EasyMocap/ComfyUI+GVHMR 5 个候选对比），选 **4D-Humans + YOLOv8 + 自写 BVH**：

1. **精度 SOTA**：HMR2.0 在 3DPW 上 PA-MPJPE ~39mm（VIBE 是 56mm）
2. **环境契合**：本机 `torch` conda 环境（Py3.11 + torch 2.11+cu128 + 5090）正好是甜点版本
3. **绕开最大坑**：detectron2 在 Win+新 CUDA 编译难 → 用 ultralytics 已装好的 YOLOv8 替代
4. **国内权重可达**：HMR2 权重在 `cs.utexas.edu`（不走 HF 不走 Google Drive）
5. **可控性**：自写 BVH 导出能精确对到 P0 已摸清的 SMPL/Mixamo 命名

## 环境核实结论（2026-07-21）

### Python 环境
- **复用** `C:/Users/ash19/miniconda3/envs/torch/python.exe`（**Py3.11.15 + torch 2.11.0+cu128**）
- 不动 ComfyUI venv（不污染）
- 不动 base miniconda

### 已就位的依赖
| 包 | 版本 | 状态 |
|---|---|---|
| torch | 2.11.0+cu128 | ✅ |
| timm | 1.0.27 | ✅ |
| ultralytics（YOLOv8）| 8.4.58 | ✅ |
| scikit-image | 0.26.0 | ✅ |
| dill | 0.4.1 | ✅ |

### 待装依赖（pip 进 torch 环境）
| 包 | 版本 | 用途 |
|---|---|---|
| smplx | 0.1.28 | SMPL 模型 forward |
| pytorch-lightning | <2.1 | HMR2 模型加载 |
| yacs | latest | 配置 |
| einops | latest | 张量重排 |
| trimesh | latest | （可选）网格导出 |
| opencv-python | latest | 图像读取 |

### 待装 4D-Humans 源码
- 从 `github.com/shubham-goel/4D-Humans` clone 到 `vendor/4D-Humans`
- 不 `pip install -e`（避免拖入 extras=all 的编译依赖）
- 改 PYTHONPATH 引用

## 权重获取清单

| 权重 | URL | 大小 | 国内可用 | 备注 |
|---|---|---|---|---|
| HMR2 ckpt | cs.utexas.edu/.../hmr2_data.tar.gz | ~500MB | ✅ 直连 | 含 model + config |
| ViTDet 检测器 | dl.fbaipublicfiles.com/.../model_final_f05665.pkl | ~300MB | ⚠️ 可能要代理 | **换 YOLOv8 后不用下** |
| YOLOv8x | ultralytics 自动拉 | ~70MB | ✅ | 首次跑自动下载 |
| **SMPL neutral** | smplify.is.tue.mpg.de | 12MB | ⚠️ **必须 MPI 注册** | **唯一硬障碍** |

### SMPL 注册流程
1. 去 https://smplify.is.tue.mpg.de/ 注册账号（用单位邮箱）
2. 同意 license（研究用途免费）
3. 下载 `basicModel_neutral_lbs_10_207_0_v1.0.0.pkl`
4. 放到 `~/.cache/4DHumans/data/smpl/SMPL_NEUTRAL.pkl`
5. `check_smpl_exists()` 会自动做 Py2→Py3 pickle 转换

## 4D-Humans 代码 patch 清单

不动 HMR2 推理核心，只改环境相关 3-5 处：

| 文件 | 行 | 改动 | 原因 |
|---|---|---|---|
| demo.py | 80-93 | vitdet/regnety 分支换成 YOLOv8 | detectron2 装不上 |
| hmr2/models/hmr2.py | ~36 | torch.load 加 weights_only=False | PT 2.6+ 默认 True |
| hmr2/models/hmr2.py | 顶部 | @pl.utilities.rank_zero 看 PL 版本调整 | PL 路径迁移 |
| hmr2/models/backbones/vit.py | 8 | timm.models.layers → timm.layers（看 timm 版本）| timm 0.9+ 路径变更 |
| setup.py | - | 去掉 chumpy / detectron2 依赖 | 不用 |

不写进 4D-Humans 仓库，改成**独立 patch 脚本**（`scripts/patch_4dhumans.py`）方便维护。

## P1 数据流

### P1a：单图验证（最小可行）
```
test-data/sample.png  (复用 P0 的)
  │
  ├─ [1] YOLOv8 检测人物 bbox
  │     ultralytics.YOLO('yolov8x.pt')(img, classes=[0])
  │     └→ boxes [N,4] xyxy
  │
  ├─ [2] HMR2.0 推理 SMPL
  │     model(batch) → pred_smpl_params
  │     └→ global_orient [1,1,3,3] + body_pose [1,23,3,3] + betas [1,10]
  │        + pred_cam_t [1,3] + pred_vertices [1,6890,3]
  │     持久化为 out/<name>/<name>.smpl.npz
  │
  └─ [3] 可视化（可选）
        把 SMPL 顶点用 trimesh 写成 obj，肉眼对比 P0 的 SAM3DBody mesh
```

**P1a 验收标准**：
- [ ] HMR2 加载成功，权重对得上
- [ ] 单图推理不报错
- [ ] SMPL 参数 shape 正确（pose 24×3×3, betas 10）
- [ ] 输出顶点和 P0 的 SAM3DBody 大体相似（都是站立人形）

### P1b：视频序列 + BVH
```
test-data/sample.mp4  (一段人物动作视频)
  │
  ├─ [1] 视频抽帧 → frames/000001.jpg, 000002.jpg, ...
  │     OpenCV or ffmpeg
  │
  ├─ [2] 每帧 HMR2 推理 → SMPL 序列
  │     for frame: model(batch) → SMPL 参数
  │     └→ out/<name>/smpl_seq.npz (T, 24, 3, 3) pose + (T, 10) betas + (T, 3) cam
  │
  ├─ [3] 时序平滑（可选）
  │     OneEuro filter 或滑动窗口
  │     解决单帧模型的 jitter
  │
  ├─ [4] SMPL 序列 → BVH
  │     scripts/smpl_to_bvh.py:
  │       - SMPL 24 关节层级 + 名字（Pelvis/Spine1/.../Hand）
  │       - rotmat → euler 角（BVH 格式）
  │       - 第 0 帧作 rest pose，后续帧作动画
  │     └→ out/<name>/<name>.bvh
  │
  └─ [5] UE5 导入 BVH + IK Retargeter → Manny 动画
        见 docs/ue5-import-guide.md
```

**P1b 验收标准**：
- [ ] 视频能抽帧
- [ ] 整段推理不崩（OOM/显存管理）
- [ ] BVH 文件结构正确（HIERARCHY + MOTION）
- [ ] BVH 能导入 Blender 看（中间检查）
- [ ] BVH 能导入 UE5 + 重定向到 Manny
- [ ] Manny 动作和原视频大体一致

## SMPL → BVH 设计（核心自写部分）

### SMPL 24 关节命名（用 Mixamo 兼容命名作中间层）
对齐 P0 的 `docs/bone-mapping-mhr-to-mixamo.md` 表：

| SMPL idx | SMPL 原名 | BVH/Mixamo 名 |
|---|---|---|
| 0 | Pelvis | mixamorig:Hips |
| 1 | L_Hip | mixamorig:LeftUpLeg |
| 2 | R_Hip | mixamorig:RightUpLeg |
| 3 | Spine1 | mixamorig:Spine |
| 4 | L_Knee | mixamorig:LeftLeg |
| 5 | R_Knee | mixamorig:RightLeg |
| 6 | Spine2 | mixamorig:Spine1 |
| 7 | L_Ankle | mixamorig:LeftFoot |
| 8 | R_Ankle | mixamorig:RightFoot |
| 9 | Spine3 | mixamorig:Spine2 |
| 10 | L_Foot | mixamorig:LeftToeBase |
| 11 | R_Foot | mixamorig:RightToeBase |
| 12 | Neck | mixamorig:Neck |
| 13 | L_Collar | mixamorig:LeftShoulder |
| 14 | R_Collar | mixamorig:RightShoulder |
| 15 | Head | mixamorig:Head |
| 16 | L_Shoulder | mixamorig:LeftArm |
| 17 | R_Shoulder | mixamorig:RightArm |
| 18 | L_Elbow | mixamorig:LeftForeArm |
| 19 | R_Elbow | mixamorig:RightForeArm |
| 20 | L_Wrist | mixamorig:LeftHand |
| 21 | R_Wrist | mixamorig:RightHand |
| 22 | L_Hand | （可选，手指） |
| 23 | R_Hand | （可选，手指） |

### BVH 文件结构
- 标准 `HIERARCHY ROOT mixamorig:Hips { ... }`
- 每个关节用 `OFFSET`（rest pose 位置差）+ `CHANNELS`（6DOF root / 3DOF 其他）
- `MOTION` 段每帧一行 euler 角

## 失败回退路径

| 失败点 | 退路 |
|---|---|
| SMPL 注册拿不到权重 | 用 P0 已有的 SAM3DBody mesh 反推 SMPL（不准但能跑）；或退到 EasyMocap |
| HMR2 推理崩 | 换 HMR2a 变体；或回退 VIBE（搭 Py3.7 老环境） |
| 视频太多帧 OOM | 分批处理 + numpy 持久化中间结果 |
| 自写 BVH 结构错 | 先用 `bvh-toolbox` 验证；或参考 BEDLAM 2.0 的 BVH 导出实现 |
| UE 重定向失败 | 参考 docs/ue5-import-guide.md 的退路（Control Rig 手动绑） |

## 下一步行动

1. ✅ 本设计文档
2. ⏳ 装 4D-Humans 最小依赖到 torch 环境
3. ⏳ clone + patch 4D-Humans
4. ⏳ 下载 HMR2 权重（cs.utexas.edu）
5. ⏳ **你去做**：MPI 注册拿 SMPL 权重
6. ⏳ P1a 单图验证
7. ⏳ P1b 视频链路
