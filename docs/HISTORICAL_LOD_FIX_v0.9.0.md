# WorldForge v0.9.0：历史编辑与统一 LOD 修复

## 根因与范围

历史可编辑图层一直使用 ADM1 编辑槽和原 DetailController。真正绕过 LOD 的是上次增加的 ContextLayers：它为现代只读背景、历史只读叠加各自建立填充/描边图元，但 sync() 固定显示全部描边。旧测试也明确要求这些源图元在所有LOD均可见；本次按新要求修正该预期。参考图片的印刷线条是另一种来源，不是矢量LOD失效。

现在所有矢量层使用 view.lod.policy 的同一个 level，没有第二套缩放阈值。继续沿用上升4/12、下降3.2/9.6逻辑像素/地图度；迟滞、滚轮、Home、fitInView、窗口缩放及历史工作区切换均复用原链路。欧洲视角是否进入LOD2取决于实际窗口和地图范围，不按“欧洲”地名强制降级。

## 显示规则

| 等级 | 当前编辑层 | 现代只读背景 | 历史只读叠加 |
| --- | --- | --- | --- |
| LOD 0 | 中性未归属区域、国家填色和真实政治边界；隐藏普通内部线 | 融合陆地底色、实际架空国家填色/边界；隐藏ADM1内部线 | 融合覆盖轮廓、国家填色/边界；隐藏内部线 |
| LOD 1 | 原有Region轮廓；用户历史层还显示未分组历史地块轮廓 | 仅已有现代Region轮廓及实际政治边界 | Region轮廓和未分组历史地块轮廓及实际政治边界 |
| LOD 2 | 全部精细地块边界 | 全部现代ADM1源边界 | 全部历史源边界 |

所有等级保留政治边界，混合归属Region内的实际国界不会被合并掉。两个不同国家即便颜色相同也保留边界。当前激活数据集仍是唯一命中/编辑数据源；隐藏描边不改变空间索引、选择或批量编辑。选中高亮和提取候选预览不随LOD隐藏。标签继续使用原有独立缩放和自动/始终/隐藏设置。

现代参考低LOD陆地与海岸线沿用现有低分辨率ADM0来源，但先溶解所有国界，仅保留陆地轮廓；它不生成任何架空政治边界。政治几何始终来自该工作区真实ownership及其基础地块。精细LOD恢复原始ADM1轮廓，不修改GeoJSON。局部历史数据的融合外轮廓只表示已创建地块的覆盖范围，不能据此推断完整历史海岸或国界。

参考图片保留原位置、微调、透明度及印刷线条；需要比较线条来源时，可用右侧参考图片显示开关。LOD不尝试擦除栅格图片里的线。现代/历史工作区仍分别保存；本次不扩展存档格式、不把显示LOD自动写成地理数据。已有窗口重开项目保留手动显示选择，新窗口按实际视图重新自动判断LOD。

## 缓存与性能方法

ContextLayers复用 PoliticalGeometry、geometry_path、border_pen，按数据集持有源路径、国家融合轮廓及Region轮廓。几何变化才重建源图元；归属/国家颜色/Region成员改变时更新相关派生缓存，颜色变化不重建基础路径。缩放仅更新可见性。ContextLayers.sync 有签名早退，同LOD内缩放不会遍历全部参考图元。细节级别不再重复绘制低分辨率海岸路径。PNG直接使用相同缓存图元和可见性，不另做一套LOD判断。

工具：scripts/benchmark_historical_lod.py；Windows Qt offscreen、1900×1000窗口，4,596个真实ADM1，独立演示项目包含1个已提取历史地块、既有配准/微调的普鲁士参考图片和架空国家。现代只读工作区为新载入的未涂色背景，不能把这些数值推广为任意复杂个人存档；4个历史地块及现代国家归属另由原生GUI验收覆盖。

每场景预热一次，再采样3轮，表中为中位数。event为直接调用view.scale(1.02,1.02)的耗时，refresh为processEvents，draw为显式viewport.render到QImage；本表不是原生鼠标滚轮延迟或屏幕FPS。真实滚轮与Home有独立自动化测试。初次打开数据的冷开耗时各采1次，包括创建派生显示缓存，不能当作多次冷启动统计。

输入：outputs/v090-selection-real-gui/extracted-demo-project.json；前后原始数据分别在outputs/v090-context-lod-before.json和outputs/v090-context-lod-after-v2.json。早期试验输出after.json并非最终方案，最终比较用after-v2.json。

| 场景 | 实际比例 / LOD | scale调用 ms 前→后 | 事件刷新 ms 前→后（变化） | 显式绘制 ms 前→后（变化） |
| --- | --- | --- | --- | --- |
| world / administrative | 2.489 / 0 | 0.149→0.138 | 126.048→7.155（-94.3%） | 175.163→6.729（-96.2%） |
| world / political | 2.489 / 0 | 0.153→0.140 | 126.167→6.856（-94.6%） | 175.050→6.471（-96.3%） |
| europe / administrative | 13.785 / 2 | 0.138→0.143 | 49.835→50.071（+0.5%） | 70.253→70.400（+0.2%） |
| europe / political | 13.785 / 2 | 0.143→0.139 | 49.375→50.553（+2.4%） | 69.861→72.162（+3.3%） |
| close / administrative | 89.600 / 2 | 0.078→0.092 | 11.142→11.033（-1.0%） | 15.258→15.914（+4.3%） |
| close / political | 89.600 / 2 | 0.086→0.087 | 10.724→10.705（-0.2%） | 14.980→14.908（-0.5%） |

| 场景 | 绘制3轮范围 ms（前） | 绘制3轮范围 ms（后） |
| --- | --- | --- |
| world / administrative | 174.914～175.736 | 6.355～6.897 |
| world / political | 172.586～179.201 | 6.320～6.513 |
| europe / administrative | 69.507～70.655 | 70.107～70.863 |
| europe / political | 69.617～69.913 | 70.052～76.327 |
| close / administrative | 14.463～16.541 | 15.569～16.088 |
| close / political | 14.790～15.139 | 14.812～15.335 |

初次打开演示项目：2288.64→2155.55 ms（-5.8%），仅单次记录。世界视角绘制明显减少；欧洲LOD2及近景没有显著普遍收益，也出现约+0.2%～+4.3%的绘制回退。scale调用是亚毫秒量，变化比例易受计时噪声影响，原始3轮值已保留。未宣称真实屏幕帧率、内存改善或所有存档都获得同样增益。

复现命令（输出文件必须尚不存在）：

```powershell
.\.venv\Scripts\python.exe scripts/benchmark_historical_lod.py --project outputs/v090-selection-real-gui/extracted-demo-project.json --output outputs/新的LOD基准.json
.\.venv\Scripts\python.exe scripts/qa_historical_lod.py --output-dir outputs/新的原生LOD验收目录
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py --smoke-test
```

## 原生GUI验收

outputs/v090-unified-lod-gui-final/ 使用真实现代ADM1和4个明确标注为合成验证的历史多边形、合成参考图片及国家/Region。它们不是正式历史数据，不进入数据注册目录；所有保存发生在新输出目录。参考图片来自临时QA目录，QA结束后不保留该临时图片，因此该合成演示JSON主要用于几何/归属测试，不是可分发的完整参考图工程。

实测世界比例2.747进入LOD0，现代基础描边为0；欧洲—非洲全景7.8进入LOD1，现代基础描边为0；较近欧洲13.292及近景36进入LOD2，恢复8,535个现代源多边形描边。菜单手动LOD0/1/2、国家标签、多选、批量划归、撤销重做及项目重开均验证。截图同名-map.png为不含界面的PNG导出，另有原生场景/导出像素抽样一致性测试。

现有真实普鲁士参考图片的验收在outputs/v090-unified-lod-real/，验证各LOD切换、原始配准微调、现代200地块归属未改变、独立历史地块编辑、保存重开和PNG导出。图片印刷线条仍然可见，不作为矢量LOD失败；该图片本身的历史准确性仍未认证。

## 修改范围

worldforge/context_layers.py、lod.py、extraction_ui.py、map_export.py、region_ui.py；更新已有只读显示测试和QA工具；新增tests/test_historical_lod.py、scripts/benchmark_historical_lod.py、scripts/qa_historical_lod.py；更新README和历史提取文档。无新依赖，无版本号变更。

## 最终验证结果

完整自动化回归232项通过（91.337秒），日志outputs/v090-unified-lod-regression-final.txt；新增13项历史LOD专项在Windows原生Qt下全部通过。启动检查正常加载4,596个ADM1，耗时4.33秒，退出码0。覆盖真实滚轮/Home、阈值迟滞、Region混合归属、同色不同国家、候选预览、多选批量事务、独立命中、参考图变换、当前及全新窗口存档重开、国名显示和原生场景/PNG像素抽样一致性。

152项受保护文件SHA256与既有基线一致；v0.6.2调查stash仍为4c8161314f207c3134f3e3f61fc0b33ca16cdef7。当前feature/historical-boundary-extraction；main仍为5a1cf00f6e93135949cbcee6abc984cd0a8bb822。没有暂存、提交、合并或创建标签。

以上Git状态为LOD修复阶段的记录；正式归档验收见 [v0.9.0最终验收](ACCEPTANCE_v0.9.0.md)。
