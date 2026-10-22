# WorldForge 开发约定

- 目标是 Python 3.12+、PySide6、Windows 桌面原型。用项目 `.venv`，不要依赖系统默认 Python。
- `worldforge/models.py`、`loader.py`、`projection.py` 保持无 Qt 依赖；窗口、交互和绘制放入 UI 模块。
- 地图必须有真实来源、版本和许可记录。更新 `data/SOURCE.md` 与下载脚本 SHA256；不得以合成几何替代产品地图。
- Polygon 外环与内环、多岛 MultiPolygon 均需保留。输入坐标为 WGS84 经度、纬度；变更投影时更新测试及文档。
- 新的一级行政区、涂色和归属管理通过 FeatureSource / FeatureStyle 及稳定 feature ID 扩展，不要提前填入未实现的用户功能。
- 验证：`.\.venv\Scripts\python.exe -m unittest discover -s tests -v` 和 `.\.venv\Scripts\python.exe main.py --smoke-test`。
- 数据、环境或网络不可用时明确报告；不将未执行的测试写成通过。

## Git 开发规范

- `main` 保存经过测试和验收的稳定版本；新功能和工程维护使用独立分支，不直接在 `main` 上开发。
- 修改前检查当前分支、Git 工作区状态和相关依赖。从 `main` 创建任务分支；已有同名分支先检查，不覆盖或强制重建。遵循用户指定的分支名称。
- 保留用户已有未提交修改，不擅自覆盖、丢弃、暂存或提交；工作区有修改时先确认其范围，避免混入本次任务。
- 运行与变更范围相应的检查和测试，检查 Git diff 并汇报结果；文档及忽略规则维护检查差异、规则匹配和文件保留情况即可。测试或检查通过并经用户明确确认后，才可提交或合并；不自动上传远程仓库。
- 禁止未经明确授权执行可能丢失数据的 Git 操作，包括 `git reset --hard`、`git clean`、强制检出、强制覆盖分支或重写历史。
- 被忽略的地图数据、导入文件、用户项目存档及备份仍是需要保护的数据。不得因其未被 Git 跟踪而删除、移动或覆盖；运行时地理数据必须另行备份。
- 提交信息说明实际变更，可使用 `feat:`、`fix:`、`perf:`、`docs:`、`chore:` 前缀。正式版本经授权用标签标记，不因每个小改动提高软件版本号。
