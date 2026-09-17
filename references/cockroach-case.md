# 已验证的蟑螂案例

## 适用边界

`cockroach_recipe.py` 来自 2026-09-17 的真实修复，保留原来的几何、体素、减面、六足区域和投射数值，只把输入/输出路径、源对象、运行参数改为配置，并加入源哈希、静态模型和输出保护。

仅用于本案例原始快照，或作为明确改写的新配方参考。它要求 53,129 顶点、28,334 多边形，原世界前方 -X、上方 +Z、对称面 Y=1/256。0.0012/0.002 体素、六足分区、~10k 几何点预算、4K 色彩图与 0.03/0.08 投射参数都不是通用值。

别把另一只昆虫直接交给该脚本。需要新配方时先按通用 audit 确定尺度和结构，另存修改后的脚本与配置，再做逐阶段视觉验证。

## 本次证据

- 原仓库：`D:\unity\roach`；优化前基线 `7d08576955e49549aa9f3453b52bbcd8e2b3d3b9`，交付提交 `51990eaf45f1336bb6a36ddd75db9f310e9c45e5`。
- 原脚本：`Scripts/prepare_anything_world.py` SHA-256 `e85abd5722bcaa3139f3265365a2ab630e99d1adb6265ee1c2a932c4ae030d58`；`Scripts/atlas_roach.py` SHA-256 `67abccce88bf674ace48ce9a540bc73c9465035ddc4fde84143d0e7a6e32376f`；原验证 `Scripts/verify_anything_world.py` SHA-256 `cd40d2bd9bfa4afc2b3c4613f56178ecab099808740fcff9880c701c69549706`。
- 快照 `模型/roach/roach_before_optimization.blend` SHA-256 `1e4f90a85dab263dc071fc374b5634f2a494d94d9679c2aeb6c9d8c4a79d5e33`。技能包不包含用户的模型和贴图。
- 初始 4,792 个连通片，46,360 条开放边；重合点焊接后仍有 254 个连通部分、2,306 开放边。
- 最终 10,408 几何顶点、20,888 三角面；GLB 包含 UV 接缝拆点后 18,310 顶点。单一闭合连续表面，六个足端 Z=0，非相邻三角相交检查为 0，镜像误差约 3.33e-8。
- FBX/GLB 各约 10.4 MB；独立回读 `.blend`、FBX、GLB 的 4096² 图片哈希一致。
- 最终贴图 SHA-256 `f3cb2dd24134479e35f3c8063b57e4d99ba17590a12f1e336f60a9db085923d2`。

原完整报告和四视图位于该仓库 `Reports/AnythingWorld`。以上是原案例验证，不意味着此技能已在任意模型或云端验证。

**打包技能时发现的补充问题**：新的严格 UV 检查在历史 `.blend` 中检测出 202 个零面积 UV 三角形。历史像素检查记录的重叠像素为 0 仍然成立，但原算法会跳过零面积 UV，不能据此说整个图集完全有效。普通拓扑/贴图回读通过，`--require-unique-uv` 检查应失败。这不是零面积几何面，也不是已经确认平台拒绝；若目标是严格唯一烘焙图集，下一次应修复这些 UV 并重新烘焙、回读。本次封装没有重写历史资产，专用配方保留原几何及烘焙算法，不能用它绕过新版验收。

## 复现

复制并填写以下 JSON，输出目录必须是新的；路径可以换盘。`profile` 是明确选择专用配方，不是网站类型字段。

```json
{
  "profile": "roach-2026-09-17",
  "source_blend": "D:/unity/roach/模型/roach/roach_before_optimization.blend",
  "source_texture": "D:/unity/roach/模型/roach/cockroach+3d+model.fbm/cockroach+3d+model_basecolor.jpg",
  "source_object": "e254784f_ceb3_40f1_8370_544f9f005ec8",
  "source_sha256": "1e4f90a85dab263dc071fc374b5634f2a494d94d9679c2aeb6c9d8c4a79d5e33",
  "source_baseline_commit": "7d08576955e49549aa9f3453b52bbcd8e2b3d3b9",
  "run_dir": "D:/assets/roach_aw_run_001",
  "uv_executable": "uv"
}
```

```powershell
$skillDir = 'E:\AI-Agent\SKILLS\anything-world-model-prep'
$blenderExe = 'D:\blender\blender.exe'
$configFile = 'D:\assets\roach_case.json'
foreach ($stage in @('source_preview','initial','simplify','cleanup','surface','ground','bake','export')) {
    & $blenderExe --background --factory-startup --threads 8 --python-exit-code 1 --python "$skillDir\scripts\cockroach_recipe.py" -- $stage --config $configFile
    if ($LASTEXITCODE -ne 0) { throw "Failed stage: $stage" }
}
```

输出在 run_dir 的 `work`（检查点）、`outputs`（新模型和贴图）、`Reports/AnythingWorld`（报告）中。完整烘焙可能耗时数十分钟并占用数 GB。各阶段已有输出时拒绝重跑；失败可检查中间证据，换新 run_dir 后重试，不删除原件。不要修改配置后继续旧 run_dir。

分别对 FBX、GLB 和 BLEND 用通用 verify，增加以下案例参数：

```text
--expected-components 1 --symmetry-axis X --symmetry-tolerance 1e-5
--foot-band 0.1 --expected-feet 6 --require-texture
--texture-sha256 <本次新导出的 PNG 的 SHA-256>
```

烘焙结果可能因 Blender/依赖版本、渲染和数值处理不同而变化，不能强制新烘焙哈希等于历史哈希；应比较同次交付的 PNG 与内嵌图像。唯一 UV 要求在 `.blend` 上增加 `--uv-resolution 4096 --require-unique-uv`。

## 关键经验

- 原文件磁盘内容曾不含会话中新导入的模型，所以必须先保存会话快照。
- 切半镜像后出现夹缝，再次表面融合后解决；减面产生的两个小折叠通过局部放松解决。
- Smart UV 最初造成大量接缝拆点和重叠；xatlas 后仍有三个微小折面，单独展开并在实际 4K 分辨率检查。
- GLB 真顶点预算、隔离回读图片与四视图检查缺一不可。
- 腿部微刺、翅壳细缝和触角末端有细节损失；原始源永久保留。本案例不宣称已经生成云端骨架或动画。
