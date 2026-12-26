# MineBBS 金粒管家

[![Release](https://img.shields.io/github/v/release/Caesar1486/minebbs-auto?style=flat-square)](https://github.com/Caesar1486/minebbs-auto/releases)
[![tests](https://img.shields.io/github/actions/workflow/status/Caesar1486/minebbs-auto/tests.yml?style=flat-square&label=tests)](https://github.com/Caesar1486/minebbs-auto/actions/workflows/tests.yml)
[![License](https://img.shields.io/github/license/Caesar1486/minebbs-auto?style=flat-square)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org)
[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20macOS%20%7C%20Windows%20%7C%20Termux-4CAF50?style=flat-square)](#环境要求)

跑在终端里的 MineBBS 金粒打理工具：每日签到、把钱包里的金粒存进银行吃利息、巡检全站帖子领红包、去官方水楼回一帖、顺手挂着刷在线时长，再交给一个常驻守护进程在每天的随机时段自己完成。

整个程序就是 `minebbs_auto.py` 一个文件，第三方依赖只有 `requests`，缺了会自动用 pip 装上。启动后是一个适配 40 列窄终端的交互面板，带 24 位色卡片、渐变标题和逐步骤动画。第一次运行会进引导，把 Cookie 怎么拿、贴在哪、要开哪几项一次问完；配置写进本地 `config.json`，文件权限 600。

所有能调的行为参数都在 `config.json` 里（带 JSON Schema 和逐项说明），改完存盘即生效。守护进程按正态分布把每日任务落在设定时段里，白天每隔 45–110 分钟随机巡检一轮红包，每隔 3–6 分钟发一次在线心跳，凌晨静默时依旧挂着在线。遇到雷池 WAF 挑战或登录失效不会硬闯，等下一个周期再试并在日志里记下原因。

## English

**A terminal dashboard and resident daemon that automates daily MineBBS credits: sign-in, bank deposit, red-packet hunting across the whole forum, and the official water-thread reply.**

The whole tool is a single Python file with one dependency (`requests`, auto-installed when missing). Run it for an interactive panel with a first-run wizard, or `daemon start` to let it handle everything on a randomized schedule. Cookies live only in the local `config.json` (mode 600) and are never sent anywhere except minebbs.com.

It also keeps your account online around the clock: the forum counts online time from the gap between two visits, so a heartbeat page view every 3–6 minutes keeps the clock running. Prefer a schedule? Set `online.mode` to `schedule` and pick when to go online, how long to stay, and how long to rest before the next round.

Never handled a Cookie before? A Cookie is just the login pass your browser keeps after you sign in to minebbs.com; the tool needs a copy of it to act as you. [docs/使用说明.md](docs/使用说明.md) §4 explains it in plain Chinese, with step-by-step instructions for desktop and phone.

## 功能

- **每日签到**：读取首页签到卡片状态，未签到则提交 `mjc-signin-form`，一次 +50 金粒。
- **自动存银行**：签到后读取银行余额与钱包，按整数把零钱存进银行（可设置保留零钱），享 0.05% 日息复利。
- **红包巡检**：站内多关键词轮换搜索 + 水区版块页轮转（40 页范围每轮翻 3 页）+ 最新回复列表，新旧红包帖都能翻到；发现 `openBonus` 表单就提交领取，用钱包前后差额判断是否真的领到，领过或领完的记下不再反复点。
- **官方水楼回帖**：只去版规指定的水楼帖，默认每天 1 帖、两次间隔至少 4 小时，文案从本地语料池随机挑，不重复。
- **在线时长挂机**：每隔 3–6 分钟带 Cookie 轮流访问 `/`、`/whats-new/`、`/forums/water/`，论坛按相邻两次访问的间隔累计在线时长，默认 24 小时不断；也可以切换成按计划上下线（几点上线、挂多久、休息多久后再上）。
- **守护进程**：每日任务在 `07:30–11:30` 窗口内按正态分布取时刻，红包巡检 45–110 分钟随机一次并避开 `00:30–07:00`，在线心跳全天照跑，日志超过 2MB 自动轮转。
- **首次启动向导**：没有 Cookie 时自动进入，说明怎么拿、贴进去后立刻验证，再逐项问偏好并落盘。
- **依赖与环境自检**：`doctor` 检查 Python 版本、终端、平台、requests、pip、目录和 Cookie 状态，可自动安装缺失依赖（依次尝试默认源和配置里的镜像，再退回 ensurepip，Termux 下走 `pkg`）。
- **交互面板**：账户概览、一键执行、红包巡检、水楼回帖、在线挂机、守护开关、更新 Cookie、偏好设置；44 列终端下盒子不折行。
- **配置随手改**：70 多项行为参数全部在 `config.json`，`python3 minebbs_auto.py config` 打印带批注的当前配置，`config.schema.json` 给编辑器提供悬浮提示与校验。

## 文档

- [使用说明](docs/使用说明.md)：从装 Python 到开机自启，Cookie 是什么、怎么拿、过期怎么换的完整步骤
- [配置说明](docs/配置说明.md)：`config.json` 逐项含义、默认值与常见改法
- [方案与规范](docs/方案与规范.md)：行为红线、仿真节奏、接口与状态文件
- [测试报告](docs/测试报告.md)：单元测试、界面测试、真实动作与守护进程测试记录

## 安装

1. 获取代码。

   ```bash
   git clone https://github.com/Caesar1486/minebbs-auto.git
   cd minebbs-auto
   ```

   或者到 [Releases](https://github.com/Caesar1486/minebbs-auto/releases) 下载最新源码包解压。

2. 确认 Python 3.8+，直接启动（缺少 `requests` 会自动安装）：

   ```bash
   python3 minebbs_auto.py
   ```

3. 第一次启动进入向导，按提示贴上 Cookie（是什么、怎么拿见下一节），回答几个开关问题即可。

也可以先手动复制一份示例配置再按向导修改：

```bash
cp config.example.json config.json
```

## Cookie 是什么，从哪来

Cookie 是浏览器帮你存的一小段文字。在 minebbs.com 输完账号密码登录后，论坛会给浏览器发一张「临时会员卡」；以后每次再打开论坛，浏览器都自动把它亮给论坛，论坛凭它认出你是谁，不用每页都重新登录。

这个脚本没有浏览器，不会自己登录，所以要你把这张卡复制给它：在浏览器登录 minebbs.com 后，按 `F12` → **Network** → 刷新 → 点第一个 `minebbs.com` 请求 → 复制 **Request Headers** 里的 `Cookie` 整串（形如 `xf_user=...; xf_session=...; sl-session=...`），贴进第一次启动的向导，或者面板 `[07] 更新 Cookie`。

它等同于你的登录状态，只存在本机 `config.json`（权限 600），只发给 minebbs.com，别发给别人、别贴进截图。手机怎么拿、每一步截图级的说明、过期怎么换，见[使用说明第 4 节](docs/使用说明.md)。

## 环境要求

| 项目 | 要求 |
|---|---|
| Python | 3.8 及以上 |
| 依赖 | `requests`（自动安装） |
| 系统 | Linux / macOS / Windows / Android Termux |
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
| `q` | 退出 |

| 菜单 | 功能 |
|---|---|
| 01 一键执行 | 签到 → 存银行 → 红包巡检 → 水楼回帖，一步一动画出结果 |
| 02 红包巡检 | 只跑一轮全站红包搜索与领取 |
| 03 水楼回帖 | 只去官方水楼回一帖（受每日上限约束） |
| 04 账户概览 | 钱包、存款、日息、下次结息时间、最近金粒流水 |
| 05 全自动守护 | 启动 / 停止守护进程，查看运行日志 |
| 06 在线挂机 | 看挂机状态、立刻发一次心跳、开关挂机、设置上下线计划 |
| 07 更新 Cookie | 粘贴新的整串 Cookie 并验证保存 |
| 08 偏好设置 | 修改自动存银行、留零钱、水楼与红包开关、时段等参数 |
| 09 退出 | 退出面板 |

### 命令行

| 命令 | 说明 |
|---|---|
| `python3 minebbs_auto.py run [--jitter] [--no-scan] [--no-water]` | 无人值守跑一轮每日流程；`--jitter` 先随机等 0–`random_delay_max` 秒 |
| `python3 minebbs_auto.py scan` | 只巡检红包 |
| `python3 minebbs_auto.py water [--force]` | 只去水楼回帖；`--force` 忽略每日上限和间隔 |
| `python3 minebbs_auto.py online [--beat]` | 看在线挂机状态；`--beat` 立刻发一次在线心跳 |
| `python3 minebbs_auto.py status` | 打印账户概览（含在线挂机状态） |
| `python3 minebbs_auto.py cookie "xf_user=...; xf_session=..."` | 更新 Cookie 并验证 |
| `python3 minebbs_auto.py daemon start\|stop\|status\|run\|log` | 管理后台守护进程 |
| `python3 minebbs_auto.py config [--json]` | 打印当前生效配置和每项说明（`--json` 输出脱敏 JSON） |
| `python3 minebbs_auto.py doctor [--no-install]` | 环境自检，默认缺依赖时自动安装 |

### 守护进程与开机自启

```bash
python3 minebbs_auto.py daemon start    # 后台启动，脱离终端
python3 minebbs_auto.py daemon status   # 查看 PID、下次每日 / 巡检时间
python3 minebbs_auto.py daemon log      # 看最近日志
python3 minebbs_auto.py daemon stop     # 优雅停止
```

守护进程自己管时间，不需要 crontab。如果希望重启后自动拉起：

**Termux（手机）**：装 Termux:Boot，建 `~/.termux/boot/minebbs.sh`

```sh
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
cd ~/minebbs-auto
python3 minebbs_auto.py daemon start
```

**Linux（systemd）**：`~/.config/systemd/user/minebbs.service`

```ini
[Unit]
Description=MineBBS credits daemon

[Service]
WorkingDirectory=%h/minebbs-auto
ExecStart=/usr/bin/python3 %h/minebbs-auto/minebbs_auto.py run --jitter
Restart=on-failure

[Install]
WantedBy=default.target
```

**Windows**：任务计划程序新建任务，程序填 `pythonw.exe`，参数填 `minebbs_auto.py run --jitter`，起始位置填项目目录。

## 配置

配置保存在项目目录的 `config.json`，首次保存时会 `chmod 600`。所有行为参数都在这里，逐项含义、默认值和常见改法见 [配置说明](docs/配置说明.md)，字段与默认值同时写在 `config.example.json` 和 `config.schema.json` 里（编辑器打开 `config.json` 会有悬浮提示）。

| 分组 | 字段 | 说明 |
|---|---|---|
| 账号 | `cookies` `user_agent` `random_delay_max` | 登录 Cookie 字典、请求 UA、`--jitter` 随机等待上限（秒） |
| `signin` | `reward` | 签到一次奖励的金粒数（界面回执显示用） |
| `bank` | `auto_deposit` `deposit_reserve` `page_path` `deposit_path` `tx_path` `tx_limit` | 自动存银行、钱包保留零钱、银行与流水路径、概览显示流水条数 |
| `red_packet` | `enabled` `keywords` `title_keywords` `forum` `sources` `whats_new_pages` `forum_pages_per_scan` `forum_total_pages` `max_threads_per_scan` `recheck_hours` `claim_message` `claimed_keep` `checked_keep_days` | 红包巡检开关、搜索词、版块、三路发现、翻页量、留言语料、记录保留 |
| `water_reply` | `enabled` `thread` `daily_max` `min_gap_hours` `used_keep` `messages` | 水楼回帖开关、帖子 slug、每日上限、最小间隔、语料池与去重记忆 |
| `online` | `enabled` `mode` `start_time` `online_minutes` `offline_minutes` `repeat` `heartbeat_min` `heartbeat_max` `jitter_seconds` `paths` `retry_minutes` | 在线挂机：一直在线或按计划上下线、心跳间隔与抖动、轮流访问的页面 |
| `daemon` | `window_start` `window_end` `daily_center` `daily_sigma_ratio` `scan_min_minutes` `scan_max_minutes` `first_scan_min_sec` `first_scan_max_sec` `quiet_start` `quiet_end` `quiet_jitter_min` `quiet_jitter_max` `tick_seconds` `auth_retry_minutes` `retry_daily_minutes` `retry_scan_minutes` `start_timeout_seconds` `stop_timeout_seconds` | 每日时间窗与分布、巡检节奏、静默时段、循环与各类退避时间 |
| `http` | `timeout` `pace_min` `pace_max` | 单次请求超时与请求后停顿范围 |
| `human` | `pause_scale` `typing_min` `typing_max` `typing_cap` | 操作停顿倍率与打字节奏 |
| `ui` | `refresh_seconds` `log_tail` `log_lines` | 主菜单刷新间隔、守护页与完整日志显示行数 |
| `logging` | `max_bytes` `history_max_lines` | `daemon.log` 轮转阈值、`history.jsonl` 最多保留行数 |
| `install` | `mirrors` | 缺依赖时依次尝试的 pip 镜像地址 |

改完存盘即生效。终端里跑 `python3 minebbs_auto.py config` 可以看合并后的当前配置和每项批注；`config --json` 输出脱敏 JSON。旧版（v2.0.0 及以前）写在顶层的 `auto_deposit` / `deposit_reserve` 读取时会自动迁移进 `bank` 分组。

运行状态保存在 `state.json`（下次执行时间、检查过的帖子、已领红包、水楼记录、在线心跳记录），每次运行追加一行到 `history.jsonl`，守护日志在 `daemon.log`。这些文件和 `config.json` 都在 `.gitignore` 里。

## 隐私

- Cookie 只写在本机 `config.json`，除了发往 `www.minebbs.com` 本身，不会上传到任何地方。
- 程序没有遥测、统计、远程配置。
- 日志只记事件与时间（签到、存钱、领到多少、翻了多少帖），不记 Cookie 内容。
- `config.json`、`state.json` 写入时权限为 600。

## 已知限制

- 雷池 WAF 的 `sl_jwt_session` 大约 1 小时过期；论坛登录态也可能因改密码、在别处退出或被要求邮箱两步验证而失效。遇到时在浏览器重新登录 / 过验证，再按「Cookie 是什么」一节把新的 Cookie 贴进面板 `[07]` 或 `cookie` 子命令。在线心跳同样会被拦下：守护进程会记一行日志、按 `daemon.auth_retry_minutes`（默认 30 分钟）退避重试，更新 Cookie 后自动接着挂。
- 在线时长按「相邻两次访问的间隔」累计，心跳间隔必须明显小于论坛的判定阈值；默认 3–6 分钟一次，别把 `online.heartbeat_max` 调到 15 分钟以上。
- 红包只能领公开可领的帖子，需要口令或条件的不碰；已经领过或已被领完的帖子页面仍可能显示表单，程序以钱包差额判断，所以会把它们标成已检查、隔 `recheck_hours` 再来。
- 水楼回帖实测不增加金粒（论坛流水里没有对应记录），保留它只是为了遵守版规里的活跃要求。
- Windows 下的后台守护通过 `pythonw` 任务计划或手动 `daemon start` 运行，`daemon stop` 依赖 pid 文件，异常退出后可能需要手动清理 `daemon.pid`。

## 更新记录

### v2.1.0

- 所有行为参数搬进 `config.json`：新增 `bank` `http` `human` `ui` `logging` `install` `online` 等分组，守护节奏、心跳间隔、日志阈值、镜像地址、语料池、路径全部可改；旧版顶层的 `auto_deposit` / `deposit_reserve` 读取时自动迁移。
- 新增在线时长挂机：默认一直在线（每 3–6 分钟一次心跳，轮流访问 `/`、`/whats-new/`、`/forums/water/`），支持 `schedule` 模式按「几点上线、挂多久、休息多久、是否循环」上下线；守护进程接入，面板新增 `[06] 在线挂机`，命令行新增 `online [--beat]`。
- 新增 `config` 子命令（打印带批注的当前配置，`--json` 输出脱敏 JSON）、`config.schema.json`（全量 JSON Schema，带每项说明）和 `docs/配置说明.md`。
- 代码补齐中文批注：配置体系、银行路径、守护调度、各 CLI 子命令逐项说明。
- 修复 `daemon.daily_center` / `daemon.daily_sigma_ratio` 设为 `0` 时被当成默认值的问题；`quiet_start` 与 `quiet_end` 相同视为不设静默段；静默段支持跨午夜。
- 单元测试由 19 项扩到 42 项：新增配置覆盖度、迁移、示例/schema 一致性、在线挂机计划与心跳调度等测试。

### v2.0.0

- 新增红包巡检：多关键词搜索、水区版块页轮转、最新回复列表三路发现，`openBonus` 表单领取，钱包差额判定。
- 新增官方水楼回帖，每日上限与最小间隔，随机语料。
- 新增后台守护进程：随机时段每日任务、随机巡检、夜间静默、日志轮转、WAF / 登录失效退避重试。
- 新增首次启动向导与偏好设置面板。
- 新增依赖自动安装与环境自检 `doctor`。
- 新增 24 位色界面、渐变标题、动画与 44 列窄终端适配（盒子宽度自适应、按显示宽度截断）。
- 新增单元测试与 pty 界面测试。

### v1.0.0

- 每日签到、自动存银行、交互面板、`run` / `status` / `cookie` 命令。

## 许可

[MIT](LICENSE)