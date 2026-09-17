# 官方约束与本地判定

核对日期：2026-09-17。网页限制可能更新；开始新任务时重新查看官方页面或用户当前界面，不把本文件当作永久 API 合约。

## 依据

- [Preparing your 3D model](https://anything-world.gitbook.io/anything-world/api/preparing-your-3d-model)：Blender 前 -Y、上 +Z；通用类型名；每文件至多 30 MB、每次总计 100 MB；顶点少于 100,000，超过 20,000 目前会被自动减面。支持 OBJ、FBX、DAE、glTF、GLB，上传 ZIP 内文件平铺。一次提交一个模型。
- [Getting the Best Possible Results](https://anything-world.gitbook.io/anything-world/quickstart/animate-anything-quickstart/getting-the-best-possible-results-for-your-model)：中立姿势、合理对称、肢体分离，无洞、内面、退化面和多层服装；材质须正常显示。FBX 使用 Copy + Embed Textures；GLB 使用 Materials Export + Images Automatic。
- [当前系统限制与分类](https://app.anything.world/animation-rigging/system-constraints)：确认可用类别、车辆部件规则、控制器与细节绑定限制。旧 GitBook 的 Coming Soon 列表可能滞后于界面。

类型用 `cockroach`、`ant`、`dog` 等常见名称；Model name 只是便于识别的名称。不要为获取错误类别动画而填写不相符物种。

## 不要混淆

| 平台要求/建议 | 本地判定 | 不能据此声称 |
|---|---|---|
| 合理方向与中立姿势 | 四视图和实际轴向；按类别看关节 | 变换为零就朝向正确 |
| 无洞/退化几何 | 原始和诊断焊接后流形、面积、法线检查 | 无开放边就无内部封闭壳 |
| 肢体清晰、互不接触 | BVH 非相邻相交检查 + 视觉间隙 | BVH=0 就无相邻折面或语义问题 |
| 尽量对称 | 指定轴/平面的镜像最近点误差 | 所有角色及纹理都必须精确镜像 |
| 足端最低 | 可选低位连通区域诊断 + 解剖确认 | 低位区域数量自动等于足数 |
| 控制顶点预算 | GLB POSITION accessor 总数 + 独立回读 | DCC 焊接点数就是上传点数 |
| 有纹理 | 材质连接、内嵌哈希、回读渲染 | FBX 文件大就含正确贴图 |

默认 20,000 顶点是避免自动减面的保守目标，不是平台硬上限；`--vertex-limit` 可调整。默认 30,000,000 字节是保守十进制上限。总上传限制不等于本地整个输出目录大小，一次通常只上传 FBX 或 GLB 之一。

镜像共享 UV 可以是有意设计。仅对重新烘焙的唯一图集要求无重叠；像素中心栅格检查不证明任意亚像素尺度无重叠。

单连续封闭表面是本次有机蟑螂的选择，不是所有类别的硬性要求；车辆尤其不能套用。
