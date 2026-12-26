# MineBBS 金粒管家

[![Release](https://img.shields.io/github/v/release/Caesar1486/minebbs-auto?style=flat-square)](https://github.com/Caesar1486/minebbs-auto/releases)
[![tests](https://img.shields.io/github/actions/workflow/status/Caesar1486/minebbs-auto/tests.yml?style=flat-square&label=tests)](https://github.com/Caesar1486/minebbs-auto/actions/workflows/tests.yml)
[![License](https://img.shields.io/github/license/Caesar1486/minebbs-auto?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.6%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org)
[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows%20%7C%20Termux%20%7C%20BSD-4CAF50?style=flat-square)](#环境要求)

跑在终端里的 MineBBS 金粒管家：每日签到、自动存银行、全站巡检领红包、在官方水楼回帖、维持在线时长、盯 VIP 到期续费、看积分账本与资源销售、查社区提醒和排行榜，以及一个按随机时段调度这些任务的常驻守护进程。

整个程序就是 `minebbs_auto.py` 一个文件，Python 3.6 及以上可跑，装了 `requests` 会自动用它，没装走标准库 `urllib`。启动后是适配 40 列窄终端的交互面板：主菜单状态卡之外，还有一个 6 分页的账户中心（总览 / 账本 / VIP / 社区 / 排行 / 商店），带 24 位色卡片、渐变标题和逐步骤动画。第一次运行进入向导：说明 Cookie 怎么获取、当场验证，再询问常用开关；配置写入本地 `config.json`，权限 600。

行为参数集中在 `config.json`（附 JSON Schema 和逐项说明），保存即生效。守护进程用正态分布把每日任务落在设定时段里，白天每隔 45–110 分钟随机巡检一轮红包，每隔 3–6 分钟发一次在线心跳，静默时段同样保持在线。遇到雷池 WAF 挑战或登录失效时暂停，等下一个周期重试，并在日志里记录原因。

## English

**A terminal dashboard and resident daemon for MineBBS credits: sign-in, bank deposit, red-packet hunting, the official water-thread reply, online-time heartbeat, VIP renewal tracking, a credit ledger, community alerts, rankings, tool-shop automation and weekly reports.**

The tool is a single Python file that runs on Python 3.6+ with no required third-party packages: it uses `requests` when installed and falls back to the standard library otherwise. Start it for an interactive panel with a six-page account center and a first-run wizard, or run `daemon start` to let it handle everything on a randomized schedule. Paid actions (auto VIP renewal, auto bump/highlight, auto transfer) are off by default, ask for confirmation, and respect daily budgets and balance reserves. Cookies are stored only in the local `config.json` (mode 600) and sent only to minebbs.com.

One command installs everything: `curl -fsSL https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh` (Windows PowerShell: `irm https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.ps1 | iex`). It checks Python, downloads the latest release to `~/minebbs-auto`, walks you through the Cookie wizard, and starts the daemon.

It also keeps your account online: the forum counts online time from the gap between two visits, so a heartbeat page view every 3–6 minutes keeps the clock running. For a schedule instead, set `online.mode` to `schedule` and choose when to go online, how long to stay, and how long to rest before the next round.

New to Cookies? A Cookie is the login pass your browser keeps after you sign in to minebbs.com, and the tool needs a copy of it to act as you. [docs/使用说明.md](docs/使用说明.md) §4 explains it in plain Chinese, with steps for desktop and phone.

## 功能

- **每日签到**：读取首页签到卡片状态，未签到则提交 `mjc-signin-form`，一次 +50 金粒。
- **自动存银行**：签到后读取银行余额与钱包，按整数把零钱存进银行（可设置保留零钱），享 0.05% 日息复利。
- **红包巡检**：站内多关键词轮换搜索 + 水区版块页轮转（40 页范围每轮翻 3 页）+ 最新回复列表，新旧红包帖都能翻到；发现 `openBonus` 表单就提交领取，用钱包前后差额判断是否真的领到，领过或领完的记下不再反复点。单轮默认 60 秒上限（`red_packet.scan_timeout_seconds`，0 = 不限），到点自动收工并提示本轮没有新红包，不会无限翻帖。
- **官方水楼回帖**：只去版规指定的水楼帖，默认每天 1 帖、两次间隔至少 4 小时，文案从本地语料池随机挑，不重复。
- **在线时长挂机**：每隔 3–6 分钟带 Cookie 轮流访问 `/`、`/whats-new/`、`/forums/water/`，论坛按相邻两次访问的间隔累计在线时长，默认 24 小时不断；也可以切换成按计划上下线（几点上线、挂多久、休息多久后再上）。
- **守护进程**：每日任务在 `07:30–11:30` 窗口内按正态分布取时刻，红包巡检 45–110 分钟随机一次并避开 `00:30–07:00`，在线心跳全天照跑，日志超过 2MB 自动轮转。
- **首次启动向导**：没有 Cookie 时自动进入，说明怎么拿、贴进去后立刻验证，再逐项问偏好并落盘。
- **环境自检**：`doctor` 检查 Python 版本、终端、平台、HTTP 后端、目录和 Cookie 状态。
- **交互面板**：主菜单状态卡显示钱包、银行、总资产、日息、签到、在线时长、VIP、社区未读与守护状态，空闲每 `ui.live_refresh_seconds` 秒静默拉一次最新数据后整帧重画，平时不按固定间隔刷屏；终端行数不够（< 38 行）或完整帧装不下的自动切换成单张「今日状态」紧凑卡，20 行左右也能完整显示菜单，整帧一次写出并清掉回滚缓冲，不会留下半帧残影。主菜单支持 `1-9` 数字键直达，`↑` `↓` 或 `j` `k` 移动。
- **账户中心（6 分页看板）**：`[04]` 进入后按 `←` `→` / `h` `l` / `Tab` 切页，`r` 刷新、`q` 返回。
  - **总览**：钱包、银行、日息、签到、在线、社区与守护状态一屏看全；
  - **账本**：按事件汇总金粒流水与资源销售收入，`c` 导出 CSV 到 `exports/`；
  - **VIP**：显示 VIP 状态、到期倒计时与自动续费开关，`v` 可直接切换（需确认）；
  - **社区**：未读提醒、最近私信、我的资源概要，一眼看到有没有人回复或发来消息；
  - **排行**：按金粒、发帖、资源等维度看榜单，`↑` `↓` 换维度；
  - **商店**：工具商店商品与背包，`b` 可直接购买当前选中商品（需确认，扣费前检查余额保留线）；`d` 在任何页可快捷存银行。
- **VIP 与自动续费**：读取 `/account/upgrades` 的会员状态与到期时间；开启 `vip.auto_renew` 后，一轮任务开始时会先检查是否进入续费提醒窗口（默认到期前 2 天），余额够且不低于保留线就自动续费，续完重新拉取状态；同一天只自动续一次，遇到 WAF 或异常不占用当天重试机会。
- **积分账本与资源销售统计**：翻 `/credits/transactions/` 多页流水，按签到、红包、资源出售、银行存取、转账等事件汇总，统计资源销售收入与占比；支持 `ledger --csv` 导出。
- **社区互动与提醒**：抓取 `/account/alerts` 未读提醒、最近私信、我的资源列表；`rank` 支持按金粒、发帖、资源等维度看榜单；可生成最近 N 天周报（支持 `report --offline` 只用本地流水）。
- **工具商店与自动顶贴/高亮**：解析 `/tool-shop/` 商品列表、背包与购买表单；`shop buy <id>` 手动购买；开启 `shop.auto_bump` / `shop.auto_highlight` 后按各自预算每天给指定主题顶贴或高亮，预算分开记账，余额低于保留线自动跳过。
- **取款与自动转账**：`withdraw` 从银行取回指定金额（支持 `--all` 和 `--dry-run`）；`vip` 可管理续费；`transfer` 给指定用户转账（需确认）；开启 `transfer.auto_enabled` 后可按每天次数与限额自动转给收款人列表。
- **自动任务统一入口**：`run` / 守护进程 / 面板一键执行开始时，会按配置依次处理 VIP 自动续费、自动转账、自动顶贴与高亮；每步都有步骤回执，写操作默认关闭，开启时在设置页要二次确认并提示预算与收款人配置。
- **配置文件**：111 项行为参数集中在 `config.json`，`python3 minebbs_auto.py config` 打印带批注的当前配置，`config --set key=value` 可直接改单项并落盘，`config.schema.json` 给编辑器提供悬浮提示与校验。
- **维护命令**：`history` 看最近执行记录，`cookie --check` 检查 Cookie 是否有效，`autostart` 配置开机自启（Termux:Boot / systemd / launchd），`update` 从 GitHub 最新 Release 更新自身；GitHub 不通时依次取 4 个 jsDelivr 节点，比较版本后选最新的，某个节点缓存滞后不会误报或降级。

## 文档

- [使用说明](docs/使用说明.md)：一条命令安装、开机自启，Cookie 是什么、怎么拿、过期怎么换的完整步骤
- [配置说明](docs/配置说明.md)：`config.json` 逐项含义、默认值与常见改法
- [方案与规范](docs/方案与规范.md)：行为边界、节奏设计、接口与状态文件
- [测试报告](docs/测试报告.md)：单元测试、界面测试、真实动作与守护进程测试记录
- [更新记录](CHANGELOG.md)：各版本改动
- [参与开发](CONTRIBUTING.md)：本地运行、测试与提交约定

## 运行环境（放哪跑）

| 环境 | 能做什么 | 从哪获取 |
|---|---|---|
| **Android · Termux**（手机推荐） | 全部功能：交互面板、签到、红包、水楼、在线挂机、后台守护、Termux:Boot 开机自启 | F-Droid 装 [Termux](https://f-droid.org/packages/com.termux/)（应用商店版本太旧）；开机自启再装 [Termux:Boot](https://f-droid.org/packages/com.termux.boot/) |
| **Linux / macOS**（含 WSL） | 全部功能 | 系统自带终端；缺 Python 时安装脚本调包管理器装 |
| **Windows 10+** | 全部功能，守护用 `pythonw.exe` 脱离窗口 | 系统自带 PowerShell / CMD；缺 Python 时安装脚本用 winget 或 choco 装，或到 [python.org](https://www.python.org/downloads/windows/) 下载 |
| **FreeBSD / OpenBSD** | 全部功能（命令行与守护） | 系统自带 sh；安装脚本用 `pkg` / `pkg_add` 装 Python |
| **Android · Pydroid 3**（Python 编译器 App） | **只支持一次性命令**：`doctor`、`run`、`scan`、`water`、`online --beat`、`status`；**不能跑交互面板、后台守护、在线挂机** | 在 Google Play 搜 Pydroid 3；程序文件用下面「手动下载」里的直链 |

原因：交互面板要真正的终端（termios / msvcrt 读键和 ANSI 画面），Pydroid 3 的图形控制台不是 TTY，会提示「交互面板要在真正的终端里跑」；后台守护要脱离终端常驻，Pydroid 3 是普通 App，切后台会被系统冻结或杀掉。临时看账户、手动跑一轮用 Pydroid 3 可以；每天签到、24 小时在线请用 Termux。

## 安装

### 一条命令（推荐）

一条命令完成下载、环境自检、配置向导和启动守护进程。

**Linux / macOS / Android Termux / FreeBSD / OpenBSD**：

```bash
curl -fsSL https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh
```

如果 `raw.githubusercontent.com` 解析不了（部分移动网络会出现），把安装脚本地址换成 jsDelivr 镜像，脚本内部会自动依次尝试 gcore / cdn / fastly / testingcf 节点下载文件：

```bash
curl -fsSL https://cdn.jsdelivr.net/gh/Caesar1486/minebbs-auto@2/install.sh | sh
```

**Windows**（PowerShell）：

```powershell
irm https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.ps1 | iex
```

**Windows**（CMD）：

```bat
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.ps1 | iex"
```

脚本依次做这些事：

1. 检查系统里的 Python 3.6+，没有就通过系统包管理器（apt / dnf / yum / pacman / zypper / apk / xbps / `pkg` / `pkg_add` / `brew` / `winget` / `choco`）装上；
2. 把最新版的 `minebbs_auto.py`、`config.example.json`、`config.schema.json` 下载到 `~/minebbs-auto`（Windows 为 `%USERPROFILE%\minebbs-auto`），终端里只用一行原地刷新进度，形如 `.. / minebbs_auto.py (56% · 82/146K · 51K/s · 剩1s)`，完成后打印 `✓ 文件名（已下载完 · 大小）`；
3. 运行 `doctor` 做环境自检；
4. 没有 Cookie 时直接进入向导，已有 Cookie 则跳过；
5. 自动 `daemon start` 把后台守护进程跑起来，并打印面板和日志的打开命令。

要改安装目录：`curl -fsSL https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh -s -- --dir ~/apps/minebbs-auto`。`--no-run` 只安装不启动，`--no-daemon` 进向导但不自动开守护。Windows 上用环境变量 `MINEBBS_DIR`、`MINEBBS_NO_RUN=1`、`MINEBBS_NO_DAEMON=1`。升级时重跑同一条命令即可，`config.json`、`state.json` 和日志都会保留。

### 手动下载

| 内容 | 地址 |
|---|---|
| 主程序 `minebbs_auto.py`（单文件就能跑） | https://github.com/Caesar1486/minebbs-auto/releases/latest/download/minebbs_auto.py |
| 配置示例 `config.example.json` | https://github.com/Caesar1486/minebbs-auto/releases/latest/download/config.example.json |
| 编辑器校验 `config.schema.json` | https://github.com/Caesar1486/minebbs-auto/releases/latest/download/config.schema.json |
| 安装脚本 `install.sh` / `install.ps1` | 同一路径，把文件名换掉即可 |
| 源码包（zip / tar.gz） | [Releases](https://github.com/Caesar1486/minebbs-auto/releases) 页底部 |
| git 克隆 | `git clone https://github.com/Caesar1486/minebbs-auto.git` |

下载后放到同一个目录，确认 Python 3.6+ 后运行：

```bash
python3 minebbs_auto.py
```

第一次启动进入向导，按提示贴上 Cookie（是什么、怎么拿见下一节），回答几个开关问题即可。也可以先手动复制一份示例配置再按向导修改：

```bash
cp config.example.json config.json
```

**Pydroid 3（Android 的 Python 编译器）**：在手机浏览器打开上面 `minebbs_auto.py` 的直链下载，用 Pydroid 3 打开运行。它只能跑一次性命令（`doctor`、`run`、`status` 等，在它的终端里带参数运行；直接点 Run 会走不带参数的默认入口并提示改用一次性命令），**交互面板、后台守护、在线挂机在 Pydroid 3 里用不了**。Cookie 可以把别处配好的 `config.json` 放到同目录，或在它的终端里跑 `python minebbs_auto.py cookie "整串 Cookie"`。

## Cookie 是什么，从哪来

Cookie 是浏览器帮你存的一小段文字。在 minebbs.com 输入账号密码登录后，论坛会给浏览器发一张「临时会员卡」；以后每次再打开论坛，浏览器都自动把它带给论坛，论坛凭它认出你是谁，不用每页都重新登录。

脚本自己不登录，需要你把这张卡复制给它：在浏览器登录 minebbs.com 后，按 `F12` → **Network** → 刷新 → 点第一个 `minebbs.com` 请求 → 复制 **Request Headers** 里的 `Cookie` 整串（形如 `xf_user=...; xf_session=...; sl-session=...`），贴进第一次启动的向导，或者面板 `[07] 更新 Cookie`。

它等同于你的登录状态，保存在本机 `config.json`（权限 600），随请求发往 minebbs.com。别发给别人，也别贴进公开截图。手机怎么拿、每一步怎么做、过期怎么换，见[使用说明](docs/使用说明.md)第 4 节。

## 环境要求

| 项目 | 要求 |
|---|---|
| Python | 3.6 及以上 |
| 依赖 | 无（装了 `requests` 会自动使用，没装走标准库 `urllib`） |
| 终端 | 建议宽 40 列以上；支持 24 位色的终端显示效果最好 |
| 账号 | 已绑定手机号并完成论坛登录的 MineBBS 账号 |

## 使用

### 交互面板

```bash
python3 minebbs_auto.py
```

| 按键 | 作用 |
|---|---|
| `↑` `↓` / `j` `k` | 移动选项 |
| `Enter` | 确认 |
| `r` | 刷新账户状态 |
| `←` `→` / `h` `l` / `Tab` | 在账户中心切换分页 |
| `q` | 返回上一层 / 退出 |

| 菜单 | 功能 |
|---|---|
| 01 一键执行 | 签到 → 存银行 → 红包巡检 → 水楼回帖；开始前按配置执行 VIP 自动续费、自动转账、自动顶贴 / 高亮 |
| 02 红包巡检 | 只跑一轮全站红包搜索与领取 |
| 03 水楼回帖 | 只去官方水楼回一帖（受每日上限约束） |
| 04 账户中心 | 6 分页看板：总览 / 账本 / VIP / 社区 / 排行 / 商店；支持导出 CSV、切换自动续费、购买商品、存银行等动作键 |
| 05 全自动守护 | 启动 / 停止守护进程，查看运行日志 |
| 06 在线挂机 | 看挂机状态、立刻发一次心跳、开关挂机、设置上下线计划 |
| 07 更新 Cookie | 粘贴新的整串 Cookie 并验证保存 |
| 08 偏好设置 | 三组 18 项：日常（存银行、留零钱、水楼、红包、巡检间隔与上限）、自动任务（VIP 续费、自动转账、自动顶贴、自动高亮，开启需确认）、账本 / 排行；时间字段严格按 `HH:MM` 校验 |
| 09 退出 | 退出面板 |

### 命令行

| 命令 | 说明 |
|---|---|
| `python3 minebbs_auto.py run [--jitter] [--no-scan] [--no-water]` | 无人值守跑一轮每日流程；`--jitter` 先随机等 0–`random_delay_max` 秒 |
| `python3 minebbs_auto.py scan` | 只巡检红包（巡检完按 `bank.auto_deposit` 顺手存银行） |
| `python3 minebbs_auto.py deposit` | 立刻按保留零钱设置把钱包闲钱存进银行 |
| `python3 minebbs_auto.py withdraw <金额> [--all] [--dry-run] [--yes]` | 从银行取回指定金额；`--dry-run` 只检查不提交 |
| `python3 minebbs_auto.py ledger [--pages N] [--csv] [--out 文件]` | 翻积分流水并按事件汇总；`--csv` 导出到 `exports/` |
| `python3 minebbs_auto.py rank [--key 榜名] [--me]` | 查看社区排行榜；`--me` 只显示自己的名次 |
| `python3 minebbs_auto.py vip [--auto on\|off] [--renew] [--force] [--dry-run] [--yes]` | 查看 VIP 状态、开关自动续费或手动续费 |
| `python3 minebbs_auto.py shop list\|inventory\|buy <id> [--yes]` | 查看工具商店商品 / 背包，或购买指定商品 |
| `python3 minebbs_auto.py transfer <用户> <金额> [--message 留言] [--yes]` | 给指定用户转账（默认先确认） |
| `python3 minebbs_auto.py community` | 拉取未读提醒、最近私信、我的资源与排行榜概要 |
| `python3 minebbs_auto.py report [--days N] [--offline] [--save]` | 生成最近 N 天周报；`--offline` 只用本地流水 |
| `python3 minebbs_auto.py water [--force]` | 只去水楼回帖；`--force` 忽略每日上限和间隔 |
| `python3 minebbs_auto.py online [--beat]` | 看在线挂机状态；`--beat` 立刻发一次在线心跳 |
| `python3 minebbs_auto.py status` | 打印账户概览（含在线挂机状态） |
| `python3 minebbs_auto.py cookie "xf_user=...; xf_session=..."` | 更新 Cookie 并验证 |
| `python3 minebbs_auto.py cookie --check` | 检查当前保存的 Cookie 是否还有效 |
| `python3 minebbs_auto.py history [N] [--json]` | 查看最近 N 条执行记录（默认 15，最多 200） |
| `python3 minebbs_auto.py daemon start\|stop\|status\|run\|log` | 管理后台守护进程 |
| `python3 minebbs_auto.py config [--json] [--set key=value ...]` | 打印当前生效配置和每项说明（`--json` 输出脱敏 JSON）；`--set` 直接改单项并保存，拒绝 `cookies*` 与未知键 |
| `python3 minebbs_auto.py doctor [--no-install]` | 环境自检，默认缺依赖时自动安装 |
| `python3 minebbs_auto.py autostart enable\|disable\|status` | 配置开机自启（Termux:Boot / systemd 用户服务 / launchd） |
| `python3 minebbs_auto.py update [--check] [--force]` | 检查并更新 `minebbs_auto.py`：GitHub Release 优先，不通时试 4 个 jsDelivr 节点并取最高版本；任何来源版本低于当前都拒绝，`--force` 也不会降级 |

### 守护进程与开机自启

```bash
python3 minebbs_auto.py daemon start    # 后台启动，脱离终端
python3 minebbs_auto.py daemon status   # 查看 PID、下次每日 / 巡检时间
python3 minebbs_auto.py daemon log      # 看最近日志
python3 minebbs_auto.py daemon stop     # 停止
```

守护进程自己管时间，不需要 crontab。希望重启后自动拉起，运行一条命令即可：

```bash
python3 minebbs_auto.py autostart enable    # 写入并启用开机自启
python3 minebbs_auto.py autostart status    # 看当前是否已配置
python3 minebbs_auto.py autostart disable   # 关闭并删除配置
```

- **Termux（手机）**：写 `~/.termux/boot/minebbs-auto.sh`（带 `termux-wake-lock` + `daemon start`）。需要先从 F-Droid 装好 Termux:Boot 并打开过一次；荣耀 / 华为等系统再给 Termux 开「允许自启动」「后台活动」，电池优化改成「不允许优化」。
- **Linux**：写 `~/.config/systemd/user/minebbs-auto.service`，并尝试 `systemctl --user enable --now minebbs-auto`；失败时会打印手动启用命令。
- **macOS**：写 `~/Library/LaunchAgents/com.minebbs-auto.plist` 并用 `launchctl load -w` 加载。
- **Windows**：按命令提示在任务计划程序里新建任务：程序填 `pythonw.exe`，参数填 `minebbs_auto.py daemon run`，起始位置填项目目录。

## 配置

配置保存在项目目录的 `config.json`，首次保存时会 `chmod 600`。行为参数都在这里，逐项含义、默认值和常见改法见 [配置说明](docs/配置说明.md)，字段与默认值同时写在 `config.example.json` 和 `config.schema.json` 里（编辑器打开 `config.json` 会有悬浮提示）。

| 分组 | 字段 | 说明 |
|---|---|---|
| 账号 | `cookies` `user_agent` `random_delay_max` | 登录 Cookie 字典、请求 UA、`--jitter` 随机等待上限（秒） |
| `signin` | `reward` | 签到一次奖励的金粒数（界面回执显示用） |
| `bank` | `auto_deposit` `deposit_reserve` `page_path` `deposit_path` `withdraw_path` `tx_path` `tx_limit` | 自动存银行、钱包保留零钱、银行存取与流水路径、概览显示流水条数 |
| `red_packet` | `enabled` `keywords` `title_keywords` `forum` `sources` `whats_new_pages` `forum_pages_per_scan` `forum_total_pages` `max_threads_per_scan` `recheck_hours` `claim_message` `claimed_keep` `checked_keep_days` | 红包巡检开关、搜索词、版块、三路发现、翻页量、留言语料、记录保留 |
| `water_reply` | `enabled` `thread` `daily_max` `min_gap_hours` `used_keep` `messages` | 水楼回帖开关、帖子 slug、每日上限、最小间隔、语料池与去重记忆 |
| `online` | `enabled` `mode` `start_time` `online_minutes` `offline_minutes` `repeat` `heartbeat_min` `heartbeat_max` `jitter_seconds` `paths` `retry_minutes` | 在线挂机：一直在线或按计划上下线、心跳间隔与抖动、轮流访问的页面 |
| `daemon` | `window_start` `window_end` `daily_center` `daily_sigma_ratio` `scan_min_minutes` `scan_max_minutes` `first_scan_min_sec` `first_scan_max_sec` `quiet_start` `quiet_end` `quiet_jitter_min` `quiet_jitter_max` `tick_seconds` `auth_retry_minutes` `retry_daily_minutes` `retry_scan_minutes` `start_timeout_seconds` `stop_timeout_seconds` | 每日时间窗与分布、巡检节奏、静默时段、循环与各类退避时间 |
| `http` | `timeout` `pace_min` `pace_max` | 单次请求超时与请求后停顿范围 |
| `human` | `pause_scale` `typing_min` `typing_max` `typing_cap` | 操作停顿倍率与打字节奏 |
| `vip` | `auto_renew` `renew_days_before` `upgrade_id` `cost_gold` `min_gold_reserve` `upgrades_path` `remind_days` | VIP 状态页路径、自动续费开关、提前提醒天数、目标升级 ID、费用与余额保留线 |
| `ledger` | `max_pages` `export_dir` `resource_event` | 流水翻页上限、CSV 导出目录、识别资源出售的事件名 |
| `community` | `alerts_limit` `dm_limit` `rank_keys` `rank_max_pages` `alerts_path` `dm_path` `members_path` `resources_path` | 提醒 / 私信 / 排行榜 / 我的资源抓取条数、榜单维度与页面路径 |
| `shop` | `enabled` `auto_bump` `bump_item_id` `bump_item_cost` `bump_threads` `bump_budget_per_day` `auto_highlight` `highlight_item_id` `highlight_item_cost` `highlight_threads` `highlight_budget_per_day` `min_gold_reserve` | 工具商店解析、自动顶贴 / 高亮商品 ID 与单价、目标主题列表、分开的每日预算、余额保留线（自动写操作默认关） |
| `transfer` | `auto_enabled` `recipients` `amount` `min_gold_reserve` `max_per_day` `message` `send_path` | 自动转账开关、收款人列表、单次金额、每日次数上限、余额保留线、附言与提交路径（默认关） |
| `ui` | `refresh_seconds` `live_refresh_seconds` `log_tail` `log_lines` | 按键轮询间隔、自动刷新间隔、守护页与完整日志显示行数 |
| `logging` | `max_bytes` `history_max_lines` | `daemon.log` 轮转阈值、`history.jsonl` 最多保留行数 |

改完存盘即生效。终端里跑 `python3 minebbs_auto.py config` 可以看合并后的当前配置和每项批注；`config --json` 输出脱敏 JSON；`config --set shop.auto_bump=true` 可直接改单项并保存。旧版（v2.0.0 及以前）写在顶层的 `auto_deposit` / `deposit_reserve` 读取时会自动迁移进 `bank` 分组。

运行状态保存在 `state.json`（下次执行时间、检查过的帖子、已领红包、水楼记录、在线心跳记录、自动任务回执），每次运行追加一行到 `history.jsonl`，守护日志在 `daemon.log`，导出的流水 CSV 在 `exports/`。这些文件和 `config.json`、`exports/` 都在 `.gitignore` 里。

## 隐私

- Cookie 只保存在本机 `config.json`，只随请求发往 `www.minebbs.com`。
- 无遥测、统计或远程配置请求。
- 日志只记事件与时间（签到、存钱、领到多少、翻了多少帖），不记 Cookie 内容。
- `config.json`、`state.json` 写入时权限为 600。

## 已知限制

- 雷池 WAF 的 `sl_jwt_session` 大约 1 小时过期；论坛登录态也可能因改密码、在别处退出或被要求邮箱两步验证而失效。遇到时在浏览器重新登录或过验证，再按「Cookie 是什么」一节把新的 Cookie 贴进面板 `[07]` 或 `cookie` 子命令。在线心跳同样会被拦下：守护进程记一行日志，按 `daemon.auth_retry_minutes`（默认 30 分钟）退避重试，更新 Cookie 后自动接着挂。
- 在线时长按「相邻两次访问的间隔」累计，心跳间隔必须明显小于论坛的判定阈值；默认 3–6 分钟一次，不要将 `online.heartbeat_max` 调到 15 分钟以上。
- 红包巡检跳过有口令或条件的帖子；已领过或已领完的帖子页面仍可能显示表单，程序以钱包差额判断，将其记入已检查、隔 `recheck_hours` 再看。
- 取款、购买、续费、转账、提醒 / 私信 / 我的资源等新页面解析按现有页面结构做了容错（找不到表单或入口时跳过并说明原因，不盲提交）；站点改版后可能需要更新对应路径或选择器。
- 自动续费、自动转账、自动顶贴 / 高亮属于会花金粒的写操作，默认全部关闭；开启前请先确认余额保留线、预算、收款人和主题配置，所有手动写命令也都要 `--yes` 或交互确认。
- 水楼回帖不增加金粒（论坛流水里没有对应记录），该功能用于满足水区版规的活跃要求。
- Windows 下 `daemon start` 会用同目录的 `pythonw.exe` 拉起守护进程，关掉终端窗口不影响运行；如果异常退出，可能需要在任务管理器结束残留进程或手动删除 `daemon.pid`。

## 更新记录

各版本的改动见 [CHANGELOG.md](CHANGELOG.md)。

## 许可

[MIT](LICENSE)