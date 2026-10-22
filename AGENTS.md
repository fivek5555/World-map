# WorldForge 开发约定

- 目标是 Python 3.12+、PySide6、Windows 桌面原型。用项目 `.venv`，不要依赖系统默认 Python。
- `worldforge/models.py`、`loader.py`、`projection.py` 保持无 Qt 依赖；窗口、交互和绘制放入 UI 模块。
- 地图必须有真实来源、版本和许可记录。更新 `data/SOURCE.md` 与下载脚本 SHA256；不得以合成几何替代产品地图。
- Polygon 外环与内环、多岛 MultiPolygon 均需保留。输入坐标为 WGS84 经度、纬度；变更投影时更新测试及文档。
- 新的一级行政区、涂色和归属管理通过 FeatureSource / FeatureStyle 及稳定 feature ID 扩展，不要提前填入未实现的用户功能。
- 验证：`.\.venv\Scripts\python.exe -m unittest discover -s tests -v` 和 `.\.venv\Scripts\python.exe main.py --smoke-test`。
- 数据、环境或网络不可用时明确报告；不将未执行的测试写成通过。
