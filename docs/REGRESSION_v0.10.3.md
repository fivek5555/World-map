# Windows 原生回归与数据安全

## 运行步骤

在性能工程根目录打开 PowerShell。测试脚本要求输出目录尚不存在，所有另存、导出和复制均写入新目录。启动前确认个人工程已保存，基准过程中不要移动测试窗口或操作测试鼠标。数据路径只通过参数传入。

```powershell
$python = ".\.venv\Scripts\python.exe"
$kr = Read-Host 'KR 测试存档副本的路径'
$ger2 = Read-Host 'ger2 测试存档副本的路径'
$revised = Read-Host '修订版测试存档副本的路径'
$run = "outputs/v0103/run-" + (Get-Date -Format yyyyMMdd-HHmmss)
& $python -B scripts/tile_regression.py $run $kr $ger2 $revised --warm
& $python -B scripts/tile_regression.py "$run-fresh" "$run/edited0.json" "$run/edited1.json" "$run/edited2.json" --reopen-only --warm
& $python -B scripts/tile_regression.py "$run-prepare" $kr --prepare-only
```

去掉 --warm 会使用空陆地缓存。每次都启动新进程，操作系统磁盘缓存没有清空。--only-workflow 单独跑 KR 创作流程。--prepare-only 单独测空白地图首次聚合及 10 ms 事件循环探针。首次运行需等待后台准备。工程入口保持 start_worldforge.cmd。

## 自动化与完整性

在含 .cmd、main.py、worldforge、scripts、tests、data 的独立副本执行，解释器使用开发工程已有虚拟环境。git diff --check 在原工作树执行，另检查未跟踪代码。不要把个人档、.bak、输出目录、.venv 或原始地图加入源码包。

```powershell
& $python -B -m unittest discover -s tests -v
& $python -B main.py --smoke-test
git diff --check
```

新增测试不降低 200 个 ADM1 的正式阈值。216 地块覆盖实际启用、色彩、删除、撤销重做、缩放命中、模式变更、地区成员、项目隔离、LRU、回退和参考图。真实地图以原生窗口单独验收。原 KR 没有参考图片，参考图层顺序、配准和缩放使用独立校准图测试。

## 记录方式

report.json 的 samples 是毫秒原始样本，stats 给出数量、均值、中位数、最近秩 P95 和最大值。每档每视角三轮，每轮 5 次温态刷新、10 次中键移动、6 次正反滚轮。首次移动单列，累计移动 27 个后续样本，滚轮共 18 个样本。每档每轮另做 19 步连续放大并检查通过 0、1、2 级。视口、DPR、变换、LOD、工作集、瓦片大小、计数器差值、定时器最大间隔在 rows。计时包含 Qt 事件处理，绘制时间从 paintEvent 单独测量。未测量显示器实际呈现帧率。

画笔直接驱动实际窗口的笔划回调，手绘调用实际预览和确认控件，平移使用 QTest，滚轮派发 QWheelEvent。计时包含部分不可见地块，不能代表每一步均在视野内的徒手操作。脚本核对归属、国家、Region、完整多边形、参考图列表和导出尺寸，脚本只适用于给定 KR 结构和数据版本。三次另存留在本地，禁止发布。

## 本轮验收记录

- 隔离副本 release-check 共 342 项通过，用时 74.721 秒。烟测 ADM1 4596，现代工作区，4.51 秒，退出码 0。日志为 outputs/v0103/release-check.log 和 release-smoke.log。单测和烟测使用 offscreen，交互测试使用 Windows 原生窗口。
- 真实底图逐一比对 4596 个候选包围盒，切割候选集合、父面 WKB 和子面合并覆盖检查通过。另做 512 次缓存写入、版本切换和局部失效，验证回退位图均计入 LRU。
- 项目虚拟环境的 pip check 通过。直接依赖满足 requirements.txt，certifi 安装版本为 2026.10.23，锁文件为 2026.10.19。未修改依赖或环境。
- 既有三份 ZIP 校验通过，前两份各 89 项，瓦片基线 119 项与修改前源码一致。新增备份包含未跟踪开发文件。私人数据、未跟踪地图和环境不进入源码包。Git 状态和清单见本地 git-final.txt、candidate-source.sha256，受保护文件 SHA256 见 protected-after.json。
- 环境中断前的 candidate 目录仅为未完成尝试。重新运行的 complete 和 recheck 使用全新目录。原生测试截图在 complete/window.png，完整世界图在 complete/world0.png。全部输出均留在本地。
