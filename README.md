# MineBBS 金粒管家

[![Release](https://img.shields.io/github/v/release/Caesar1486/minebbs-auto?style=flat-square)](https://github.com/Caesar1486/minebbs-auto/releases)
[![tests](https://img.shields.io/github/actions/workflow/status/Caesar1486/minebbs-auto/tests.yml?style=flat-square&label=tests)](https://github.com/Caesar1486/minebbs-auto/actions/workflows/tests.yml)
[![License](https://img.shields.io/github/license/Caesar1486/minebbs-auto?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.6%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org)
[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows%20%7C%20Termux%20%7C%20BSD-4CAF50?style=flat-square)](#环境要求)

单文件终端工具，用于管理 MineBBS 账号的日常金粒与社区事务。功能覆盖每日签到、自动存银行、红包巡检、官方水楼回帖、在线时长心跳、VIP 到期续费、积分账本、社区提醒与排行、工具商店自动化，并提供按随机时段调度任务的常驻守护进程。

程序只有 `minebbs_auto.py` 一个文件，支持 Python 3.6 及以上：检测到 `requests` 时使用它，否则走标准库 `urllib`。启动后进入适配 40 列窄终端的交互面板，包含主菜单状态卡与六分页账户中心（总览 / 账本 / VIP / 社区 / 排行 / 商店），使用 24 位色卡片、渐变标题和分步回执。首次运行进入向导，验证 Cookie 后写入本地 `config.json`（权限 600）。

行为参数集中在 `config.json`，附 JSON Schema 与逐项说明，保存后即生效。守护进程按正态分布安排每日任务，白天每隔 45–110 分钟巡检红包，在线心跳每 3–6 分钟一次，静默时段保持在线。遇到雷池 WAF 挑战或登录失效时暂停当前操作，按退避策略重试并记录原因。

## English

**A single-file terminal dashboard and resident daemon for MineBBS credits and community tasks: sign-in, bank deposit, red-packet hunting, official water-thread replies, online-time heartbeat, VIP renewal tracking, credit ledger, community alerts, rankings, tool-shop automation and weekly reports.**

`minebbs_auto.py` runs on Python 3.6+ without required dependencies: it uses `requests` when installed and falls back to the standard library otherwise. Launch it for an interactive panel with a six-page account center and first-run wizard, or run `daemon start` to schedule tasks in the background. Cookies are stored in local `config.json` (mode 600) and sent only to minebbs.com.

Paid actions — auto VIP renewal, auto bump/highlight and auto transfer — are disabled by default. Enabling them requires confirmation, and each action is bounded by daily budgets, daily counts and a wallet reserve.

One command installs everything: `curl -fsSL https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh` (Windows PowerShell: `irm https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.ps1 | iex`). The script checks Python 3.6+, downloads the latest release to `~/minebbs-auto`, runs an environment check, starts the Cookie wizard when needed, and launches the daemon.

The daemon also keeps your account online: XenForo counts online time from the gap between two visits, so a page view every 3–6 minutes keeps the clock running. To use scheduled online windows instead, set `online.mode` to `schedule`.

A Cookie is the login token your browser stores after signing in to minebbs.com. [docs/使用说明.md](docs/使用说明.md) §4 explains how to copy it on desktop and phone.

## 功能

- **每日签到**：读取首页签到卡片状态，未签到时提交 `mjc-signin-form`，单次 +50 金粒。守护进程带零点前兜底：启动时今天未签会立即补签，每天 `23:10` 再核对一次，避免错过当天签到；补签记录带 `catchup` 标记写入 `history.jsonl`。
- **自动存银行**：签到、红包巡检、面板启动与刷新后按 `bank.auto_deposit` 把整数余额转入银行；`bank.deposit_reserve` 控制钱包保留零钱，设为 0 时仅保留不足 1 金粒的零头。日息 0.05%，复利结算。
- **红包巡检**：候选来源包括最新回复列表、站内关键词搜索（默认 24 个词，覆盖红包、金粒、回帖奖励、白嫖、回馈、庆祝、送钱、送钻石等；仅标题搜索，每轮翻完当前关键词的全部结果页，最多 20 页）、水区历史页轮转（125 页范围，标题过滤词 21 个、每轮翻 3 页）和补充版块（`red_packet.extra_forums`，默认 `/forums/questions/`、`/employ/`、`/servers/`，不按标题过滤，标题里没写红包的求助帖也会进入候选；普通模式每轮翻 1 页并按版块轮转）。候选写入 `state.json` 的 `red_queue` 队列，本轮没检查到的留在队列里下轮继续；同一帖有多个 `openBonus` 表单时依次领取，全量巡检首页没有表单时会补查多页主题的末页；以钱包前后差额确认到账，已检查与已领记录写入状态文件。单轮默认 60 秒上限（`red_packet.scan_timeout_seconds`，0 = 不限），到点收工并输出本轮结果。`scan --all` 遍历全部关键词搜索页、水区历史页和补充版块历史页，跳过已检查过的帖子，不限帖数与时间，终端里实时显示当前关键词、水区页、补充版块和候选检查进度。`status` 汇总今日与近 7 天红包记录（兼容旧记录里的 `time` 字段）。
- **官方水楼回帖**：只回复版规指定的水楼帖，默认每天 1 帖、间隔至少 4 小时；回复内容从本地语料池随机抽取并做近期去重。
- **在线时长挂机**：每 3–6 分钟带 Cookie 轮流访问 `/`、`/whats-new/`、`/forums/water/`。论坛按相邻两次访问的间隔累计在线时长，默认 24 小时保持在线；也可切换为按计划上下线（上线时刻、在线时长、休息时长）。
- **守护进程**：每日任务在 `07:30–11:30` 窗口内按正态分布取时刻；零点前兜底签到由 `signin.before_midnight` / `signin.fallback_time` 控制；红包巡检每 45–110 分钟随机一次，避开 `00:30–07:00`；在线心跳全天运行；`daemon.log` 超过 2MB 自动轮转。
- **首次启动向导**：未配置 Cookie 时自动进入，说明获取方式并当场验证，再逐项询问常用偏好后保存。
- **环境自检**：`doctor` 检查 Python 版本、终端、平台、HTTP 后端、目录、Cookie、`config.json` / `state.json` 的 JSON 与 600 权限、残留 `daemon.pid`、上次错误和日志线索；`doctor --online` 额外发一次只读首页请求，区分 WAF 拦截与 Cookie 失效。
- **交互面板**：主菜单状态卡显示钱包、银行、总资产、日息、签到、在线时长、VIP、社区未读与守护状态。空闲时按 `ui.live_refresh_seconds` 拉取最新数据并整帧重绘，按键立即响应；终端低于 38 行或完整帧超高时自动切换为单张「今日状态」紧凑卡，20 行左右仍显示完整菜单。整帧一次写出并清空回滚缓冲。主菜单支持 `1-9` 数字键直达，`↑` `↓` 或 `j` `k` 移动。
- **账户中心（6 分页看板）**：`[04]` 进入，`←` `→` / `h` `l` / `Tab` / `PgUp` `PgDn` / `Home` `End` 切页，其他分页也可用 `1-6` 切页；`r` 刷新，`q` 返回。`↑` `↓` 在当前页逐行选择并自动滚动（排行页滑动查看当前榜完整排名、VIP 多套餐页换套餐）；整个交互期间保持原始终端输入模式，刷新或加载网络数据时方向键不会被终端回显成控制字符。方向键兼容 CSI、SS3 与带参数序列，手机远程终端 0.30 秒分段发包也能识别。
  - **总览**：钱包、银行、日息、签到、在线、VIP、社区与守护状态集中展示；
  - **账本**：按事件汇总金粒流水与资源销售收入，`c` 导出 CSV 到 `exports/`；
  - **VIP**：显示会员状态、到期倒计时、自动续费状态与页面里的全部套餐；有效期内页面只显示已购月度时，会按官方公告补出半年 / 年度参考档位并标注「公告价」（仅作展示）；多套餐时 `↑` `↓` 切换并保存偏好，`v` 切换自动续费（需确认），`n` 按所选套餐尝试续费（有效期内无入口时直接提示）；
  - **社区**：未读提醒、最近私信与我的资源（最多 20 个），超出屏幕时 `↑` `↓` 选择并自动滚动；
  - **排行**：按金粒、发帖、资源等维度查看榜单，页面列出带序号的榜单，按数字选榜再按 `Enter` 换榜（读取榜单缓存并加载该榜完整排名，每个榜只拉一次）；进入排行后 `↑` `↓` 在当前榜完整排名中滑动查看，窗口每次显示 5 名，名次数值按千位分隔、最多两位小数；前 5 名有自己时直接显示名次，完整列表已有自己时也会直接标出，按 `m` 才翻页继续查询我的排名，`r` 清空缓存重新拉取；
  - **商店**：工具商店商品每页显示 10 个，`n` / `p` 翻页，页头显示当前页码和商品区间；`v` 输入商品 ID 只读查看详情（价格、库存上限、用户组、限购、钱包余额与可购买状态，留空关闭）；`b` 买商品走真实购物车结算（详情页核对价格、库存、余额、可购买用户组与限购 → 加入购物车 → 付款台提交购买 → 核验背包与扣款），支持 `17` 或 `17x2` 输入数量，确认框显示总价与限制提示，库存不足 / 余额不足在确认前直接拦下并显示原因，失败会显示站点返回的具体原因并清理本次加购；`x` 清空购物车（需确认）；售罄 / 下架 / 不存在商品直接拦截；`d` 在任意分页快捷存银行。
- **VIP 与自动续费**：读取 `/account/upgrades` 的会员状态、到期时间与页面上的所有套餐（名称、价格、币种、周期、升级 ID、购买入口）。官方公告的档位为月度 1000 金粒/月、半年 5000 金粒/半年、年度 10000 金粒/年；会员有效期内页面只渲染已购套餐时，程序用这份公告目录补齐展示并标注「公告价」，仅作参考；到期后页面列出真实可购项时以页面价格和入口为准并自动合并。开启 `vip.auto_renew` 后，在面板启动、一键执行和每日流程开头检查续费窗口（默认到期前 2 天）；余额满足保留线时按所选套餐续费并刷新状态。`vip.preferred_plan` 可填套餐名或升级 ID；留空优先当前套餐，当前套餐有效但页面没有续费入口时保持当前档位，已到期或没有当前套餐时选最便宜的可购套餐。同一天只自动续一次，WAF 或异常不写入当天完成标记。
- **积分账本与资源销售统计**：翻阅 `/credits/transactions/` 多页流水，按签到、红包、资源出售、银行存取、转账等事件汇总，统计资源销售收入与占比；`ledger --csv` 导出明细。
- **社区互动与提醒**：抓取 `/account/alerts` 未读提醒、最近私信、我的资源列表；`rank` 支持多维度榜单；`report` 生成最近 N 天周报，`--offline` 仅使用本地流水；周报把每日流程与手动操作分开统计，手动买商品 / VIP 续费 / 转账 / 取款按成功次数与金额（分币种）汇总。
- **工具商店与自动顶贴 / 高亮**：解析 `/tool-shop/` 商品列表（跳过头像链接取标题，识别售罄/下架状态）、商品详情、付款台与背包；详情页读取「价格信息」价格行、「可购买用户组」、限购、库存与钱包余额；`shop buy <id> [--quantity N]` 按真实流程「详情预检 → 加入购物车 → 付款台 `/tool-shop/checkout/update` 提交 `purchase` → 背包 / 钱包核验」，只结算目标商品，数量非法直接拒绝，数量超过详情页库存或余额不足在购买页前拦下，失败自动移出本次加购；`shop cart` 查看购物车、`shop clear` 清空；XenForo JSON / HTML 错误原样显示，售罄、下架或超限商品在提交前拦截。开启 `shop.auto_bump` / `shop.auto_highlight` 后，按主题每天尝试一次，顶贴与高亮各自设置每日预算，余额低于保留线时跳过。
- **取款与转账**：`withdraw` 从银行取回指定金额，支持 `--all` 与 `--dry-run`；`transfer` 向指定用户转账（需确认）。`shop buy`、`vip --renew`、`transfer`、`withdraw` 真正提交后（成功或失败）会把手动操作写入 `history.jsonl`，`--dry-run` 和只读预览不写记录。开启 `transfer.auto_enabled` 后，按收款人列表、单次金额、每日次数与保留线自动转账。
- **自动任务入口**：`run`、守护进程与面板一键执行在开头按配置处理 VIP 自动续费、自动转账、自动顶贴与高亮，每步输出回执。写操作默认关闭，在设置页开启时需二次确认并显示预算、收款人与主题配置提示。
- **配置文件**：118 项行为参数集中在 `config.json`。`config` 打印带批注的当前配置，`config --set key=value` 修改单项并保存，`config.schema.json` 为编辑器提供补全与校验。
- **维护命令**：`history` 查看执行记录和手动操作记录（成功 / 失败、金额、失败原因），`cookie --check` 检查 Cookie 状态，`autostart` 配置开机自启（Termux:Boot / systemd / launchd / Windows 任务计划程序），`update` 获取新版本：优先读取 GitHub Release；GitHub 不可达时从 jsDelivr 元数据解析最新版本，依次尝试四个精确版本节点，并采用版本号最高且不低于当前的载荷。

## 文档

- [使用说明](docs/使用说明.md)：一条命令安装、开机自启，Cookie 是什么、怎么拿、过期怎么换的完整步骤
- [配置说明](docs/配置说明.md)：`config.json` 逐项含义、默认值与常见改法
- [方案与规范](docs/方案与规范.md)：行为边界、节奏设计、接口与状态文件
- [测试报告](docs/测试报告.md)：单元测试、界面测试、真实动作与守护进程测试记录
- [更新记录](CHANGELOG.md)：各版本改动
- [参与开发](CONTRIBUTING.md)：本地运行、测试与提交约定

## 运行环境

| 环境 | 能做什么 | 从哪获取 |
|---|---|---|
| **Android · Termux**（手机推荐） | 全部功能：交互面板、签到、红包、水楼、在线挂机、后台守护、Termux:Boot 开机自启、剪贴板读取（需 `termux-api`） | F-Droid 装 [Termux](https://f-droid.org/packages/com.termux/)（应用商店版本太旧）；开机自启再装 [Termux:Boot](https://f-droid.org/packages/com.termux.boot/) |
| **Linux / macOS**（含 WSL） | 全部功能；Linux 用 systemd 用户服务、macOS 用 launchd 开机自启；剪贴板读取分别用 `wl-paste` / `xclip` / `xsel` 与 `pbpaste` | 系统自带终端；缺 Python 时安装脚本调包管理器装 |
| **Windows 10+** | 全部功能；守护用 `pythonw.exe` 脱离窗口，`autostart` 通过任务计划程序创建登录任务，剪贴板读取用 PowerShell `Get-Clipboard` | 系统自带 PowerShell / CMD；缺 Python 时安装脚本用 winget 或 choco 装，或到 [python.org](https://www.python.org/downloads/windows/) 下载 |
| **FreeBSD / OpenBSD** | 全部功能（命令行、交互面板与守护）；开机自启用启动脚本或 cron `@reboot` 手动配置；剪贴板读取需安装 `xclip` 或 `xsel` | 系统自带 sh；安装脚本用 `pkg` / `pkg_add` 装 Python |
| **Android · Pydroid 3**（Python 编译器 App） | **只支持一次性命令**：`doctor`、`run`、`scan`、`deposit`、`water`、`online --beat`、`status`、`history`、`cookie`、`withdraw`、`ledger`、`rank`、`vip`、`shop`、`transfer`、`community`、`report`、`config`；**不能跑交互面板、后台守护、在线挂机和开机自启** | 在 Google Play 搜 Pydroid 3；程序文件用下面「手动下载」里的直链 |

交互面板依赖真实终端（termios / msvcrt 读键与 ANSI 画面），Pydroid 3 的图形控制台不是 TTY，会提示「交互面板要在真正的终端里跑」；后台守护需要脱离终端常驻，而 Pydroid 3 作为普通 App 在切后台后会被系统冻结或结束。临时查看账户或手动跑一轮可使用 Pydroid 3；每日签到与 24 小时在线建议使用 Termux。

## 安装

### 一条命令（推荐）

一条命令完成下载、环境自检、配置向导和启动守护进程。

**Linux / macOS / Android Termux / FreeBSD / OpenBSD**：

```bash
curl -fsSL https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh
```

如果 `raw.githubusercontent.com` 解析不了（部分移动网络会出现），可改用 jsDelivr 镜像。下面的地址带当前版本标签，各节点内容一致；安装脚本内部会解析最新版本并依次尝试四个精确版本节点：

```bash
curl -fsSL https://cdn.jsdelivr.net/gh/Caesar1486/minebbs-auto@v2.6.18/install.sh | sh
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

**Pydroid 3（Android 的 Python 编译器）**：在手机浏览器打开上面 `minebbs_auto.py` 的直链下载，用 Pydroid 3 打开运行。它只能跑一次性命令（`doctor`、`run`、`status`、`ledger`、`rank`、`vip`、`shop` 等，在它的终端里带参数运行；直接点 Run 会走不带参数的默认入口并提示改用一次性命令），**交互面板、后台守护、在线挂机在 Pydroid 3 里用不了**。Cookie 可以把别处配好的 `config.json` 放到同目录，或在它的终端里跑 `python minebbs_auto.py cookie "整串 Cookie"`。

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
| 04 账户中心 | 6 分页看板：总览 / 账本 / VIP / 社区 / 排行 / 商店；商店支持 `n`/`p` 翻页与 `v` 查看商品详情；支持导出 CSV、切换自动续费、按数量购买商品、清空购物车、存银行等动作键 |
| 05 全自动守护 | 启动 / 停止守护进程，查看运行日志 |
| 06 在线挂机 | 看挂机状态、立刻发一次心跳、开关挂机、设置上下线计划 |
| 07 更新 Cookie | 粘贴新的整串 Cookie 并验证保存 |
| 08 偏好设置 | 三组 18 项：日常（存银行、留零钱、水楼、红包、巡检间隔与上限）、自动任务（VIP 续费、自动转账、自动顶贴、自动高亮，开启需确认）、账本 / 排行；时间字段按 `HH:MM` 格式校验 |
| 09 退出 | 退出面板 |

### 命令行

| 命令 | 说明 |
|---|---|
| `python3 minebbs_auto.py run [--jitter] [--no-scan] [--no-water]` | 无人值守跑一轮每日流程；`--jitter` 先随机等 0–`random_delay_max` 秒 |
| `python3 minebbs_auto.py scan` | 只巡检红包（巡检后按 `bank.auto_deposit` 存银行）；加 `--all` 全量搜索所有关键词分页与历史页，只处理没检查过的帖子 |
| `python3 minebbs_auto.py deposit` | 立刻按保留零钱设置把钱包闲钱存进银行 |
| `python3 minebbs_auto.py withdraw <金额> [--all] [--dry-run] [--yes]` | 从银行取回指定金额；`--dry-run` 只检查不提交 |
| `python3 minebbs_auto.py ledger [--pages N] [--csv] [--out 文件]` | 翻积分流水并按事件汇总；`--csv` 导出到 `exports/` |
| `python3 minebbs_auto.py rank [--key 榜名] [--me]` | 查看社区排行榜；`--me` 只显示自己的名次 |
| `python3 minebbs_auto.py vip [--auto on\|off] [--plan 套餐] [--renew] [--force] [--dry-run] [--yes] [--json]` | 查看 VIP 状态与全部套餐、开关自动续费或按指定套餐续费 |
| `python3 minebbs_auto.py shop list\|inventory\|cart\|buy <id> [--quantity N] [--yes]\|clear [--yes]` | 查看商品 / 背包 / 购物车，购买指定商品（真实加购并结算），或清空购物车 |
| `python3 minebbs_auto.py transfer <用户> <金额> [--message 留言] [--yes]` | 给指定用户转账（默认先确认） |
| `python3 minebbs_auto.py community` | 拉取未读提醒、最近私信、我的资源与排行榜概要 |
| `python3 minebbs_auto.py report [--days N] [--offline] [--save]` | 生成最近 N 天周报，分开统计每日流程与手动操作；`--offline` 只用本地流水 |
| `python3 minebbs_auto.py water [--force]` | 只去水楼回帖；`--force` 忽略每日上限和间隔 |
| `python3 minebbs_auto.py online [--beat]` | 看在线挂机状态；`--beat` 立刻发一次在线心跳 |
| `python3 minebbs_auto.py status` | 打印账户概览（含在线挂机状态） |
| `python3 minebbs_auto.py cookie "xf_user=...; xf_session=..."` | 更新 Cookie 并验证 |
| `python3 minebbs_auto.py cookie --check` | 检查当前保存的 Cookie 是否还有效 |
| `python3 minebbs_auto.py history [N] [--json]` | 查看最近 N 条执行记录和手动操作记录（默认 15，最多 200） |
| `python3 minebbs_auto.py daemon start\|stop\|status\|run\|log` | 管理后台守护进程 |
| `python3 minebbs_auto.py config [--json] [--set key=value ...]` | 打印当前生效配置和每项说明（`--json` 输出脱敏 JSON）；`--set` 直接改单项并保存，拒绝 `cookies*` 与未知键 |
| `python3 minebbs_auto.py doctor [--online]` | 环境自检；`--online` 额外发一次只读首页请求检查 Cookie 与 WAF 状态 |
| `python3 minebbs_auto.py autostart enable\|disable\|status` | 配置开机自启（Termux:Boot / systemd 用户服务 / launchd / Windows 计划任务） |
| `python3 minebbs_auto.py update [--check] [--force]` | 检查并更新 `minebbs_auto.py`：优先请求 GitHub Release，不通时从 jsDelivr 元数据解析最新版本并尝试四个精确版本节点，采用版本号最高且不低于当前的载荷；`--force` 同样拒绝降级 |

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
- **Windows**：调用 `schtasks` 创建名为 `MineBBS-Auto` 的登录任务，执行 `pythonw.exe minebbs_auto.py daemon run`；`schtasks` 不可用或创建失败时返回手动配置步骤。

## 配置

配置保存在项目目录的 `config.json`，首次保存时会 `chmod 600`。行为参数都在这里，逐项含义、默认值和常见改法见 [配置说明](docs/配置说明.md)，字段与默认值同时写在 `config.example.json` 和 `config.schema.json` 里（编辑器打开 `config.json` 会有悬浮提示）。

| 分组 | 字段 | 说明 |
|---|---|---|
| 账号 | `cookies` `user_agent` `random_delay_max` | 登录 Cookie 字典、请求 UA、`--jitter` 随机等待上限（秒） |
| `signin` | `reward` `before_midnight` `fallback_time` | 签到奖励、零点前兜底签到开关与每日核对时刻 |
| `bank` | `auto_deposit` `deposit_reserve` `page_path` `deposit_path` `withdraw_path` `tx_path` `tx_limit` | 自动存银行、钱包保留零钱、银行存取与流水路径、概览显示流水条数 |
| `red_packet` | `enabled` `keywords` `title_keywords` `search_title_only` `forum` `sources` `whats_new_pages` `forum_pages_per_scan` `forum_total_pages` `extra_forums` `extra_forums_pages_per_scan` `extra_forums_total_pages` `max_threads_per_scan` `recheck_hours` `claim_message` `claimed_keep` `checked_keep_days` | 红包巡检开关、搜索词、仅标题搜索、水区与补充版块、发现来源、翻页量、留言语料、记录保留 |
| `water_reply` | `enabled` `thread` `daily_max` `min_gap_hours` `used_keep` `messages` | 水楼回帖开关、帖子 slug、每日上限、最小间隔、语料池与去重记忆 |
| `online` | `enabled` `mode` `start_time` `online_minutes` `offline_minutes` `repeat` `heartbeat_min` `heartbeat_max` `jitter_seconds` `paths` `retry_minutes` | 在线挂机：一直在线或按计划上下线、心跳间隔与抖动、轮流访问的页面 |
| `daemon` | `window_start` `window_end` `daily_center` `daily_sigma_ratio` `scan_min_minutes` `scan_max_minutes` `first_scan_min_sec` `first_scan_max_sec` `quiet_start` `quiet_end` `quiet_jitter_min` `quiet_jitter_max` `tick_seconds` `auth_retry_minutes` `retry_daily_minutes` `retry_scan_minutes` `start_timeout_seconds` `stop_timeout_seconds` | 每日时间窗与分布、巡检节奏、静默时段、循环与各类退避时间 |
| `http` | `timeout` `pace_min` `pace_max` | 单次请求超时与请求后停顿范围 |
| `human` | `pause_scale` `typing_min` `typing_max` `typing_cap` | 操作停顿倍率与打字节奏 |
| `vip` | `auto_renew` `renew_days_before` `upgrade_id` `preferred_plan` `cost_gold` `min_gold_reserve` `upgrades_path` `remind_days` | VIP 状态页路径、自动续费开关、提前提醒天数、优先套餐（套餐名或升级 ID）、兼容升级 ID、兜底费用与余额保留线 |
| `ledger` | `max_pages` `export_dir` `resource_event` | 流水翻页上限、CSV 导出目录、识别资源出售的事件名 |
| `community` | `alerts_limit` `dm_limit` `rank_keys` `rank_max_pages` `alerts_path` `dm_path` `members_path` `resources_path` | 提醒 / 私信 / 排行榜 / 我的资源抓取条数、榜单维度与页面路径 |
| `shop` | `enabled` `auto_bump` `bump_item_id` `bump_item_cost` `bump_threads` `bump_budget_per_day` `auto_highlight` `highlight_item_id` `highlight_item_cost` `highlight_threads` `highlight_budget_per_day` `min_gold_reserve` | 工具商店解析、自动顶贴 / 高亮商品 ID 与单价、目标主题列表、分开的每日预算、余额保留线（自动写操作默认关） |
| `transfer` | `auto_enabled` `recipients` `amount` `min_gold_reserve` `max_per_day` `message` `send_path` | 自动转账开关、收款人列表、单次金额、每日次数上限、余额保留线、附言与提交路径（默认关） |
| `ui` | `refresh_seconds` `live_refresh_seconds` `log_tail` `log_lines` | 按键轮询间隔、自动刷新间隔、守护页与完整日志显示行数 |
| `logging` | `max_bytes` `history_max_lines` | `daemon.log` 轮转阈值、`history.jsonl` 最多保留行数 |

改完存盘即生效。终端里跑 `python3 minebbs_auto.py config` 可以看合并后的当前配置和每项批注；`config --json` 输出脱敏 JSON；`config --set shop.auto_bump=true` 可直接改单项并保存。旧版（v2.0.0 及以前）写在顶层的 `auto_deposit` / `deposit_reserve` 读取时会自动迁移进 `bank` 分组。

运行状态保存在 `state.json`（下次执行时间、检查过的帖子、待检查候选队列 `red_queue`、已领红包、水楼记录、在线心跳记录、自动任务回执），每日流程和手动写操作都会追加到 `history.jsonl`，守护日志在 `daemon.log`，导出的流水 CSV 在 `exports/`。这些文件和 `config.json`、`exports/` 都在 `.gitignore` 里。

## 隐私

- Cookie 只保存在本机 `config.json`，只随请求发往 `www.minebbs.com`。
- 除手动执行 `update` 访问 GitHub / jsDelivr 外，网络请求只发往 `www.minebbs.com`。
- 日志只记录事件、金额与时间，不写 Cookie。
- `config.json`、`state.json` 写入时权限为 600。

## 已知限制

- 雷池 WAF 的 `sl_jwt_session` 约 1 小时过期；论坛登录态也可能因改密码、异地退出或邮箱两步验证失效。此时在浏览器重新登录或完成验证，再通过面板 `[07]` 或 `cookie` 子命令更新 Cookie。在线心跳被拦截时，守护进程记录日志并按 `daemon.auth_retry_minutes`（默认 30 分钟）退避重试，更新 Cookie 后下一轮恢复。
- 在线时长按相邻两次访问的间隔累计，心跳间隔需明显小于论坛判定阈值；默认 3–6 分钟，`online.heartbeat_max` 建议保持在 15 分钟以内。
- 红包巡检仅处理公开可领的帖子，带口令或条件的帖子会跳过。已领过或已领完的帖子页面仍可能保留表单，程序以钱包差额判断，并记录到已检查列表，间隔 `recheck_hours` 后再查。
- 取款、购买、续费、转账、提醒、私信与资源页依据页面表单和结构识别，缺少入口时跳过并输出原因；站点改版后需要更新配置中的对应路径。
- 自动续费、自动转账、自动顶贴 / 高亮会消耗金粒，默认全部关闭。开启前请确认余额保留线、预算、收款人与主题配置；手动写命令需 `--yes` 或交互确认。
- 水楼回帖不增加金粒（论坛流水无对应记录），用于满足水区版规的活跃要求。
- Windows 下 `daemon start` 使用同目录的 `pythonw.exe` 启动守护进程，关闭终端窗口不影响运行；异常退出后可在任务管理器结束残留进程，或删除 `daemon.pid`。

## 更新记录

各版本的改动见 [CHANGELOG.md](CHANGELOG.md)。

## 许可

[MIT](LICENSE)