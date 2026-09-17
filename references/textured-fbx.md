# 单文件内嵌贴图 FBX

用于已准备好的静态模型，需要一个可单独交付的 FBX。方法来自实际 RoachBoss 生产导出：材质连接检查、Copy/Embed、解析 FBX Content、独立 Blender 进程回读。不要因参考文件有骨架和三个动作，就把这些内容复制到另一个模型。

## 操作

1. 确认正确的 Blender 会话、对象与保存状态；检查当前材质的实际节点连接。图片出现在 Images 列表或已 Pack，不代表它连接到了导出材质。
2. 在副本中准备常规 Principled 材质。Base Color 使用直接连接的 Image Texture；复杂节点组、混色或程序纹理先烘焙。保留 UV，并检查图像像素和尺寸有效。
3. 导出指定对象，`path_mode='COPY'` 与 `embed_textures=True` 必须同时设置。参考的轴向为 Forward -Z / Up Y，`apply_scale_options='FBX_SCALE_UNITS'`。原生制作方向仍是头 -Y、上 +Z；用回读后的实际位置验证单位和轴向。
4. 解析二进制 FBX 的 `Content` 数据，要求包含所有目标图片的非空字节，逐个匹配 SHA-256。只看文件大小或 Pack 状态不算通过。
5. 删除导出所用的临时图片，再只复制 FBX 到新的临时目录。在独立 `--factory-startup` Blender 进程中回读。legacy 导入器禁用图片搜索；支持 native 导入器的版本再独立验证一次。缺少 native 时明确报告未测；可用 `--require-native` 将缺少该导入器视为失败。
6. 检查材质连接、图像尺寸/内嵌哈希、拓扑、三角数和世界空间顶点位置；检查通过才写入最终新文件。最后看回读四视图，确认贴图不是全黑、紫色或明显错位。

部分 native 导入器将内嵌图片解压到临时文件而不是立即 Pack。只有当图片位于隔离目录且字节哈希与 FBX Content 一致时，脚本才将它 Pack 以供现有检查器读取；不修复导入后的几何、材质连接或像素。

```powershell
& 'D:\blender\blender.exe' --background --factory-startup --python-exit-code 1 `
  --python '<skill-dir>\scripts\export_textured_fbx.py' -- `
  --input 'D:\assets\creature_ready.blend' `
  --output 'D:\assets\creature_textured.fbx' `
  --report 'D:\assets\checks\textured_fbx.json' --require-native
```

输入有多个对象时用 `--object NAME` 选择目标。输出和报告必须是新路径；不保存或覆盖输入。默认检查 20,000 顶点、30,000,000 字节预算；顶点预算可以用 `--vertex-limit` 调整。已有固定生产路径需要替换时，先按用户的 Git 版本管理要求完成检查点，再将临时验收通过的文件替换到固定路径；不要在工作树不断增加带日期/编号的交付版本。

脚本刻意只支持单一静态网格，遇到骨架、动画、形态键或未应用修改器会拒绝。绑定模型需要专门流程，保留源骨架并明确选择变形骨、烘焙片段和约束处理，额外检查层级、蒙皮和逐帧动画，不得静默展平。

## 烘焙全黑的处理

某些源材质的漫反射颜色烘焙会得到黑色，不能把有像素、尺寸正确、哈希匹配当作外观合格。只转移 Base Color 时，在投射源副本把原始颜色输入连接到 Emission，采用 selected-to-active 的 `EMIT` 烘焙；目标图片先仅设为活动烘焙节点，烘焙完成后再连接目标 Principled Base Color。不要把导出图片的回读失败与源材质颜色烘焙失败混为一谈。

## 已验证边界

2026-09-17，Windows / Blender 5.2.0 LTS：新 Kafka 蟑螂 FBX 含 10,986 个几何顶点、21,976 三角面、4096² PNG；图片 Content 哈希匹配，legacy/native 两个独立进程通过，原始 `.blend` 不变。合成用例额外覆盖带平移/旋转/非均匀缩放的纹理模型、拒绝覆盖、无贴图拒绝交付，以及有可访问外部贴图但没有 FBX Content 的失败案例。此记录不代表已通过 Animate Anything 云端绑定或 Unity 运行验证。
