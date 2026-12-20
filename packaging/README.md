# Windows x64 复建指南

基线为 v0.14.2 的 `f322a164687c0bf20a1741e08a8fdfdfa8ce0938`，正式标签 `v1.0.0`，发行分支 `codex/worldforge-v100-release`。从包含本次发行改动的工程根目录启动 PowerShell。此处步骤仅供维护者使用。

## 本机离线构建

使用 64 位 CPython 3.12，本次为 3.12.16。优先从本工程 .venv 找基础解释器，也可传入 `-Python` 指定 python.exe 绝对路径。请预留数 GiB 磁盘空间，每次调用都创建独立构建环境。首次解压编译工具使用 Windows 的 tar.exe。

```powershell
.\packaging\build.ps1 -Offline -PrepareOnly
.\packaging\build.ps1 -Offline
```

第一条为可选预检。第二条独立执行完整构建，生成 `work\build-时间戳` 和 `release\时间戳`，不会覆盖已经验收的包。当前交付文件直接位于 release 根目录，首次组装时按相同的 spec、stage、distribute 阶段分别执行。已单独用 -Offline -PrepareOnly 复核新建环境。固定输入与流程，输出压缩时间戳等元数据可能不同，各次分别生成校验清单。

## 新目录准备

保留经过校验的便携包。解压后使用其中的 _internal 作为恢复来源，传入完整路径。示例中请改为实际路径。

```powershell
.\packaging\build.ps1 -Python 'D:\Python312\python.exe' -ResourcesFrom 'D:\WorldForge\_internal'
```

- 不带 -Offline 时使用 pip 下载锁定 wheel，并按 tools.json 获取缺少的工具、字体与许可。build-lock.txt 固定运行及打包依赖的版本和 SHA-256。离线复建需提前保存 work/tools 中的 wheel、nsis.7z、两套字体及声明、Qt 许可文本。使用可信的全新工具目录。若上游内容发生变化，恢复原文件并复核来源。
- maps.json 逐项固定底图、城市、历史清单、水系、地形与海洋索引。-ResourcesFrom 仅补充缺失项，已存在的文件也须匹配。直接从原始 Natural Earth 数据重建时请按 data/SOURCE.md 操作，SQLite 二进制文件可能受工具版本影响。优先恢复同版已验证文件，勿跳过核验。建议从正式标签直接检出，保留 .gitattributes 指定的示例 JSON 和历史清单换行格式。
- 开发启动使用独立的 .venv 和 start_worldforge.cmd。新目录可先执行 `py -3.12 -m venv .venv`，再用 `.\.venv\Scripts\python.exe -m pip install --no-index --find-links work/tools --require-hashes -r packaging/build-lock.txt`。
- icon.py 与 guide_images.py 是维护原创图标、示例项目和文档截图的工具。正常复建直接使用 assets 与 docs 中的成品。修改原创示例后人工复核内容和隐私，再更新 demo.sha256。不得替换为日常项目。

## 各阶段职责

1. WorldForge.spec 生成 PyInstaller onedir 无控制台应用，图标和版本来自 assets 与 version.txt。main.py 在编辑器初始化前识别 --export-worker，打包程序的进度通过任务目录传递。
2. stage.py 只从新建的 PyInstaller 目录和指定资源组装程序，校验地图、演示项目、字体和必要插件，生成 _internal/resources.json，附上手册、组件版本、许可文本。不得把整个 work 或私人存档目录拷入发行树。
3. distribute.py 编译 Unicode NSIS 安装程序，按发行文件生成卸载清单。setup.nsi 使用当前用户 HKCU，默认不勾选桌面快捷方式。卸载按清单逐文件处理，只尝试移除空目录。便携包来自同一棵目录，完成后执行 ZIP 校验及 SHA-256 计算。
4. 检查 release 下的 SHA256SUMS.txt、签名状态和实际安装结果。复建脚本没有提交、打标签、签名或上传操作。

## 定向核验

在本机使用项目副本，输出参数必须指向尚不存在的目录。从工程根目录运行，按实际构建位置替换 exe 路径。

```powershell
$exe = (Resolve-Path '.\release\WorldForge\WorldForge.exe').Path
$project = (Resolve-Path '.\assets\Westland.worldforge.json').Path
$out = Join-Path $PWD ('work\check-' + [guid]::NewGuid().ToString('N'))
$proc = Start-Process -FilePath $exe -WindowStyle Hidden -ArgumentList "--smoke-test --verify-project `"$project`" --verify-output `"$out`"" -Wait -PassThru
$proc.ExitCode
Get-Content -LiteralPath (Join-Path $out 'report.txt') -Encoding UTF8
```

该入口读取副本，另存并重读，核对内容，取消一次导出，再实际渲染所保存的每套作品。请勿将诊断输出放在发行目录。手工安装时使用空的隔离路径，验证卸载前先确认目标为测试实例。已安装日常版本的电脑不宜直接重复试装。
