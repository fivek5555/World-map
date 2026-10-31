> 以下含MVP、schema 7与优化过程的阶段记录。最终状态以[最终验收](FINAL_ACCEPTANCE_v0.10.0.md)为准：历史GIS环境缺口已补齐，277项完整回归通过。

# WorldForge v0.10.0 — schema 7 完整有效地块集合

最新性能优化结果见 [PERFORMANCE_v0.10.0.md](PERFORMANCE_v0.10.0.md)。本文后面的秒级计时保留为优化前记录，不代表当前热缓存性能。

## 当前操作

仅在独立工作树 E:\Codex\worldforge-v0100-freehand 开发，分支feature/freehand-borders-v0100，main/HEAD基线c61eaf48d568433c26ad54b14879aa09fe4afea0，未提交/合并/标签/上传。

启动 `.\.venv\Scripts\python.exe main.py`。在现代完整地图点击“建立完整手绘工作区”，不再把所选地块当成整个地图。工具栏“绘制边界”进入画线：左键穿过地块，松开预览，确认才切割。X/Esc只取消未确认线和预览，正式数据不回滚。

所有未修改基础地块保持原稳定ID、原几何对象、归属及Region成员。切割后以子地块替换父地块；子地块继承归属，Region中父成员替换为全部子成员。新子地块UUID只在预览生成，确认后持久化，重做和重开复用同一组ID。可以将未修改地块与子地块混合多选、批量划归国家。

当前现代数据路径来自启动时GeoJSONSource（默认data/ne_10m_admin_1_states_provinces.geojson，也可通过main.py --adm1-data指定）。文件必须与当前项目基础数据SHA和完整稳定ID/几何一致。基础数据不在Git中，需要另行备份；新工作树中的Natural Earth数据已通过既有固定版本脚本独立下载并SHA验证，不从原工作目录复制。

## schema 7

JSON envelope仍含format/schema_version/payload/sha256，整个payload采用规范JSON SHA256校验。

payload字段：

- engine: cow-v1。
- base: 基础数据文件绝对路径、原DatasetRef（来源、版本、SHA256、层级）及基础稳定ID集合指纹。读取前后都校验文件SHA，拒绝读取期间变化。
- business: 完整国家信息、完整有效地块归属、Region及成员、当前国家、显示设置、参考图片与配准/微调等原业务状态。缺少ownership键表示该有效地块未归属，不表示地块被遗漏。
- replacements: 基础父ID到当前叶子子地块ID列表的替代关系。
- features: 仅存修改/独立自定义几何，不存基础ADM1全量几何。子地块保留parent_feature_id，并记录base_feature_id以支持连续切割追溯基础源。

内存中的BaseMap持有只读源对象、空间索引和几何缓存；Project.custom_features是统一有效集合的物化视图，未修改项直接复用基础MapFeature。保存时不写这份全量视图，只导出基础引用和差量。渲染、命中、业务操作和保存重开均依据同一有效集合。

schema7读取必须取得明确的基础文件：缺失、内容变化、ID集合不符、未知父ID、重复/无效子ID、非法重叠、子块未完整覆盖父块、业务悬空引用均拒绝。不会按位置/名称或其它版本地图自动替代。当前基础路径为绝对路径；移动基础文件后的可视化重新定位界面尚未实现，需恢复到明确路径后读取，不能手改存档绕过校验。

## schema 6 安全边界

旧存档继续按局部项目读取，窗口明确提示“不代表完整地图”，不自动补齐源地块或猜测归属。禁止schema7直接覆盖schema6文件，即使传入overwrite也拒绝，要求另存新文件。没有实施旧档迁移、位置匹配或来源猜测。

复杂迁移界面按本轮范围暂不实现；未来必须用户明确选择完整源项目、验证来源及ID、展示冲突、独立备份并确认另存新文件。

## 校验和容量

只读基础数据单独设置2万地块、500万节点、512MiB文件安全上限，不受旧2000地块/50万节点限制；已验证4596地块约129万节点。差量几何继续限制2000地块、50万节点；单次路径10000采样点、最多50个候选父块、每父块最多64个片段。无效源几何、自交/闭合绘线、无有效切割、覆盖不一致或过小碎片均拒绝。跨日期变更线绘线拒绝，不进行隐式拓扑修复。

已有基础数据的几何不被本程序自动修复。基础文件中原有复杂/无效部分可以保持只读，但尝试切割无效源地块时会明确失败。独立自定义几何在数据模型中要求显式independent_custom标记并校验与有效基础及其它修改几何无重叠；本轮不提供自由创建大陆UI。

绘制移动只更新临时线，确认以一条组合事务更新几何、归属、Region。LOD0同国子块内部边界隐藏是预期行为，LOD2恢复全部地块边，改归属后显示真实政治边界。COW活动时不再重复叠加旧现代只读背景。海岸缓存可复用保持覆盖不变的基础几何；本次测量尚未显示端到端明显收益。

## 三地块复现对比

修复前：源A/B/C，选择A/B建层后有效地块只有2个；C虽然作为背景显示，但无法选择。X关闭前后场景与正式模型不变，根因并非X回滚。

修复后：选择A/B时建立的是完整A/B/C工作区，有效集合始终为3个；X后同一场景、同一ID集合，C可正常鼠标点击。只切割A时A被两个子块替代，B/C保留，混合多选划归新国家、Region成员展开、撤销重做、保存重开通过。

记录/截图：outputs/cow-three-fixed/result.json、preview.png、after-X.png；专项日志outputs/schema7-native-final.txt。

## 完整世界GUI和性能

原生Windows完整4596地块场景通过：内存复用全部源对象；绘线穿过多个实际相交源块后有效集合4602项，存档仅9项修改几何，155401字节（约152KiB）。未修改地块与子块混合归属、X关闭模型不变、保存重开、三级LOD和PNG通过，两份基础GeoJSON哈希不变。记录/截图：outputs/cow-world-native-cached/。

两次测量（秒）：

| 操作 | 首轮 | 缓存调整后复测 |
|---|---:|---:|
| 建立工作区 |17.792|18.020|
| 切割预览 |0.0372|0.0371|
| 确认及刷新 |14.054|13.983|
| 保存及校验 |7.837|7.770|
| 重开及重建 |26.081|26.980|

这些是CPU端到端计时，不是FPS；没有明显收益，重开有波动/退化。源文件校验、几何缓存、完整场景重建和政治/海岸路径构建仍会阻塞主线程，当前不是无卡顿版本。图层数量正确性已修复，秒级建立/确认/加载仍为已知限制。

## 回归及环境

原生Windows手绘/schema7专项10项通过（最终1.376秒），容量专项3项通过（0.044秒）。新增覆盖C点击、关闭X、多源混合归属、Region继承、源文件缺失/篡改拒绝、禁止覆盖schema6、基础容量与差量容量区分、基础对象不可原位替换。

完整回归265项，47.566秒，7处错误均为独立工作树缺少普鲁士1914历史GIS文件，1项跳过。没有把缺数据错误改为跳过，也不能宣称全量通过。日志outputs/schema7-regression-complete.txt。最后局部调整（明确旧层提示、独立子块追溯以及GUI实际点击C）后原生专项及容量测试再次通过。

启动检查ADM1=4596、exit=0，5.19秒。pip check和git diff --check通过。

未操作原v0.9.2工作目录、个人项目、备份；未清理stash。所有验收存档均新建于outputs或临时目录，绝未迁移用户旧档。本轮未重新读取原工作目录个人文件做独立SHA审计，不将“没有写操作”夸大为重新完成152项校验。

## 修改模块及复现

- 新增worldforge/cow.py：只读基础、有效集合校验、差量编码和严格恢复。
- project.py：COW状态及命令更新；regions.py：已校验有效集合内的源ID兼容。
- storage.py：schema7分发/校验、旧档覆盖保护；保留1～6读取。
- freehand.py/freehand_ui.py：完整工作区入口、源缓存复用、差量切割和原子继承。
- extraction_ui.py/context_layers.py/lod.py：统一显示来源、空层缓存修正、基础海岸缓存。
- tests/test_cow.py、test_freehand_ui.py、scripts/qa_cow_world.py：容量、三地块和实际世界验收。
- 原MVP涉及的入口/标题、基础手绘测试、说明文件继续保留于本功能分支。

```powershell
cd E:\Codex\worldforge-v0100-freehand
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
$env:QT_QPA_PLATFORM='windows'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_freehand*.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_cow.py -v
```

scripts/qa_cow_world.py固定写入新的outputs/cow-world-native-cached目录，若已存在会拒绝，不覆盖已有结果。可通过 --output-dir 指定另一个未使用的输出目录后复测；脚本只读本工作树下载的基础数据。
