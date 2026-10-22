# WorldForge v0.6.1 历史图层纠偏

已修复自动将普鲁士行省设为“1914地图”的入口、缺少注册状态和父子关系的问题。**尚未取得完整的 German Empire 1914 - States 原始各邦多边形，因此不能宣称已完成德二邦国级全图。** 系统将其作为明确不可用的目录项显示，不以子层补位。

## 启动脚本读取结果

本轮只读取和对照 CMD，未执行 CMD。修改前原版已保存在检查点 ZIP 中：

```bat
".venv\Scripts\python.exe" main.py --historical-manifest "work\historical-1914\provinces.json"
```

这证明旧入口直接加载的是普鲁士行省清单。CMD 是启动器，`main.py` 是程序入口，`provinces.json` 是配置清单，只有它引用的 `provinces.geojson` 才包含边界多边形。没有仅凭“1914”文件名认定内容。

修正后的 CMD 调用：

```bat
".venv\Scripts\python.exe" main.py --history-catalog
```

它展示注册目录，默认选中各邦层的缺失提示，不自动激活普鲁士；此模式中现代地图仅供参考，没有可编辑历史层。点击“返回现代 ADM1 编辑”可明确恢复现代项目编辑。

## 找到的数据及其实际用途

| 原核验文件 | 内容核验 | 实际用途 |
|---|---|---|
| work/historical-1914/provinces.geojson | FeatureCollection，14个要素，source_name 均为 Prussia Provinces 1914，adm_name 为 Province；有效时间包含1914-07-01 | 普鲁士内部行省，不能当成帝国各邦 |
| work/historical-1914/districts.geojson | 37条记录，source_name 为 Prussia Governmental Districts 1914；adm_name 包含 Governmental District 和 Commissariat | 普鲁士内部来源分类记录，不能宣称是帝国全部行政区 |
| work/historical-1914/empire-outline.geojson | 1个 Empire；source_name 为 German Empire Stateborders 1871 2；起止时间1871-02-27至1919-12-31 | 只读外轮廓，不含各邦划分，不将源标题直接改称完整1914边界 |
| “1871年北德意志邦联” | 项目根目录与本次会话目录未找到对应边界文件 | 独立禁用目录项，年份、来源、范围和数据许可待核验；未删除或改名未知文件 |

普鲁士行省中的不同记录起始于1871、1876、1878或1908等年份，终止于1918或1919；1914是源数据集和本轮筛选的快照年份，不是把每个要素的成立年份改写成1914。

## 修复后的目录与分层

```text
data/historical/
  registry.json                        显式注册白名单
  README.md
  prussia-1914/
    provinces/manifest.json + provinces.geojson + provenance.json + 审计
    districts/manifest.json + districts.geojson + provenance.json + 审计
  german-empire-1914/
    empire-outline/manifest.json + empire-outline.geojson + provenance.json + 审计
imports/                               未启用的导入、实验清单，不自动注册
examples/                              示例存档，不自动注册
work/historical-1914/                   保留原核验副本，不是正式入口
```

注册逻辑中的结构：

```text
German Empire 1914 [结构实体]
├─ German Empire 1914 - States [unavailable]
│  └─ Prussia 1914 [结构实体，无独立邦多边形]
│     ├─ Prussia 1914 - Provinces [enabled, scope=prussia, level=provinces]
│     └─ Prussia 1914 - Governmental Districts [enabled, scope=prussia, level=districts]
└─ German Empire 1914 - Outline [enabled, editable=false]
North German Confederation 1871 - States [disabled，独立历史数据集]
```

“各邦层缺失”的父级仍可提供正确的关系上下文，但不会凭关系节点生成地图。普鲁士行省仅允许编辑其14个源要素；此工作区没有现代德国、波兰、法国 ADM1，也没有其他帝国邦国的可编辑地块。

北德意志邦联在1871年转入德意志帝国，[美国国会图书馆的历史说明](https://blogs.loc.gov/law/2017/04/150-year-anniversary-of-the-adoption-of-the-constitution-of-the-north-german-confederation/)可用于核对这一过渡背景。它不能证明某个未找到的“1871邦联”文件准确，故保留请求的独立标识、注明待核验、不启用、不擅自改年。

## 规则与兼容

- 每套数据必须分开记录 dataset_id、display_name、year、geographic_scope、admin_level、source、license、editable；父子关系另用 parent_id，启用状态另用 status。明确区分地理范围名称与矩形 bounds。
- registry.json 是唯一正式入口，不扫描根目录或 imports/examples。新导入即使声称 status=enabled，也强制归为 experimental，默认不切换当前编辑来源、不启用编辑。正式 ID 不能被导入文件覆盖。
- 正式目录与清单的元数据须完全一致，再校验 SHA256、来源类别、要素数量和时间有效范围。循环父子、跨年父子、子层范围与父实体不一致会失败。
- 单一当前编辑槽；切换时清除旧选择、回到浏览工具、保留各自国家/归属/撤销栈和存档令牌。没有层级间自动转移归属，也不再自动复制另一年代的国家列表。
- 只读外轮廓和导入预览可选中、查看及导出，禁用创建国家、涂色、批量划归、撤销等编辑入口。现代 ADM0/ADM1 在历史目录模式中不参与领土编辑；进入现代编辑需明确切回。
- 新历史存档 schema 3 额外记录范围、层级、父节点和启用声明，PNG 同样嵌入范围元数据。v0.3–v0.5 的现代 schema 1、v0.6 的历史 schema 2 继续读取。旧历史档只在精确依赖与feature_id校验通过后绑定当前范围，不转换归属。
- 原始 GeoJSON、源ID和旧存档不修改。旧 v0.6 示例中“德意志帝国”只是用户架空国家名称，不是地图覆盖证明；为兼容保留原件，未自动改名或扩大领土。

## 来源与重点区域核对

实际边界来自 [HistoGIS 官方数据仓库](https://github.com/acdh-oeaw/histogis-data/tree/60c7453a5ebbf276fe7af3f975f6db2b519c1f08)，固定提交 `60c7453a5ebbf276fe7af3f975f6db2b519c1f08`，数据仓库 LICENSE 声明 CC BY 4.0。来源与作者的完整引用保存在各数据目录 provenance.json。

HGIS Germany [各邦目录](https://geo.nyu.edu/catalog/harvard-ghgis1914germany)存在，但本轮再次检查原始下载仍HTTP403，NYU转换下载返回失败。未提交邮箱或账户请求，未打包受限原文件。

对照来源记录与地理位置检查结果（是来源与位置核验，不是历史专家逐点重绘）：

| 区域 | 位置抽查 | 结果 |
|---|---|---|
| 东普鲁士 | Königsberg附近 20.50E,54.71N | 命中 Ostpreußen 行省 |
| 西普鲁士 | Danzig附近 18.65E,54.35N | 命中 Westpreußen 行省 |
| 波森 | Posen附近 16.93E,52.40N | 命中 Posen 行省 |
| 西里西亚 | Breslau附近 17.03E,51.10N | 命中 Schlesien 行省 |
| 阿尔萨斯—洛林 | Strasbourg附近 7.75E,48.58N | 不属于普鲁士行省；在发布者外轮廓内，但没有可独立编辑的邦国/领地要素 |

原数据仍有2个行省源要素、3个行政区源要素需要显式派生拓扑修复，及2对行省、8对行政区正面积重叠；不填补缺口，不据此宣称完整或准确的帝国全图。

## 启动及测试

普通现代编辑：

```powershell
cd E:\Codex\2026-10-21\worldforge-v0-1-python-3-12
.\.venv\Scripts\python.exe main.py
```

历史目录（不会自动激活普鲁士）：

```powershell
.\.venv\Scripts\python.exe main.py --history-catalog
```

明确加载普鲁士子层：

```powershell
.\.venv\Scripts\python.exe main.py --historical-dataset histogis-1914-provinces
```

也可在目录树中选中 Prussia > Provinces 后点击“加载所选正式层”。现代、行省、行政区各自保存项目，不会混合领土。选择不可用 States 会明确失败并保留当前数据，不用普鲁士替代。

验证：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py --smoke-test
.\.venv\Scripts\python.exe main.py --history-catalog --smoke-test
.\.venv\Scripts\python.exe main.py --historical-dataset histogis-1914-provinces --smoke-test
```

缺失层负向验收：`main.py --historical-dataset german-empire-1914-states --smoke-test` 应返回1并提示缺失，这是预期拒绝，不是成功恢复各邦地图。

本轮检查点：`work/v0.6-correction-baseline-36f9e742.zip`。没有 Git 仓库，没有重置用户工作区；未找到的根目录历史文件没有删除。原核验副本保留，以便追溯和旧档兼容。
