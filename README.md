# Anything World Model Prep

[中文](#中文说明) | [English](#english)

## 中文说明

本仓库提供一个 Codex 技能和一组 Blender 脚本，用于准备提交给 Anything World 的三维模型。

该技能可在上传 Animate Anything 前检查模型，也可清理、导出和验证静态网格。

工具不会改写源模型。工具会把修复文件、报告和预览图写入新路径。

### 主要检查

- 查找开放边、非流形几何、游离顶点和退化面。
- 比较原始几何和诊断焊接副本。
- 查找分离的网格部件和非相邻三角面相交。
- 检查可选的对称性和足端接地区域。
- 检查 UV 覆盖、重叠和零面积 UV 三角面。
- 统计导出 GLB 数据中的实际顶点数。
- 在隔离环境中检查 FBX、GLB 和 BLEND 的内嵌贴图。
- 将内嵌贴图与预期的 SHA-256 值比较。

这些检查不能保证 Anything World 一定生成正确的骨骼。请继续检查姿势、解剖结构、材质和云端结果。

### 运行要求

- 支持后台 Python 的 Blender。
- Codex，或其他支持 `SKILL.md` 的工具。
- 可选的蟑螂 UV 配方需要 `uv` 和 `xatlas`。

这些脚本已在 Windows 和 Blender 5.2.0 LTS 中测试。

### 安装技能

1. 将本仓库克隆到 Codex 技能目录。

   ```powershell
   git clone https://github.com/EriaWalker/anything-world-model-prep.git "$env:CODEX_HOME\skills\anything-world-model-prep"
   ```

2. 启动一个新的 Codex 任务。

3. 要求 Codex 对模型使用 `$anything-world-model-prep`。

完整工作流见 [SKILL.md](SKILL.md)。

### 执行本地审计

请在单独的 Blender 后台进程中运行脚本。不要在当前交互式 Blender 会话中运行脚本。

```powershell
$blenderExe = 'D:\blender\blender.exe'
$tool = '.\scripts\aw_blender.py'

& $blenderExe --background --factory-startup --python-exit-code 1 `
  --python $tool -- audit `
  --input 'D:\models\creature.blend' `
  --report 'D:\models\checks\before.json'
```

请使用 `--python-exit-code 1`。发生 Python 错误时，该选项会让 Blender 返回失败代码。

只需要一个 FBX 时，使用 [单文件内嵌贴图导出](references/textured-fbx.md)：检查 FBX 图片 Content 与 SHA-256，并在独立 Blender 进程中使用 legacy/native 导入器回读。

清理、导出、验证、预览和 UV 命令见 [references/workflow.md](references/workflow.md)。

### 安全限制

通用 `clean` 命令不会删除小部件，也不会自动填补所有孔洞或执行体素重建。

蟑螂配方包含特定资产的尺寸和阈值。不要将该配方作为通用修复命令。

该技能不会上传模型，也不会调用 Anything World API 或消耗云端生成额度。

### 验证范围

Blender 合成测试套件包含十二项测试，覆盖几何错误、UV 错误、覆盖保护、导出和隔离回读。

仓库还记录了一个真实的蟑螂修复案例，但不包含该模型及其贴图。

测试范围和已知限制见 [references/validation.md](references/validation.md)。

### Anything World 文档

- [准备三维模型](https://anything-world.gitbook.io/anything-world/api/preparing-your-3d-model)
- [获得更好的处理结果](https://anything-world.gitbook.io/anything-world/quickstart/animate-anything-quickstart/getting-the-best-possible-results-for-your-model)
- [查看当前系统限制](https://app.anything.world/animation-rigging/system-constraints)

---

## English

This repository contains a Codex skill and Blender scripts for Anything World model preparation.

The skill checks a model before an Animate Anything upload. It can also clean, export, and verify a static mesh.

The tools keep the source model unchanged. They write repaired files, reports, and previews to new paths.

### Main checks

- Find open edges, nonmanifold geometry, loose vertices, and degenerate faces.
- Compare raw geometry with a diagnostic welded copy.
- Find separate mesh parts and nonadjacent triangle intersections.
- Check optional symmetry and grounded foot regions.
- Check UV coverage, overlap, and zero-area UV triangles.
- Count the vertices in the exported GLB data.
- Check embedded textures in isolated FBX, GLB, and BLEND imports.
- Compare an embedded texture with an expected SHA-256 value.

These checks do not prove that Anything World will make a correct rig. Review the pose, anatomy, materials, and cloud result.

### Requirements

- Blender with background Python support.
- A Codex installation or another tool that supports `SKILL.md` skills.
- `uv` and `xatlas` for the optional cockroach UV recipe.

The scripts were tested with Blender 5.2.0 LTS on Windows.

### Install the skill

1. Clone this repository into your Codex skills directory.

   ```powershell
   git clone https://github.com/EriaWalker/anything-world-model-prep.git "$env:CODEX_HOME\skills\anything-world-model-prep"
   ```

2. Start a new Codex task.

3. Ask Codex to use `$anything-world-model-prep` on a model.

Read [SKILL.md](SKILL.md) for the full agent workflow.

### Run a local audit

Run the script in a separate Blender process. Do not run it in a live Blender session.

```powershell
$blenderExe = 'D:\blender\blender.exe'
$tool = '.\scripts\aw_blender.py'

& $blenderExe --background --factory-startup --python-exit-code 1 `
  --python $tool -- audit `
  --input 'D:\models\creature.blend' `
  --report 'D:\models\checks\before.json'
```

Use `--python-exit-code 1`. This option makes Blender return a failure code after a Python error.

See [references/workflow.md](references/workflow.md) for clean, export, verify, preview, and UV commands.

### Safety limits

The generic `clean` command does not delete small parts. It does not fill all holes or apply voxel remeshing.

The cockroach recipe contains asset-specific dimensions and thresholds. Do not use it as a generic repair command.

The skill does not upload a model. It does not call the Anything World API or use a cloud generation quota.

### Validation

The synthetic Blender test suite contains twelve tests. It covers geometry faults, UV faults, overwrite protection, export, and isolated imports.

The repository also documents one real cockroach repair case. The model and its textures are not part of this repository.

Read [references/validation.md](references/validation.md) for the tested scope and known limits.

### Anything World documentation

- [Prepare a 3D model](https://anything-world.gitbook.io/anything-world/api/preparing-your-3d-model)
- [Get the best results](https://anything-world.gitbook.io/anything-world/quickstart/animate-anything-quickstart/getting-the-best-possible-results-for-your-model)
- [Check current system constraints](https://app.anything.world/animation-rigging/system-constraints)
