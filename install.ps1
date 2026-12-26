# MineBBS 金粒管家 · Windows 一键安装脚本
#
# 用法（PowerShell，Win10/11 自带）：
#   irm https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.ps1 | iex
#
# 可在运行前用环境变量调整：
#   $env:MINEBBS_DIR = "D:\minebbs-auto"   # 安装目录（默认 $HOME\minebbs-auto）
#   $env:MINEBBS_NO_RUN = "1"              # 只下载程序、装好依赖，不进入向导、不启动守护
#   $env:MINEBBS_NO_DAEMON = "1"           # 不自动启动后台守护进程
#
# 流程：检查 Python 3.6+（缺了用 winget / choco 装）→ 下载最新版到安装目录 →
# 环境自检 → 没有 Cookie 时进入向导 → 已有 Cookie 或向导完成后自动启动守护进程。
# 程序本身不用装第三方包。

$ErrorActionPreference = "Stop"
$Repo = "Caesar1486/minebbs-auto"
$RawBase = "https://raw.githubusercontent.com/$Repo/main"
$RelBase = "https://github.com/$Repo/releases/latest/download"
# jsDelivr 多节点兜底。具体版本标签在检查完 Python 后解析：优先取 jsDelivr
# 元数据里的最新版本（精确标签 @vX.Y.Z），取不到才用兜底版本。
$MirrorTagFallback = "v2.6.2"
$MirrorHosts = @("cdn.jsdelivr.net", "gcore.jsdelivr.net", "fastly.jsdelivr.net", "testingcf.jsdelivr.net")
$MirrorBases = @()
$Files = @("minebbs_auto.py", "config.example.json", "config.schema.json")

if ($env:MINEBBS_DIR) { $Dir = $env:MINEBBS_DIR } else { $Dir = Join-Path $HOME "minebbs-auto" }
$NoRun = ($env:MINEBBS_NO_RUN -eq "1")
$NoDaemon = ($env:MINEBBS_NO_DAEMON -eq "1")

function Write-Step([string]$Msg) { Write-Host ""; Write-Host "▸ $Msg" -ForegroundColor Cyan }
function Write-Ok([string]$Msg) { Write-Host "  ✓ $Msg" -ForegroundColor Green }
function Write-Info([string]$Msg) { Write-Host "  $Msg" }
function Test-Fail([string]$Msg) { Write-Host ""; Write-Host "✗ $Msg" -ForegroundColor Red }

function Find-Python {
    param([string[]]$Exe, [string[]]$Pre = @())
    try {
        & $Exe @Pre -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 6) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) { return $true }
    } catch { }
    return $false
}

Write-Step "检查环境"
$PyExe = $null
$PyPre = @()
# 先看 py 启动器（python.org 安装包默认带，能避开微软商店的 python 占位程序）
if (Get-Command py -ErrorAction SilentlyContinue) {
    if (Find-Python @("py") @("-3")) { $PyExe = "py"; $PyPre = @("-3") }
}
if ((-not $PyExe) -and (Get-Command python -ErrorAction SilentlyContinue)) {
    if (Find-Python @("python")) { $PyExe = "python" }
}
if ((-not $PyExe) -and (Get-Command python3 -ErrorAction SilentlyContinue)) {
    if (Find-Python @("python3")) { $PyExe = "python3" }
}

if (-not $PyExe) {
    Write-Info "没找到 Python 3.6+，尝试自动安装 …"
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    } elseif (Get-Command choco -ErrorAction SilentlyContinue) {
        choco install -y python
    }
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    if (Get-Command py -ErrorAction SilentlyContinue) {
        if (Find-Python @("py") @("-3")) { $PyExe = "py"; $PyPre = @("-3") }
    }
    if ((-not $PyExe) -and (Get-Command python -ErrorAction SilentlyContinue)) {
        if (Find-Python @("python")) { $PyExe = "python" }
    }
}
if (-not $PyExe) {
    Test-Fail "缺少 Python 3.6+。请到 https://www.python.org/downloads/windows/ 安装（勾选 Add python.exe to PATH），然后重新运行本脚本。"
    return
}
$PyVer = & $PyExe @PyPre -c "import platform; print(platform.python_version())"
Write-Ok "Python $PyVer（$PyExe $($PyPre -join ' ')）"

$MirrorTag = $MirrorTagFallback
try {
    $meta = Invoke-RestMethod -Uri "https://data.jsdelivr.com/v1/packages/gh/$Repo" -TimeoutSec 8
    $vers = @($meta.versions | ForEach-Object { [string]$_.version })
    $vers += $MirrorTagFallback.TrimStart("v")
    $vers = @($vers | Where-Object { $_ -match '^\d+\.\d+\.\d+$' })
    if ($vers.Count -gt 0) {
        $latest = $vers | Sort-Object { [version]$_ } | Select-Object -Last 1
        $MirrorTag = "v$latest"
    }
} catch { }
foreach ($host in $MirrorHosts) {
    $MirrorBases += "https://$host/gh/$Repo@$MirrorTag"
}
Write-Info "镜像版本：$MirrorTag"

Write-Step "下载程序到 $Dir"
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }
$GithubBroken = $false
foreach ($f in $Files) {
    $dest = Join-Path $Dir $f
    $tmp = "$dest.download"
    $got = $false
    $bases = @()
    if (-not $GithubBroken) { $bases += @($RelBase, $RawBase) }
    $bases += $MirrorBases
    foreach ($base in $bases) {
        Write-Host "  正在下载 $f …"
        try {
            Invoke-WebRequest -Uri "$base/$f" -OutFile $tmp -UseBasicParsing -TimeoutSec 20
            if ((Test-Path $tmp) -and ((Get-Item $tmp).Length -gt 0)) {
                Move-Item -Force $tmp $dest
                $got = $true
                break
            }
        } catch {
            if (-not $GithubBroken -and (($base -eq $RelBase) -or ($base -eq $RawBase))) {
                if ($base -eq $RawBase) { $GithubBroken = $true }
            }
        }
    }
    if (-not $got) {
        Remove-Item -Force -ErrorAction SilentlyContinue $tmp
        Test-Fail "下载失败：$f（检查网络能否访问 github.com 或任一 jsDelivr 镜像）"
        return
    }
}
$mainText = Get-Content -Raw -Path (Join-Path $Dir "minebbs_auto.py")
if ($mainText -notmatch "MineBBS") {
    Test-Fail "下载到的 minebbs_auto.py 不完整，请重试。"
    return
}
Write-Ok "minebbs_auto.py / config.example.json / config.schema.json"

Set-Location $Dir

Write-Step "环境自检"
& $PyExe @PyPre "minebbs_auto.py" doctor
if ($LASTEXITCODE -ne 0) {
    Test-Fail "环境自检没通过，按上面的提示处理后再重跑。"
    return
}

function Test-Cookie {
    & $PyExe @PyPre -c "import sys; sys.path.insert(0, '.'); import minebbs_auto as m; raise SystemExit(0 if (m.load_config().get('cookies') or {}) else 1)" *> $null
    return ($LASTEXITCODE -eq 0)
}

if (-not $NoRun) {
    if (-not (Test-Cookie)) {
        Write-Step "首次运行：在向导里贴入 Cookie"
        & $PyExe @PyPre "minebbs_auto.py"
    }
    if ((-not $NoDaemon) -and (Test-Cookie)) {
        Write-Step "启动后台守护进程"
        & $PyExe @PyPre "minebbs_auto.py" daemon start
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  ! 守护进程没启动成功，运行 $PyExe $($PyPre -join ' ') minebbs_auto.py daemon log 查看原因" -ForegroundColor Yellow
        }
    }
}

Write-Host ""
Write-Host "安装完成。"
Write-Info "安装目录  $Dir"
Write-Info "打开面板  cd `"$Dir`"; $PyExe $($PyPre -join ' ') minebbs_auto.py"
Write-Info "守护状态  $PyExe $($PyPre -join ' ') minebbs_auto.py daemon status"
Write-Info "查看日志  $PyExe $($PyPre -join ' ') minebbs_auto.py daemon log"
Write-Info "以后更新  重新运行本安装脚本即可，config.json 和 state.json 会保留"