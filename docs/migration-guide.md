# 迁移指南：把项目完整迁到另一台机器

> 离线全量复制方案，新机无需联网重装任何东西。
> 范围：P0 + P1（不含 UE/Blender）

## 本机现状（迁移前）

| 项 | 路径 | 大小 |
|---|---|---|
| **项目本体** | `D:\glmcodepro\2d转3d\` | 3.0 GB（清理后）|
| **torch conda env** | `C:\Users\<user>\miniconda3\envs\torch\` | 8.2 GB |
| **4DHumans cache** | `C:\Users\<user>\.cache\4DHumans\` | 2.56 GB |
| **torch hub cache** | `C:\Users\<user>\.cache\torch\hub\` | 20 MB |
| **ComfyUI venv** | `E:\qiuyecomfyui\ComfyUI-aki-v3\venv\` | 8.1 GB |

**总计约 22 GB**

## 打包策略（混合）

| 类别 | 处理方式 |
|---|---|
| 项目本体（代码/文档/权重/产物）| 直接拷贝（不压缩，含大量权重 tar 压缩率低）|
| torch conda env | 直接拷贝（venv 不能压缩，路径敏感）|
| 4DHumans cache | 直接拷贝 |
| torch hub cache | 直接拷贝 |
| ComfyUI venv | 直接拷贝 |

**为什么不压缩**：环境目录里大量二进制 + 权重文件，压缩率低（< 20%），且 venv 解压后路径可能失效。直接拷最稳。

## 打包目标

`\\192.168.1.55\home\2dt3d\`（NAS 共享目录）

结构：
```
2dt3d/
├── project/                ← 项目本体 (D:/glmcodepro/2d转3d/ 的副本)
├── torch_env/              ← ~/miniconda3/envs/torch/ 的副本
├── cache_4dhumans/         ← ~/.cache/4DHumans/ 的副本
├── cache_torch_hub/        ← ~/.cache/torch/hub/ 的副本
├── comfyui_venv/           ← ComfyUI venv 的副本
├── _MIGRATION_NOTES.txt    ← 路径映射说明
└── restore_after_migration.py  ← 新机验证脚本
```

## 新机器上恢复步骤

### 1. 拷贝到对应位置

假设新机器用户名是 `newuser`，把 NAS 上的目录拷到：

| NAS 目录 | 新机位置 |
|---|---|
| `2dt3d/project/` | `D:\glmcodepro\2d转3d\`（或任意位置）|
| `2dt3d/torch_env/` | `C:\Users\newuser\miniconda3\envs\torch\` |
| `2dt3d/cache_4dhumans/` | `C:\Users\newuser\.cache\4DHumans\` |
| `2dt3d/cache_torch_hub/` | `C:\Users\newuser\.cache\torch\hub\` |
| `2dt3d/comfyui_venv/` | `E:\qiuyecomfyui\ComfyUI-aki-v3\venv\`（或重装 ComfyUI）|

### 2. conda env 注册

直接拷 venv 在新机可能 conda 不认识。两种解决：
- **简单**：在新机先装 miniconda3，然后 conda env list 看是否能识别拷过去的 env（多数情况能）
- **保险**：新机 conda create -n torch python=3.11，然后覆盖 site-packages 目录（路径同 envs/torch/Lib/site-packages）

### 3. 跑验证脚本

```bash
cd D:\glmcodepro\2d转3d
python scripts/restore_after_migration.py
```

如果所有项 ✅，环境就绪。

## 已知坑

1. **venv 里的硬编码路径**：torch env 里 `pyvenv.cfg` 写了本机的 Python 路径，新机要改
2. **conda env 跨机**：拷过去的 env 在新机 conda 里可能列为 "unknown"，但 python.exe 仍能跑
3. **用户名差异**：本机 `ash19`，新机可能不同，所有 `~` 路径自动适配，但项目里写死的 `C:\Users\ash19` 要 grep 改
4. **盘符差异**：项目脚本里硬编码 `D:/glmcodepro`，新机要在别的盘要改

## 备份脚本

打包脚本：`scripts/pack_for_migration.bat`（Windows 批处理，用 robocopy）
验证脚本：`scripts/restore_after_migration.py`
