# Natural Earth 国界数据

- 数据集：Natural Earth Admin 0 – Countries，1:110m，v5.1.2。
- 官方介绍：https://www.naturalearthdata.com/downloads/110m-cultural-vectors/110m-admin-0-countries/
- 上游仓库：https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2
- 原始 GeoJSON：https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_110m_admin_0_countries.geojson
- 许可：Public Domain（公共领域）。官方条款：https://www.naturalearthdata.com/about/terms-of-use/
- 作者：Tom Patterson、Nathaniel Vaughn Kelso 及 Natural Earth contributors。
- 获取日期：2026-10-21；保留上游文件内容，未修改几何或属性。
- SHA256：`6866c877d39cba9c357620878839b336d569f8c662d3cfab4cb1dbe2d39c977f`

Made with Natural Earth. 本数据集是低分辨率概化地图，国家/地区划分和争议边界遵循上游数据，不表示本项目的政治立场。不用于测量或精确边界判定。

缺少文件时，在项目根目录运行 `.\.venv\Scripts\python.exe scripts\download_data.py`。
如网络受限，可从上述固定版本原始链接下载，保留文件名放入本目录，并核对 SHA256。

# v0.2 新增 ADM1 数据

- 文件：`ne_10m_admin_1_states_provinces.geojson`
- 数据集：Natural Earth 1:10m Admin 1 – States, Provinces。
- 固定仓库版本：v5.1.2（官方主题下载页另标其主题版本为 5.1.1，不混用两个版本编号）。
- 官方介绍：https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-1-states-provinces/
- 原始文件：https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_admin_1_states_provinces.geojson
- 许可：Natural Earth Public Domain（公共领域），条款：https://www.naturalearthdata.com/about/terms-of-use/
- 作者：Tom Patterson、Nathaniel Vaughn Kelso 及 Natural Earth contributors。
- 获取日期：2026-10-21，文件原样保存，未修改几何或属性。
- 字节：40,726,851；要素：4,596；Polygon：8,535；坐标位置：1,295,319。
- SHA256：`22d0e3ad85eb3e27f17cabf8ba2d50e554fbc27a87796ff891d958185da62fb5`

覆盖核查依据上游 adm0_a3：CHN 32（大陆31个省级单位加 Paracel Islands 要素）、USA 51（50州和哥伦比亚特区）、JPN 47。HKG 18、MAC 1、TWN 21 是上游单独分类。程序不补造缺失边界，不把上游分类定义为政治归属或中国省级行政区总数。全球行政区更新年份、层级划分及争议区域处理均继承该版本，不保证最新法定划分完整。

同版本 ADM1 以 adm1_code 建立稳定 ID，不以数组索引或名称作为 ID。下载脚本同时恢复 ADM0 / ADM1，默认 ADM1 加载校验 SHA256。实际几何未发现超过180度的相邻经度跳变，使用上游已切分的日期变更线表示；未做自动拓扑修复。


## v0.6 历史地理来源

详见 [历史数据说明](../docs/HISTORICAL_DATA.md)。Harvard HGIS Germany 原始文件未取得，不记录虚假 SHA256，也未打包受限原数据。实际核验案例使用奥地利科学院 HistoGIS 官方固定提交 `60c7453a5ebbf276fe7af3f975f6db2b519c1f08`（数据发布 LICENSE 为 CC BY 4.0），仅在本机 `work/historical-1914/` 供本地核验。逐源文件和组合文件 SHA256、作者、上游来源及修复记录保存在该目录的 provenance.json、各数据清单和 audit 报告中。没有用现代边界替代历史地块。完整 1914 年各邦分界仍缺失。


## v0.6.1 历史层级纠偏

正式历史入口为 `historical/registry.json`，地图原始字节不变，按普鲁士行省/行政区与帝国外轮廓分别组织。完整1914帝国邦国边界仍缺失，不将行省或轮廓冒充邦国级划分。新注册的名称、范围、层级、父节点和启用状态详见 [v0.6.1说明](../docs/HISTORICAL_LAYERS_v0.6.1.md)。原work核验副本及旧存档保留，没有根据文件名更改历史年份。

## v0.12.1 全球城市坐标底库

- 数据为 [Natural Earth 1:10m Populated Places](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/) 完整版，版本 5.1.2。作者为 Tom Patterson、Nathaniel Vaughn Kelso 及 Natural Earth 贡献者。按[官方条款](https://www.naturalearthdata.com/about/terms-of-use/)使用公共领域数据。
- 2026-12-17 获取[上游 v5.1.2 GeoJSON](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_populated_places.geojson)，与 ADM0、ADM1 共用下载脚本。文件 data/ne_10m_populated_places.geojson 共 19,359,003 字节，含 7,342 个不同的 NE_ID。
- 原始 SHA256 为 `9b8e3de09048ef00dfc70357dbb9fa324493f214b5e0ae4daf1aa79a8d10116b`。精简缓存 work/cache/places-5.1.2-v1.json 的 SHA256 为 `b5fef603f8b3444b3d64bf1d52466d88ea07d49f2a4d43f10857d4a78e04075a`。
- WGS84 经度和纬度取 LONGITUDE、LATITUDE 字段。部分要素的图面点与属性坐标有差异，项目统一采用属性坐标。缓存保留 NAME、NAME_ZH、SCALERANK、RANK_MAX、ADM0CAP、ADM0NAME 和搜索别名。底库的国家和首都信息仅供辨识。架空归属取自当前有效地块。
- 在项目根目录运行 `.venv\Scripts\python.exe scripts\download_data.py` 可校验并补齐原始数据，再生成缓存。运行时按规模级和经纬网格建立空间索引。仅将选用的城市及其修改保存到用户项目。

## v0.13.0 河流、湖泊及海岸裁剪数据

Made with Natural Earth. 使用 [Natural Earth 公共领域数据](https://www.naturalearthdata.com/about/terms-of-use/)，作者为 Tom Patterson、Nathaniel Vaughn Kelso 及 Natural Earth 贡献者。2026-12-17 从 [natural-earth-vector 仓库标签 v5.1.2](https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2/geojson) 取得以下 1:10m GeoJSON。表中图层版本对应官网下载页所列版本，仓库标签和 SHA-256 确定程序实际使用的文件。

| 图层 | 上游文件 | 字节 | SHA-256 |
| --- | --- | ---: | --- |
| [河流及湖泊中心线 5.0.0](https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-rivers-lake-centerlines/) | [ne_10m_rivers_lake_centerlines.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_rivers_lake_centerlines.geojson) | 7,307,743 | `bb854a900ecbd3b408df46d5e16e3e0f974ba55993f9d8b5c26e855273c0905a` |
| [湖泊及水库 5.0.0](https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-lakes/) | [ne_10m_lakes.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_lakes.geojson) | 5,043,554 | `2d036f53dedec578001c5c30c2959ee7d4eebc1306900fa4367c49929ec8f2d9` |
| [陆地 5.1.1](https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-land/) | [ne_10m_land.geojson](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_land.geojson) | 10,157,965 | `1ac90796408bc6ad6911d69448485d3c4dbf2190370080368a09976e1c9f7416` |

- 原始河流与中心线共 1,455 条记录。湖泊数据共 1,355 条记录，含湖泊、碱性湖和水库。使用全球主数据集，未混入其他年份、历史湖泊或区域补充数据。
- 陆地数据只参与离线海岸裁剪和里海提取。里海取自欧亚大陆多边形的真实内环，扣除其内部的 16 个陆地岛屿。湖面保留多面与内环，两个无效湖泊要素在派生索引中修复。保留 WGS84 经纬度，转为场景坐标时对纬度取负。
- `scripts/download_data.py` 校验原始字节，`worldforge/hydro_data.py` 构建只读查询所用的派生索引，原数据与项目地块保持独立。[操作与缓存说明](../docs/HYDROGRAPHY_v0.13.0.md)列出视野分级和已知限制。

## v0.13.2 全球地形阴影

2026-12-18 归档。v0.13.1 与 v0.13.2 共用以下源文件。发布标签保留下载脚本、校验值和处理代码。原始影像及派生缓存仅在本地保存。

- 数据为 [Natural Earth 1:10m Shaded Relief Basic](https://www.naturalearthdata.com/downloads/10m-raster-data/10m-shaded-relief/) 中等分辨率灰度晕渲影像。2026-12-18 取得 [SR_LR.zip](https://naturalearth.s3.amazonaws.com/10m_raster/SR_LR.zip)。Made with Natural Earth. 按[官方许可](https://www.naturalearthdata.com/about/terms-of-use/)使用公共领域数据，主要作者为 Tom Patterson 和 Nathaniel Vaughn Kelso。
- 官网中等尺寸下载项标为 3.2.0，实际包内 `SR_LR.VERSION.txt` 写明 2.0.0。两处版本信息不同，下载脚本以实际 ZIP 的 SHA-256 锁定数据。若上游换包，须重新核对内容、配准和校验值。
- `SR_LR.prj` 标识 WGS84。GeoTIFF 给出 EPSG:4326、PixelIsArea 和西北角外边界 (−180°, 90°)。`SR_LR.tfw` 中左上像元中心为 (−179.98888888888889°, 89.98888888888889°)，像元宽度和高度分别为 1/45° 和 −1/45°。原图 16,200 × 8,100，8 位单通道。
- v0.13.2 沿用[欧洲原型](../docs/TERRAIN_v0.13.1.md)的影像与配准，按纬度分 16 带读取全球像元。每块预留 32 个源像素用于滤波，东西两端循环取样，南北两端不循环。采用上节 1:10m 陆地、湖泊及水库面生成遮罩。保留 Plate Carrée，经度为 X，纬度取负为 Y。原图表达光照明暗，不能用于高程测量。

| 文件 | SHA-256 |
| --- | --- |
| `SR_LR.zip`（25,179,752 字节） | `e3aa47b13aff26e1b4b3792a94100d8667d3147046aeac7840be00a15f839d18` |
| `SR_LR.tif` | `a1eff0fafa6703413fc7d0d4eeb7ee32131c57b63ead5314d7a9f97bfce54711` |
| `SR_LR.tfw` | `8831aca96d1841e26aac6b198a975d50c5bc3989d09a462b3d361fd0bbc28643` |
| `SR_LR.prj` | `3259f0e55290a82b1350646f604e8a7ee1e2136c0320a40fad838ab40819fff8` |

原始包保存在 `data/terrain/`，派生瓦片在 `work/cache/`。两者均排除在 Git 之外。关闭程序后运行 `.\.venv\Scripts\python.exe scripts\download_data.py --terrain` 可重新准备，详见[全球地形阴影指南](../docs/TERRAIN_v0.13.2.md)。

## v0.13.3 全球海洋深浅

2026-12-19 经用户验收批准正式归档。发布源码保留下载脚本和校验值，原始海洋数据及派生缓存保留在本地。

- 2026-12-18 从 Natural Earth 官方存储取得 [1:10m Bathymetry 全套 ZIP](https://naturalearth.s3.amazonaws.com/10m_physical/ne_10m_bathymetry_all.zip)。[官方数据说明](https://www.naturalearthdata.com/downloads/10m-physical-vectors/10m-bathymetry/)的整包版本和包内 12 份 VERSION.txt 均为 4.1.0。本版锁定整包，不混用单层下载项。
- Made with Natural Earth. 采用[公共领域许可说明](https://www.naturalearthdata.com/about/terms-of-use/)。等深面由 SRTM Plus 制作，原始制图数据对 200 米等深面及岛屿、陡坡附近的形状做过概化。插值色阶仅表达相对深浅。
- 本地原件 `data/ocean/ne_10m_bathymetry_all.zip`，15,577,186 字节，SHA-256 为 `9c5ea31402e5eb322a49f56136bfdc2732ab4e60c85720a4f83606f08088e5c2`。脚本逐层检查 WGS84 配准、版本和深度字段。深度以米为单位，分层为 0、200、1,000、2,000、3,000、4,000、5,000、6,000、7,000、8,000、9,000、10,000。
- 复用上文 Natural Earth 1:10m v5.1.2 陆地和湖泊遮罩。预处理沿用 Plate Carrée，按相邻等深面距离插值并在海域内平滑。缓存指纹包含原包、两份遮罩数据、调色板、投影、算法版本和瓦片规格。原包和派生 SQLite 均排除于 Git。
- 运行 `.\.venv\Scripts\python.exe scripts\download_data.py --ocean-only` 只准备海洋。详见[海洋深浅使用与恢复说明](../docs/OCEAN_v0.13.3.md)。

## v1.0.0 离线发行数据

安装包随附上述 Natural Earth 的原始 ADM0 和 ADM1，以及派生城市目录、水系空间索引、地形和海洋 SQLite 静态瓦片。投影与 ADM1 字节保持不变。版本、源文件和算法沿用上述记录。安装目录的 _internal/resources.json 列出各个内置文件的实际 SHA-256。首次启动核对大数据库，后续按文件状态复核。自然图层缺失时可重新运行同版本安装包恢复。源码构建用 packaging/maps.json 固定输入。

历史目录提供元数据与清单。未分发另行取得的历史矢量文件。原创示例仅包含架空归属、旗帜和展示配置，使用相同的真实地理底图。不会将个人项目、参考图片、导出结果、原始地形或海洋下载包纳入发行文件。
