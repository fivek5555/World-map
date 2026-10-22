> 本文为 v0.6 归档说明。当前 v0.6.1 注册、启用和启动规则以 [历史层级纠偏说明](HISTORICAL_LAYERS_v0.6.1.md) 为准，旧 work 清单不再作为正式入口。

# WorldForge v0.6 历史地理引擎

已实现历史数据导入和独立工作区，**1914 案例为部分覆盖，未完成完整德意志帝国各邦地图验收**。不能把普鲁士行省或帝国外轮廓当成帝国全部各邦。

## 已核验的数据与来源（2026-10-22）

优先检查的 HGIS Germany 官方资料：

- [1914 各邦目录](https://geo.nyu.edu/catalog/harvard-ghgis1914germany)
- [1914 普鲁士行省目录及许可](https://geo.nyu.edu/catalog/harvard-ghgis1914provinces/metadata)
- [1914 行政区目录](https://geo.nyu.edu/catalog/harvard-ghgis1914districts)
- [Harvard 最新官方元数据](https://github.com/harvard-library/harvard-geodata/blob/main/json/GHGIS1914GERMANY.json)

HGIS Germany：Andreas Kunz、Leonhard Dietze、Robert Moeschl 等，IEG Mainz / FH Mainz，2007，元数据源版本 1.1。许可限非商业学术研究，派生地图须引用；商业用途需另行许可。目录的 Public 是访问级别，并非公共领域许可。NYU 原始下载要求提供邮箱，未发送邮件或提交用户信息。实际检查：NYU 目录可通过 Python 访问，GeoJSON 生成接口返回下载失败；Harvard 原始资产服务返回 HTTP 403；新 WFS 代理 TLS/DNS 失败。无法取得实际原始文件，所以没有编造原始文件 SHA256，也没有打包 HGIS 原始边界。

可信替代来源是奥地利科学院 ACDH-CH 的 [HistoGIS](https://histogis.acdh.oeaw.ac.at/) 与其 [官方数据发布仓库](https://github.com/acdh-oeaw/histogis-data)。

- 固定提交：`60c7453a5ebbf276fe7af3f975f6db2b519c1f08`。
- [该提交的数据 LICENSE](https://github.com/acdh-oeaw/histogis-data/blob/60c7453a5ebbf276fe7af3f975f6db2b519c1f08/LICENSE) 声明 CC BY 4.0。此为数据仓库许可，不是应用程序仓库的 MIT 许可。
- 作者：Antonia Dückelmann / Peter Paul Marckhgott-Sanabria；普鲁士行政区另含 Liam Downs-Tepper / Laura Elmer。
- [普鲁士行省来源说明](https://histogis.acdh.oeaw.ac.at/shapes/source/detail/254)：几何来自 Census Mosaic，属性参考 HGIS Germany，并参考 Woldan 历史地图和 OpenStreetMap；不能把此发布物称为 Harvard 原始 HGIS 文件。
- ZIP SHA256：`bb5e64b6c6c8cd66b00196ad39cf06c6c82792485bcfd19e84784eb8efb1468c`，已完成全部 ZIP 成员 CRC 校验。
- 实际准备的案例保存在本机 `work/historical-1914/`，不放入可分发的 `data/`。再分发前须检查上游条件并保留引用；直接使用 Census Mosaic 的下载有注册及非商业科研条件。

`scripts/prepare_histogis.py` 只选择来源日期区间包含 `1914-07-01` 的记录，按来源名称分别组装 FeatureCollection，保持每个原始 Feature 对象不变。`provenance.json` 记录所选每个源文件的固定 URL、SHA256、ID、名称及来源。没有混入现代 ADM1、没有延长过期边界的有效日期。

| 本地清单 | 实际范围 | 要素数 | 显式派生修复 | 同层正面积重叠 |
|---|---|---:|---:|---:|
| provinces.json | 普鲁士行省，含柏林与霍亨索伦 | 14 | 2 | 2 对 |
| districts.json | 普鲁士行政区，继承发布者分类 | 37 | 3 | 8 对 |
| empire-outline.json | 帝国外轮廓，无各邦分界 | 1 | 1 | 0 |

实际行省范围约为东经 5.8752–22.8904、北纬 47.5982–55.8937。东普鲁士、西普鲁士、波森、西里西亚均可选择与编辑。阿尔萨斯—洛林没有独立可编辑地块；其他非普鲁士各邦边界也未取得。帝国外轮廓源记录标注 1871–1919，尚未逐项独立核验其是否反映期间所有变化，不能据此宣称完整准确的 1914 疆域。

## Windows 使用

普通现代地图：双击 `start_worldforge.cmd`。本机已准备部分 1914 数据，双击 `start_worldforge_1914.cmd`，或：

```powershell
cd E:\Codex\2026-10-21\worldforge-v0-1-python-3-12
.\.venv\Scripts\python.exe main.py --historical-manifest work\historical-1914\provinces.json
```

左侧页签“地理数据 / 独立编辑工作区”提供现代/历史切换、显示隐藏、导入及诊断。“加载本地 1914 测试案例”加载三个独立层级，默认进入普鲁士行省。任意时刻只编辑一个来源；现代 ADM1 会被移出编辑槽，现代 ADM0 只能作为明确标注的参考底图，历史模式默认隐藏参考底图。

创建“德意志帝国”，使用画笔或 Ctrl+单击多选，再批量划归。MultiPolygon 全部部分共用同一 feature_id，因此飞地、岛屿整体涂色。Ctrl+Z / Ctrl+Y、橡皮擦、Esc、Home、中键或空格+左键平移、政治边界、国家标签及 PNG 导出均复用现有实现。

每个地理数据集是一个独立项目工作区；切换保留该工作区的 Editor、归属、文件路径、保存令牌和撤销栈。首次进入另一数据集只复制国家列表与国家 ID，不复制任何领土归属。此后国家列表的编辑也分别保存；**一个 JSON 只保存一个地理工作区**。关闭窗口会逐个检查所有有未保存修改的工作区，取消关闭会保留编辑结果。请分别保存各工作区。

现代项目继续写 schema 1，兼容 v0.3–v0.5。历史项目写 schema 2，保存数据集 ID、层级、年份、名称、版本、来源、许可、SHA256、CRS、覆盖范围及几何处理策略。打开历史项目之前，先导入其原清单并切换到相同工作区；不匹配或缺失数据会明确拒绝加载，当前项目不会被替换。地图本体不嵌入存档；迁移电脑时应带上原始数据与清单。

## 获取及本地导入

准备可复现的部分案例（输出目录必须不存在，不覆盖已有数据）：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_histogis.py --download
```

或指定已下载的官方固定版 ZIP：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_histogis.py --archive C:\Maps\histogis.zip --output work\historical-1914-new
```

通用导入：点击“导入 GeoJSON / Shapefile”，填写来源、许可、版本、年份、数据集 ID、层级以及源属性中的 ID/名称字段，保存新清单。Shapefile 必须先解压，至少提供同名 `.shp/.shx/.dbf/.prj`，可附 `.cpg`；编码默认 UTF-8，可指定 cp1252 等真实源编码。GeoJSON 可用 `$id` 读取顶层 ID。HGIS 各邦元数据名称字段为 `STAAT_NAME`，行省为 `PROV_NAME`；ID 字段应先检查实际文件，不能仅凭元数据假定唯一。

清单示例（**不是地图数据**，须替换文件与实际哈希）：

```json
{
  "dataset_id": "your-source-1914-states",
  "name": "真实来源的1914各邦边界",
  "year": 1914,
  "source": "https://publisher.example/catalog/record",
  "license": "真实许可条款或链接",
  "version": "发布者的实际版本",
  "sha256": "替换为实际SHA256",
  "file": "original.shp",
  "id_field": "OBJECTID",
  "name_field": "STAAT_NAME",
  "level": "state",
  "geometry_policy": "strict"
}
```

SHA256 计算：`from worldforge.historical import source_digest; print(source_digest('文件路径'))`。GeoJSON 使用原文件 SHA256；Shapefile 使用按固定顺序排列的各组件扩展名和 SHA256 的规范 JSON 再求 SHA256，覆盖 `.prj/.dbf` 等变化，且不依赖文件存放目录。

稳定 ID：`hist:<dataset_id>:<百分号转义的源ID>`。禁止缺失或重复 ID，不使用数组索引，不以名称匹配或自动迁移。相同命名空间的不同版本不能同时注册，需明确使用新命名空间；本轮没有复杂迁移系统。

存档还记录字段映射与处理管线的 `mapping_sha256` 指纹。即使原始文件未变，更改 ID 字段、名称/父级映射或 CRS/修复策略也不能静默重新解释旧存档；移动原文件路径不会改变此指纹。

## 坐标、拓扑与诊断限制

- pyshp 读取 Shapefile；pyproj 从真实 `.prj` 或 GeoJSON CRS 转为 EPSG:4326，固定 always_xy；二维 CRS、坐标范围、非有限数、环闭合都校验。GeoJSON 未声明 CRS 时按 RFC 7946 使用 WGS84；投影 GeoJSON 可通过明确的 CRS 声明/清单导入。
- 渲染仍使用等距圆柱投影 `(lon,-lat)`。内环、MultiPolygon 保留；跨日期变更线先按短边解缠、对齐内环，再在 ±180° 切分，避免横跨整张世界地图。
- 默认 `strict` 拒绝无效拓扑。HistoGIS 案例清单显式选择 `make_valid`，只修复内存中的派生几何，并在报告中记录受影响 ID；不覆盖原始文件，不以现代边界纠正历史数据。修复不是对历史准确性的验证。
- 同层重叠由空间索引候选筛选后计算正面积交集。覆盖对比只报告两个来源的交集及各自独有面积（平方度，诊断用途，不是实际土地面积）。没有可信覆盖掩膜时不能区分真实缺口、湖泊和他国飞地，明确报告未知，不填补。
- 重叠缝隙保留并报告；重叠处点击按稳定 ID 确定唯一候选，当前没有人工裁决工具。不同层级绝不同时参与同一次领土编辑，不叠加成“完整历史地图”。
- 历史导入与覆盖诊断目前在主线程执行，大型数据会短暂阻塞界面；现代 ADM1 仍后台加载并分批建图。本轮未优化滚轮缩放，未重写渲染引擎，未实现时间线或自由边界绘制。

## 验证与检查点

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py --smoke-test
.\.venv\Scripts\python.exe main.py --historical-manifest work\historical-1914\provinces.json --smoke-test
```

测试夹具中的矩形仅用于自动化验证，不是产品地图。真实案例测试使用上述固定发布物；未准备本地数据时会明确跳过，不能将跳过算作完整案例通过。

本项目目录没有 Git 仓库。修改前检查点为 `work/v0.6-baseline-df579a4d.zip`（已校验 ZIP），对应逐文件哈希在 `work/v0.6-before.json`。恢复时先解压到新的目录对比，不覆盖当前工作目录或用户存档。

PNG 导出会把数据集名称、年份、版本、SHA256、来源与许可嵌入 PNG 文本元数据；实际案例的引用和来源说明应与地图一起保留。
