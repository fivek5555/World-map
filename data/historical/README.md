# 正式历史地理注册目录（v0.6.1）

唯一注册入口为 `registry.json`。应用不扫描根目录、work、imports、examples，也不根据文件名推断年代或行政层级。`enabled` 只表示目录允许显式加载，程序启动不自动选择历史编辑层。

```text
German Empire 1914                         [结构实体，无多边形]
├─ German Empire 1914 - States             [缺少各邦边界，不可编辑]
│  └─ Prussia 1914                         [邦实体，无独立邦多边形]
│     ├─ Prussia 1914 - Provinces          [14个普鲁士行省，可显式加载编辑]
│     └─ Prussia 1914 - Governmental Districts [37条来源记录，可显式加载编辑]
└─ German Empire 1914 - Outline            [1个外轮廓，只读参考]

North German Confederation 1871 - States  [独立待核验条目，未启用，无数据文件]
```

父级各邦数据缺失不妨碍单独查看或编辑已核验的普鲁士内部数据，但不会生成父级多边形、补齐其他邦国或赋予帝国全图覆盖含义。结构实体不是领土地块。

正式图层元数据要求：`dataset_id`、`display_name`、`year`、`geographic_scope`、`admin_level`、`source`、`license`、`editable`；另有 `parent_id`、`status`、`coverage_note`。清单必须与注册目录完全一致，并通过 SHA256、要素数量、来源类别和有效日期核验。

实际多边形来自奥地利科学院 HistoGIS 官方数据发布固定提交 `60c7453a5ebbf276fe7af3f975f6db2b519c1f08`。该数据仓库 LICENSE 声明 CC BY 4.0；作者及上游来源、每个原始要素的 URL/SHA256 保留在各目录 `provenance.json`。其历史 `manifests` 字段是旧准备路径记录，应用仅按本目录 `registry.json` 解析当前清单。

普鲁士内部数据参考 Census Mosaic、HGIS Germany 属性、Woldan 地图与 OpenStreetMap，不能称为 Harvard 原始 HGIS 边界文件。对外分发前应保留引用并核查上游条件。本次仅规范本地数据位置；原 `work/historical-1914/` 核验副本保留原样，不再作为正式加载入口。

帝国外轮廓的源 `source_name` 是 `German Empire Stateborders 1871 2`，时间字段为 1871-02-27 至 1919-12-31；它不含各邦分界，且未独立证明每次历史变化，故只读。不能因文件目录写着 1914 就把它当成完整的 1914 邦国地图。

目前没有可用的完整各邦分界或阿尔萨斯—洛林独立地块。HGIS Germany 官方各邦目录虽然存在，但本轮原始下载仍 HTTP 403，NYU GeoJSON 生成下载仍失败。条目明确保持 unavailable，未使用现代边界或普鲁士子层替代。
