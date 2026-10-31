# WorldForge v0.10.0 最终性能与测试验收（2026-10-30）

本报告更新 PERFORMANCE_v0.10.0.md 中前一轮“7错误/1跳过”的阶段性结论。未提交、未合并、未创建标签。

## 回归与历史数据

完整回归 **277项，109.678秒，零失败、零错误、零跳过**。日志：outputs/final-v0100-regression-all.txt。Windows启动检查：ADM1=4596，4.75秒，exit=0。

此前7处错误都是独立工作树缺少被Git忽略的 provinces.geojson，异常为 FileNotFoundError / 历史加载包装后的读取失败，不是几何断言或业务逻辑回归。失败入口如下：

| 测试文件 | 失败入口 |
|---|---|
| tests/test_historical.py | `setUpClass (test_historical.RealHistoricalCaseTests)` |
| tests/test_historical_registry.py | `test_real_focus_regions_are_prussian_subdivisions_not_empire_states (test_historical_registry.RegistryTests.test_real_focus_regions_are_prussian_subdivisions_not_empire_states)` |
| tests/test_historical_registry.py | `test_archive_scope_mismatch_does_not_replace_editor (test_historical_registry.RegistryUITests.test_archive_scope_mismatch_does_not_replace_editor)` |
| tests/test_historical_registry.py | `test_parent_child_switch_unique_source_and_retained_history (test_historical_registry.RegistryUITests.test_parent_child_switch_unique_source_and_retained_history)` |
| tests/test_reference_ui.py | `test_historical_geography_schema4_keeps_scope_and_territory (test_reference_ui.ReferenceUITests.test_historical_geography_schema4_keeps_scope_and_territory)` |
| tests/test_region_ui.py | `test_workspaces_keep_separate_region_sets (test_region_ui.RegionUITests.test_workspaces_keep_separate_region_sets)` |
| tests/test_regions.py | `test_historical_dataset_roundtrip_and_cross_members_rejected (test_regions.RegionTests.test_historical_dataset_roundtrip_and_cross_members_rejected)` |

完整旧异常栈见 outputs/perf-v0100/regression-verified.txt；恢复精确匹配已有清单的真实数据后，这些入口全部通过，RealHistoricalCaseTests 的3个测试也真正执行。没有删除或跳过失败测试。

数据来自奥地利科学院 HistoGIS 固定提交 `60c7453a5ebbf276fe7af3f975f6db2b519c1f08`，CC BY 4.0。官方ZIP SHA256 `bb5e64b6c6c8cd66b00196ad39cf06c6c82792485bcfd19e84784eb8efb1468c`。通过已有 prepare_histogis.py 生成独立副本，再由 bootstrap_history_tests.py 对照已有manifest逐字节SHA验证，仅创建缺失文件；已有不同文件会拒绝覆盖。没有读取原v0.9.2目录。provinces 14、districts 37、empire-outline 1；逐文件SHA见 outputs/history-fixture-install.txt。它们不是完整1914帝国邦国图。

原来1项可选旧档测试依赖 outputs/ 中不存在的个人示例，现用 tests/fixtures/prussia-schema2.json 格式夹具作为回退。夹具从受跟踪v0.6.1示例移除新字段、改schema并重算校验值而来；不是声称找回或测试过用户原始旧存档。保留原有ID绑定与拒绝覆盖断言。

复现（下载只写本工作树）：
```powershell
.\.venv\Scripts\python.exe scripts/prepare_histogis.py --download --archive work/acceptance-histogis-60c7453.zip --output imports/acceptance-histogis-1914
.\.venv\Scripts\python.exe scripts/bootstrap_history_tests.py --prepared imports/acceptance-histogis-1914
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 冷启动方法与三轮数据

Windows原生Qt，4596基础地块、约129万节点。基准有cProfile开销，每轮独立进程；没有清空Windows文件系统缓存，故“冷”指Python进程/派生缓存状态，不代表断电后的磁盘冷读。setup从现代底图就绪后开始，不含首次异步加载与Qt基础图元创建。cold_open同样从底图就绪后开始。

paired_off / paired_persistent 是同一阶段交替对照，区别仅精确海岸缓存开关；verified_reuse 是随后加入已验证加载对象复用的三轮。current_empty 为最终代码每轮全新持久缓存目录；仍需首次计算精确海岸。cold_open_before / after 使用冻结的前一阶段代码与当前代码交替运行，均命中海岸缓存，隔离重复解析和图元复用收益。完整原始值见 outputs/final-cold-comparison.json；没有选取最好一轮。

| 场景 | 三轮秒数 | 中位数秒 |
|---|---|---|
| paired_off/setup | 46.091, 47.355, 44.253 | 46.091 |
| paired_persistent/setup | 25.747, 28.155, 27.420 | 27.420 |
| verified_reuse/setup | 15.364, 16.453, 16.618 | 16.453 |
| current_empty/setup | 35.907, 35.730, 35.276 | 35.730 |
| cold_open_before/cold_open | 38.873, 38.023, 35.608 | 38.023 |
| cold_open_after/cold_open | 16.789, 16.287, 16.437 | 16.437 |

同阶段海岸缓存对照setup中位数46.091→27.420秒（-40.5%）；配对冷重开38.023→16.437秒（-56.8%）。当前代码空持久缓存35.730秒，命中16.453秒；二者为分批测量，约-54.0%仅作观察，不宣称严格因果百分比。用户之前18.4/21秒样本处于不同系统负载/测量条件，不与当前profile结果直接算收益。真正首次无缓存等待仍未解决。

全部热操作也报告，单位秒，括号为相对同阶段paired_off中位数变化；这些小量级指标受刷新/系统负载影响，不宣称本轮优化了它们：

| 指标 | paired_off | 最终verified_reuse | 变化 |
|---|---|---|---|
| single_cut | 0.2017 | 0.1656 | -17.9% |
| multi_cut | 0.1734 | 0.1499 | -13.6% |
| ten_cuts | 1.5157 | 1.5331 | +1.2% |
| undo | 0.0808 | 0.0781 | -3.4% |
| redo | 0.0769 | 0.1005 | +30.6% |
| zoom_refresh | 1.4675 | 1.7485 | +19.1% |
| pan_refresh | 0.2975 | 0.3784 | +27.2% |
| draw | 0.4453 | 0.4787 | +7.5% |
| batch_assign | 0.2439 | 0.1644 | -32.6% |
| save | 0.2759 | 0.2889 | +4.7% |
| reopen | 0.6798 | 0.7134 | +4.9% |

redo、缩放刷新、平移、显式绘制和热重开有退化，不能用本次冷启动收益掩盖。未改动已验收的局部切割算法；本轮带profiler/系统负载下单切约0.166秒、十切1.533秒，不能冒称稳定复现先前73ms/0.768秒。配对冷重开的热重开0.783→0.812秒（+3.6%）。

## 阶段瓶颈

示例cold_open before-1→after-1的cProfile累计耗时（秒；父子调用重叠，不能相加）：

| 阶段 | 前 | 后 | 结论 |
|---|---:|---:|---|
| 整体open_project | 38.873 | 16.788 | profile示例，非三轮中位数 |
| 重复load_geojson | 11.492 | 0 | 复用底图异步加载器已校验的同一对象 |
| verified_base累计 | 17.465 | 4.937 | 仍逐次重新SHA核验 |
| BaseMap几何与STRtree建立 | 5.731 | 4.810 | 主要是4596份Shapely构建，树建立本身较小 |
| add_layer累计 | 9.036 | 增量复用 | 未变Qt图元不重新生成 |
| LOD sync累计 | 12.016 | 11.492 | 首次单位轮廓仍昂贵 |
| 政治feature_geometry累计 | 6.333 | 6.140 | 精确面/派生边界仍有开销 |
| land_cache.load | 无/首次计算 | 0.677 | 包含WKB有效性检查0.644 |
| 四次基础SHA读取 | 保留 | 0.124 | 不是主瓶颈 |
| 三次修改几何validate | 保留 | 0.137 | 包含有效集合业务验证 |

初次现代底图读取在后台线程，main线程cProfile不会完整捕获线程CPU；不能把cold_open中的0次重复解析说成完全无需读取GeoJSON。启动smoke 4.75秒涵盖正常现代底图加载。最终workspace profile样本中，BaseMap约4.59秒、LOD约11.40秒，单位边界转QPainterPath约3.79秒。political/label缓存仍复用；小型验收国家首次标签不是本样本主热点，不能外推为大型欧洲国家首次标签已提速。没有引入高风险全面延迟初始化或线程改造。

## 缓存与正确性

loader保留最多2个双SHA校验的不可变加载凭据；cow在复用前再次读取源SHA，并核对路径、层级、对象身份与来源指纹。源字节变化即拒绝。基础STRtree同进程复用，局部切割沿用已验收的增量命中策略。

可删除的派生缓存：work/cache/exact-land-v1。exact-land-v1 + 源SHA + 数据层 + Shapely/GEOS版本为键；ZIP内仅JSON清单和WKB，WKB SHA/ZIP CRC/大小/坐标范围/几何有效性均验证，损坏或旧版本回退真实计算。不使用pickle，不缓存替代原始数据，不绕过源SHA。单文件64MiB、最多8份/128MiB，新条目满额停止写入，不自动清理用户文件。原子写入；算法变动需提升版本。人工清理仅限退出程序后本工作树该派生缓存目录；不需要为运行清理。实际世界缓存约6.65MB。新增4项缓存测试及加载对象复用/源变化拒绝测试。

## 原生Windows GUI

scripts/qa_cow_world.py 用QTest向真实windows后端视口发送按下/50次移动/释放，完成预览确认；随后验证完整集合4596→4602、源对象复用、混合新旧地块批量归属、撤销重做、X关闭不改正式集合、保存重开、LOD0/1/2及PNG。输出9份修改几何，162570字节。结果与截图：outputs/final-acceptance/gui-response/。已查看confirmed.png，两个国家颜色、切割线与背景边界可见。这里是自动化原生GUI验收，不冒充用户人工验收。

实际确认0.167秒、保存0.327秒、热重开0.545秒。stroke_and_preview总6.958秒含50次QTest移动/事件等待，不能当纯切割算法耗时。20ms Qt心跳最大间隔：workspace 21980ms，绘制及预览232ms，确认后刷新840ms，重开后刷新1305ms。说明工作区建立仍长时间阻塞，确认/重开绘制仍有可感知停顿；不能声称无卡顿或用CPU结果代替FPS。

## 数据与Git保护

审计 outputs/final-acceptance/audit.json：14项既有运行数据/配置SHA无变化，个人worldforge-project.json SHA无变化，三份独立备份ZIP CRC通过，暂存区空，diff --check通过。main/HEAD均c61eaf48d568433c26ad54b14879aa09fe4afea0，分支feature/freehand-borders-v0100，stash保持4c8161314f207c3134f3e3f61fc0b33ca16cdef7。新增三个历史GeoJSON是按清单补齐的忽略文件，不是覆盖已有文件。未访问原目录，不能声称本轮重新校验了那里152项保护文件；原目录与个人存档均无写入操作。

本轮代码改动集中：loader.py、cow.py、freehand_ui.py、lod.py、land_cache.py；工具benchmark_cow.py、profile_cow.py、qa_cow_world.py、bootstrap_history_tests.py；测试test_cow_performance.py、test_land_cache.py、test_historical_registry.py及schema2夹具；此前v0.10.0未提交改动全部保留。完整待审清单另见 outputs/final-acceptance/git-status.txt。

仍有限制：首次精确几何/派生边界构建较慢且阻塞主线程；没有承诺解决长期内存增长；复杂大范围切割仍同步执行；旧schema6不自动迁移；源文件缺失/指纹不符仍安全拒绝，未开发重新定位界面。保留全部已验收局部性能优化。本轮不正式归档。

历史数据来源与许可沿用 data/SOURCE.md、docs/HISTORICAL_DATA.md 和各manifest/provenance；本轮按固定清单恢复副本，不更改原始几何或来源元数据。

## 正式归档复核（2026-10-31）

用户已批准正式归档。上文“本轮不归档”等表述为2026-10-30阶段记录；本次仅在全部复核通过后提交，并在新建的独立main集成工作树执行ff-only合并。

本版本是内部开发里程碑，不宣称达到公开发行性能要求。首次工作区仍可能阻塞约22秒，确认切割后的刷新有可感知停顿；schema 6不自动迁移且禁止schema 7静默覆盖；源数据缺失或指纹不匹配时拒绝恢复；同进程热缓存与跨进程冷启动统计不得混用。

归档复跑：277项，63.010秒，OK（零失败、零错误、零跳过）。Windows启动smoke通过，详情保存在本工作树 outputs/archive-v0100-tests.txt 和 archive-v0100-smoke.txt。正式审核清单36个文件，个人存档不在清单中。
