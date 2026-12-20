[CmdletBinding()]
param(
    [string]$Python,
    [string]$ResourcesFrom,
    [switch]$Offline,
    [switch]$TrialOnly,
    [switch]$PrepareOnly
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    function Assert-WorldForgeExit([string]$Operation) {
        if ($LASTEXITCODE -ne 0) { throw "$Operation 失败，退出码 $LASTEXITCODE" }
    }
    function Assert-WorldForgeHash([string]$File, [string]$Expected) {
        if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Expected) {
            throw "指纹不符，请核对版本和来源 $File"
        }
    }
    $tools = Join-Path $root 'work\tools'
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    if (!$Python) {
        if (Test-Path -LiteralPath '.venv\Scripts\python.exe') {
            $Python = & '.\.venv\Scripts\python.exe' -c 'import sys; print(sys._base_executable)'
        } else {
            $Python = & py -3.12 -c 'import sys; print(sys.executable)'
        }
    }
    & $Python -c 'import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize("P")==8'
    Assert-WorldForgeExit '检查 Python 3.12 x64'
    $env:PYTHONUTF8='1'
    $env:PYTHONDONTWRITEBYTECODE='1'
    $env:PYINSTALLER_CONFIG_DIR=Join-Path $root 'work\pybuild\config'
    $env:PIP_DISABLE_PIP_VERSION_CHECK='1'
    $id=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $temp=Join-Path $root "work\build-$id"
    $out=Join-Path $root "release\$id"
    New-Item -ItemType Directory -Path $temp | Out-Null
    & $Python -m venv "$temp\env"
    Assert-WorldForgeExit '创建独立构建环境'
    $py="$temp\env\Scripts\python.exe"
    if (!$Offline) {
        & $py -m pip download --only-binary=:all: --require-hashes -r packaging/build-lock.txt -d $tools
        Assert-WorldForgeExit '下载构建依赖'
    }
    & $py -m pip install --no-index --find-links $tools --only-binary=:all: --require-hashes -r packaging/build-lock.txt
    Assert-WorldForgeExit '安装锁定依赖'
    & $py -m pip check
    Assert-WorldForgeExit '核对依赖'
    $assets = Get-Content packaging/tools.json -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($item in $assets.PSObject.Properties) {
        $file = Join-Path $tools $item.Name
        if (!(Test-Path -LiteralPath $file) -and !$Offline) {
            Invoke-WebRequest -UseBasicParsing -Uri $item.Value.url -OutFile $file
        }
        Assert-WorldForgeHash $file $item.Value.sha256
    }
    $compiler = Join-Path $tools 'nsis'
    if (!(Test-Path -LiteralPath $compiler)) {
        New-Item -ItemType Directory -Path $compiler | Out-Null
        & tar.exe -xf "$tools\nsis.7z" -C $compiler
        Assert-WorldForgeExit '解压 NSIS'
    }
    $maps = Get-Content packaging/maps.json -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($item in $maps.PSObject.Properties) {
        $file = Join-Path $root $item.Name
        if (!(Test-Path -LiteralPath $file) -and $ResourcesFrom) {
            $source = Join-Path $ResourcesFrom ($item.Name -replace '^work/cache/','maps/')
            Assert-WorldForgeHash $source $item.Value
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $file) | Out-Null
            Copy-Item -LiteralPath $source -Destination $file
        }
        Assert-WorldForgeHash $file $item.Value
    }
    if ($PrepareOnly) { Write-Output "构建环境检查完成 $temp"; return }
    & $py -m PyInstaller --workpath "$temp\build" --distpath "$temp\dist" packaging/WorldForge.spec
    Assert-WorldForgeExit 'PyInstaller'
    & $py packaging/stage.py "$temp\dist\WorldForge" "$out\WorldForge"
    Assert-WorldForgeExit '组装离线资源'
    if ($TrialOnly) {
        Write-Output "试用程序构建完成 $out"
        return
    }
    & $py packaging/distribute.py $out
    Assert-WorldForgeExit '生成安装包与便携版'
    Write-Output "构建完成 $out"
} finally {
    Pop-Location
}
