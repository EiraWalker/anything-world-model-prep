# 修复策略与脚本操作

## 保护工作现场

先用 Blender MCP 检查当前文件、对象、图片、骨架/修改器和视图。当前会话有未保存模型时，用 `bpy.ops.wm.save_as_mainfile(filepath=新路径, copy=True)` 保存快照。随后在后台进程处理。追加对象后先 `bpy.context.view_layer.update()` 再读取 `matrix_world`。

PowerShell 示例（先查实本机路径；输入输出均使用绝对路径）：

```powershell
$blenderExe = 'D:\blender\blender.exe'
$skillDir = 'E:\AI-Agent\SKILLS\anything-world-model-prep'
$inputModel = 'D:\assets\creature_snapshot.blend'
$tool = Join-Path $skillDir 'scripts\aw_blender.py'
& $blenderExe --background --factory-startup --python-exit-code 1 --python $tool -- audit --input $inputModel --report 'D:\assets\checks\before.json'
if ($LASTEXITCODE -ne 0) { throw 'Audit failed' }
```

始终用 `--python-exit-code 1`：否则 Python 异常可能仍给 shell 返回成功。脚本拒绝在交互会话运行。已有报告和输出不会覆盖。

## audit / verify 参数

- `--object NAME`：限定网格；未指定时 audit 检查全部网格。clean/export 必须得到恰好一个目标。
- `--weld-distance 1e-7`：只焊接诊断副本，0 表示关闭；原始统计仍保留。阈值远小于最薄肢体。
- `--symmetry-axis X --symmetry-plane 0 --symmetry-tolerance 1e-5`：可选，不默认要求精确对称。
- `--foot-band 0.1 --expected-feet 6 --ground-tolerance 1e-6`：可选，仅适合已摆姿且尺度类似的六足模型；低于此 Z 的连通区域只是候选足。
- `--uv-resolution 4096`：可选，活动 UV 像素中心覆盖/重叠检测，使用实际目标贴图尺寸。
- `--expected-components 1`：可选，车辆等不默认要求单一连通部件。
- `--vertex-limit 20000 --max-file-bytes 30000000`：保守目标，可按官网调整。
- `--require-texture --texture-sha256 HASH`：verify 要求内嵌纹理并比对已知哈希；HASH 可重复。纯色模型不要强制加。
- `--require-unique-uv`：仅用于唯一烘焙图集，须同时设 `--uv-resolution`。

audit 记录问题，不因模型不合格失败；verify 写报告后对失败返回非零。成功仍列出人工待查项。有骨架、形态键或修改器时，先在副本决定评估姿态，不能绕过保护直接重网格。

## 最小修复

`clean` 只按明确选项清理，不自动补所有洞、删组件、对称、减面或体素化：

```powershell
& $blenderExe --background --factory-startup --python-exit-code 1 --python $tool -- clean --input $inputModel --output 'D:\assets\creature_clean.blend' --merge-distance 0.000001 --dissolve-distance 0.00000001 --recalculate-normals --rotate-z 90
```

90° 仅是从 -X 到 -Y 的案例，不是通用旋转。自动变换不能替代姿势编辑。

复杂有机角色的处理次序：

1. 焊接后区分接缝、真洞和薄片；补洞不能跨越肢体。
2. 必要才体素融合，体素应小于需保留的细肢；预览确认触角/腿/翼仍存在。小部件可能是眼、爪而非垃圾。
3. 确认可镜像的一侧和对称平面；保留有意不对称。中立化后检查足及尾部高度。
4. 减面后复查流形和相交，小折叠先局部修复，不无差别平滑整模型。
5. 拓扑变化后重新展开并从原材质源重烘焙。xatlas 也可能有微小折面；大量 UV 重叠应回到几何/展开。
6. 留出 UV/法线/材质拆点预算，不把 19,999 个焊接点当作上传一定低于 20k。

## 导出、回读和预览

只交付一个内嵌贴图 FBX 时，优先使用 [单文件 FBX 方法](textured-fbx.md) 的 `export_textured_fbx.py`。它额外检查 FBX 图片 Content，并在支持的 Blender 版本上用 legacy/native 两个独立进程回读；下列 `export` 仍用于同时需要 BLEND、FBX、GLB 的情况。

```powershell
& $blenderExe --background --factory-startup --python-exit-code 1 --python $tool -- export --input 'D:\assets\creature_clean.blend' --output-dir 'D:\assets\aw_delivery_001' --stem creature
& $blenderExe --background --factory-startup --python-exit-code 1 --python $tool -- verify --input 'D:\assets\aw_delivery_001\creature.glb' --report 'D:\assets\checks\glb.json' --require-texture --expected-components 1
& $blenderExe --background --factory-startup --python-exit-code 1 --python $tool -- verify --input 'D:\assets\aw_delivery_001\creature_embedded.fbx' --report 'D:\assets\checks\fbx.json' --require-texture --expected-components 1
& $blenderExe --background --factory-startup --python-exit-code 1 --python $tool -- preview --input 'D:\assets\aw_delivery_001\creature_embedded.fbx' --output-dir 'D:\assets\preview_001'
```

每条命令检查退出码，失败先处理。export 要求一个无绑定/形态键/修改器的静态目标，提取用到的图片至新输出目录的 textures 子目录，再内嵌并写清单。复杂程序/节点组材质先烘焙。`.blend` 用于编辑，不是网站上传格式。

verify 复制单文件到临时目录、禁止 FBX 图片搜索，并确认恢复图片带 packed 数据；GLB 检查 images/buffers 没有外部 URI。比对贴图哈希并查看回读渲染，不依赖本机仍能找到原 JPG。

## UV 辅助与测试

`atlas_roach.py` 输入文件夹内有 `uv_input.npz`，float32 `vertices[N,3]`、uint32 `faces[M,3]`；输出三角形每角点 UV，检查 face/vertex 映射顺序。不改输入网格。

```powershell
uv run --python 3.12 --with xatlas==0.0.11 --with numpy python "$skillDir\scripts\atlas_roach.py" 'D:\assets\uv_work' --resolution 4096 --padding 12
& $blenderExe --background --factory-startup --python-exit-code 1 --python "$skillDir\scripts\test_aw_blender.py"
```

回归测试用临时合成网格检查断缝焊接、真洞、相交、UV、导出回读、拒绝覆盖，不代替真实资产四视图或云端验收。
