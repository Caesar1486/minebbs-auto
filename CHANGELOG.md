# 更新记录

格式参照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [2.5.3] - 2026-12-26

### 修复
- 自动存银行不再只在每日流程末尾跑一次：红包巡检（守护进程定时巡检、面板单轮巡检、`scan` 命令）、面板启动 / 静默刷新、账户看板刷新都会按 `bank.auto_deposit` 把钱包闲钱存进银行。保留零钱填 0 时整数全存，钱包只剩余不足 1 金粒的小数零头。
- 修复一键执行存完银行后状态卡仍显示存前钱包余额的问题：存完立刻同步钱包、存款、利率的缓存。
- `run_daily` 记录的 `wallet_after` 改用存款后的钱包余额。

### 新增
- `python3 minebbs_auto.py deposit`：立刻按 `bank.deposit_reserve` 设置把钱包闲钱存进银行（不受 `auto_deposit` 开关限制）。

### 测试
- 新增 6 项离线单测：零保留全存、保留零钱、不足 1 金粒不发 POST、开关与 force、面板缓存同步、刷新时顺手结算；单元测试共 82 项。

## [2.5.2] - 2026-12-26

### 改进
- `update` 支持多镜像：GitHub Release 不通时依次请求 cdn / gcore / fastly / testingcf 4 个 jsDelivr 节点，校验载荷后取版本号最高的一个；低于当前版本的镜像载荷直接丢弃，避免某个节点缓存滞后导致误报「已经是最新版」或降级。
- `install.sh`、`install.ps1` 的 jsDelivr 兜底从单个 cdn 节点改为依次尝试 gcore / cdn / fastly / testingcf，某节点连不上或连接被重置时自动换下一个；下载失败提示同步。

### 测试
- 新增 2 项离线单测（多镜像选最高版本、force 时拒绝旧版镜像）；单元测试共 76 项。

## [2.5.1] - 2026-12-26

### 修复
- 修复手机 Termux 面板每隔 5 秒重画时把超高的几行（标题、状态卡上半截）挤进回滚缓冲，滚动查看时像「主面板重复刷了好几段」、旧帧残影叠在一起的问题：主菜单和账户看板都不再按固定间隔重画，只在按键或到 `ui.live_refresh_seconds` 定时刷新后重画一次。
- 清屏同时清回滚缓冲（`\033[3J\033[2J\033[H`），整帧一次写出，避免屏幕上看到半帧。
- 主菜单按终端行数自适应：少于 38 行或完整帧高于终端时自动换成单张「今日状态」紧凑卡（钱包/银行/总资产、在线/签到、挂机/守护、更新时间与巡检），20 行以内再省掉空行，菜单和底部提示仍完整显示；底部提示也会按列宽缩短。

### 新增
- 账户看板（04）同样整帧写出、空闲不重画，只在 `r` 或到点自动刷新后更新；`r` 刷新后「最近更新」时间用实际拉取时刻。
- 红包巡检转圈时显示本轮上限：`正在翻帖子 … 最多 60 秒，到点自动收工`。

### 改进
- 主菜单支持 `j` / `k` 移动（文档里早写了，之前只认方向键）。
- `ui.refresh_seconds` 改为只作等待按键时的轮询间隔，不会再触发重画。
- 新增离线 UI 稳定性测试 `tests/ui_stability_test.py`：小终端静置不重画、24×40 连续快速按键、WAF 错误态小屏、`live_refresh` 节奏；单测增加到 74 项。

### 测试
- 双后端单元测试 74 项通过；离线稳定性测试 4 个场景通过；65 秒静置实测只在 60 秒刷新时重画 1 次；44×42 联网 pty 测试 3 轮通过；临时副本实测 5 秒巡检上限在转圈和收尾页都正确显示。

## [2.5.0] - 2026-12-26

### 新增
- 主菜单换成「账户」+「自动运行」两张状态卡：钱包、银行、总资产、日息、签到、在线时长、社区数据、在线挂机、守护与下次巡检时间一眼可见；空闲每 60 秒静默拉一次最新数据（`ui.live_refresh_seconds`，0 = 关闭）。
- 账户概览改成动态看板：定时自动刷新，`r` 立即刷新，`q` / 回车返回；读取个人主页里的在线时长、注册时间、发帖、资源、获赞、积分、紫水晶、钻石、勋章，再加上钱包、银行、总资产、日息、结息时间、守护 / 挂机状态、今日红包和最近 5 条金粒流水。
- 红包巡检新增单轮时限 `red_packet.scan_timeout_seconds`（默认 60 秒，0 = 不限）：时间到了自动收工，界面、战报和守护日志提示「到时间上限，本轮没有红包」，不再一直翻帖；偏好设置里新增第 12 项「单轮巡检上限」。
- 主菜单支持 `1-9` 数字键直接打开对应菜单。

### 改进
- 向导和面板粘贴 Cookie 时改为整串回显（去掉 `getpass`），提示文字说明会完整显示、太长折行正常，方便核对。
- `install.sh` / `install.ps1` 的 jsDelivr 镜像改用 `@2` 版本范围，GitHub 不通时自动取最新 2.x；`update` 的镜像同样改用 `@2`，避免 `main` 分支缓存滞后。
- `status` 命令补上在线时长、注册时间和在线挂机状态；修复未定义 `state` 导致报错的问题。
- 带标题的盒子修复上边框比内容短 1 列的问题，左右边框现在对齐。

### 测试
- 单元测试 66 项双后端通过；44 列 pty 界面测试通过；对真实账号实测了个人资料解析、动态看板、8 秒上限巡检收工和在线心跳。

## [2.4.1] - 2026-12-26

### 修复
- `update` 改为直接请求 Release 资产直链（`releases/latest/download/`），不再依赖 GitHub API，避免未登录调用 API 时被 403 限流；GitHub 不通时再回退 jsDelivr 镜像。
- `install.sh` / `install.ps1` 的 jsDelivr 镜像地址固定到当前 Release 标签（v2.4.1），避免分支缓存还没刷新时下到旧文件。

## [2.4.0] - 2026-12-26

### 新增
- `history [N] [--json]`：查看最近执行记录，按签到、红包、存银行、水楼一行汇总。
- `cookie --check`：只检查当前保存的 Cookie 是否有效，不修改配置。
- `autostart enable|disable|status`：配置开机自启。Termux 写 `~/.termux/boot/minebbs-auto.sh`（含 `termux-wake-lock`），Linux 写 systemd 用户服务并尝试启用，macOS 写 launchd plist，Windows 给出任务计划程序步骤。
- `update [--check] [--force]`：从 GitHub 最新 Release 下载新版 `minebbs_auto.py`，校验大小、版本号和语法后原子替换；失败不动旧文件。

### 改进
- `install.sh` / `install.ps1` 增加 jsDelivr 镜像兜底：GitHub Release 和 `raw.githubusercontent.com` 都取不到时自动改从 `cdn.jsdelivr.net` 下载。
- README、使用说明、方案与规范补上新命令与镜像用法。

## [2.3.7] - 2026-12-26

### 改进
- 进度行统一成更清爽的紧凑写法：`.. / minebbs_auto.py (56% · 82/146K · 51K/s · 剩1s)`，宽窄终端同一套格式，不再分两套措辞。
- 终端列数探测更稳：依次看 `COLUMNS`、`tput`、`stty`（`/dev/tty` 与 fd 1）和 Python 的 `os.get_terminal_size`，探测不到才按 80 列处理。
- 按实际列宽选显示档位（带文件名 → 省文件名 → 省剩余时间 → 只留百分比），每行宽度都小于终端列数，彻底避免进度行折行叠成多行；内容没变的帧不重画，下载时隐藏光标、结束恢复。
- 修复极窄终端（44 列）下出现的进度行换行滚动问题。

## [2.3.6] - 2026-12-26

### 改进
- 进度行的点和转圈图标改成 `.. /` 的顺序（英文点 `.` 在前、旋转图标在后），点仍按每 20% 加一个、最多 5 个。
- 括号里补上基本信息：已下载百分比、已下载/总大小、实时网速、剩余时间；终端宽度 78 列以上显示文件名和完整信息，44 列窄终端自动收成 `.. - (61% · 89/146K · 55K/s · 剩1s)`，始终只用一行、原地刷新。
- 下完仍然清行显示 `✓ 文件名（已下载完 · 大小）`。

## [2.3.5] - 2026-12-26

### 改进
- `install.sh` 的下载进度改成一行旋转样式：`|` `/` `-` `\` 一格循环，前面按进度加 `·`（每 20% 一个，最多 5 个），后面括号写 `(已下载 N%)`，单行原地刷新。
- 下完清掉进度行，显示 `✓ 文件名（已下载完 · 大小）`。

## [2.3.4] - 2026-12-26

### 新增
- `install.sh` 下载时显示进度条：终端里每 0.15 秒刷新一行 `文件名  [████░░░░░░░░]  45%`，完成后清掉进度行、打印 `✓ 文件名（大小）`；重定向或日志里仍只打静态文字。大小通过 `Content-Length` 获取，拿不到时显示已下载字节；curl、wget、Python urllib 三种下载方式都有效。

## [2.3.3] - 2026-12-26

### 文档
- 去掉文档和界面里的自证式表述：删除方案与规范里的「不做的事」清单、使用说明里「脚本只执行表里的动作」「只调用站内可以手动完成的操作」等句子，表格「依据」列改成客观来源。
- 精简重复的「零第三方依赖 / 不用 pip」说明，每个文档只保留一处；请求节奏的问答改成直接列参数。
- 向导里的 Cookie 提示改为「Cookie 存在本机 config.json(600)」「请求只发往 minebbs.com」。

## [2.3.2] - 2026-12-26

### 修复
- Windows 下 `daemon start` / `daemon status` 会把正在跑的守护进程直接结束：Windows 的 `os.kill(pid, 0)` 实际调用 `TerminateProcess`，不能拿来探活。`_pid_ok` 在 Windows 上改用 `OpenProcess` + `GetExitCodeProcess` 判断进程是否还在。

### 文档
- README 英文简介去掉多余的“installs the dependency”，程序本身零第三方依赖。

## [2.3.1] - 2026-12-26

### 文档
- README 新增「运行环境（放哪跑）」：一览 Termux / Linux / macOS / Windows / FreeBSD / OpenBSD 支持全部功能，Android 的 Pydroid 3 只支持一次性命令，不能跑交互面板、后台守护和在线挂机，并写明原因。
- README 与 `docs/使用说明.md` 补齐下载方式：Windows CMD 一行命令、Release 资产直链（主程序 / 配置示例 / schema / 安装脚本）、Termux 与 Termux:Boot 的 F-Droid 链接、Pydroid 3 的下载与用法。
- `docs/方案与规范.md` 兼容性一节补充部分支持的环境。

### 改进
- 没有交互终端（Pydroid 3、管道、计划任务）且不带子命令启动时，提示改为列出可用的一次性命令（`doctor` / `run` / `status`），并说明面板要在 Termux 或电脑终端里跑。

## [2.3.0] - 2026-12-26

### 新增
- 零第三方依赖：内置标准库 HTTP 后端 `_UrllibSession`（urllib + http.cookiejar），没装 `requests` 时自动使用，装了仍优先用 `requests`；Cookie、重定向、POST 表单、468 等非 2xx 状态码都按同样方式处理。环境变量 `MINEBBS_HTTP=urllib` / `requests` 可强制指定后端。
- 一键安装脚本覆盖更多平台：Linux 新增 xbps（Void）、Nix，FreeBSD 用 `pkg`，OpenBSD 用 `pkg_add`，提权支持 `doas`；Windows 优先用 `py -3` 启动器，增加 `choco` 兜底。

### 改动
- 最低 Python 版本从 3.8 降到 3.6：去掉 `from __future__ import annotations`（3.7+），补 Python 3.6 在 Windows 重定向输出时的 UTF-8 兜底。
- Windows 启动时自动打开控制台 VT 颜色处理，旧版 conhost 也能显示 24 位色。
- 移除 `install.mirrors` 配置项、`requirements.txt` 和 `doctor --no-install`：不再需要 pip 装依赖，`doctor` 只做自检。
- 单测新增 6 项 `TestUrllibBackend`（共 48 项）；CI 增加 Python 3.8 任务与 `vermin -t=3.6-` 最低版本检查。

## [2.2.0] - 2026-12-26

### 新增
- 一键安装脚本 `install.sh`（Linux / macOS / Android Termux）与 `install.ps1`（Windows PowerShell）：检查并安装 Python 3.8+，从 Release 资产下载 `minebbs_auto.py`、`config.example.json`、`config.schema.json`，运行 `doctor` 装好 `requests`，没有 Cookie 时直接进入向导，完成后自动 `daemon start`。
- `install.sh` 支持 `--dir`（安装目录）、`--no-run`（只装不启动）、`--no-daemon`（不自动开守护）；Windows 对应环境变量 `MINEBBS_DIR`、`MINEBBS_NO_RUN=1`、`MINEBBS_NO_DAEMON=1`。重复运行即升级，`config.json`、`state.json` 等运行数据保留。
- `minebbs_auto.py`、`config.example.json`、`config.schema.json`、`install.sh`、`install.ps1` 作为 Release 资产上传，安装脚本优先走 `releases/latest/download/` 直链，取不到再从 `main` 分支下载。
- README 与 `docs/使用说明.md` 增加一条命令安装的说明，`docs/方案与规范.md`、`docs/测试报告.md` 同步。

### 改进
- Windows 下 `daemon start` 优先用同目录的 `pythonw.exe` 启动守护，并加 `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`，关掉终端窗口后守护继续运行。

## [2.1.1] - 2026-12-26

### 文档
- README 新增「Cookie 是什么，从哪来」一节；`docs/使用说明.md` 第 4 节重写为从零讲清 Cookie 的完整步骤（是什么、需要哪些字段、电脑与手机怎么取、注意事项）。
- 统一全仓库文档语气：去掉口语化与自证式表述，节奏参数与默认配置逐项核对。
- 新增 `CONTRIBUTING.md`、`.editorconfig`、`.gitattributes`、`requirements.txt` 和 GitHub Issue 模板。

### 界面
- 首次启动向导和 `[07] 更新 Cookie` 页的说明盒子各加一句 Cookie 的通俗解释。

### 构建与测试
- CI 测试矩阵改为 Python 3.10 / 3.12（Ubuntu、macOS）；Python 3.8 在 `ubuntu-latest` 上取不到预编译包，已从矩阵移除。
- 修复 `test_next_daily_reads_configured_center` 低概率越界：边界断言由 3σ 放宽到 6σ。
- 测试夹具里的 `_xfToken` 换成占位值。

## [2.1.0] - 2026-12-26

### 新增
- 在线时长挂机：默认一直在线（每 3–6 分钟一次心跳，轮流访问 `/`、`/whats-new/`、`/forums/water/`），也支持 `schedule` 模式按「几点上线、挂多久、休息多久、是否循环」上下线；守护进程接入，面板新增 `[06] 在线挂机`，命令行新增 `online [--beat]`。
- 配置全部写入 `config.json`：新增 `bank` `http` `human` `ui` `logging` `install` `online` 等分组，守护节奏、心跳间隔、日志阈值、镜像地址、语料池、路径均可修改；旧版顶层的 `auto_deposit` / `deposit_reserve` 在读取时自动迁移到 `bank`。
- `config` 子命令（打印带批注的当前配置，`--json` 输出脱敏 JSON）、`config.schema.json`（JSON Schema，带每项说明）与 `docs/配置说明.md`。
- 补齐全部函数与类的中文 docstring。

### 修复
- `daemon.daily_center` / `daemon.daily_sigma_ratio` 设为 `0` 时被当成默认值。
- `quiet_start` 与 `quiet_end` 相同被误判为全天静默；静默段支持跨午夜。

### 测试
- 单元测试由 19 项增加到 42 项：配置覆盖度、旧键迁移、示例与 schema 一致性、在线挂机计划与心跳调度等。

## [2.0.0] - 2026-12-26

### 新增
- 红包巡检：多关键词搜索、水区版块页轮转、最新回复列表三路发现，`openBonus` 表单领取，钱包差额判定。
- 官方水楼回帖：每日上限与最小间隔，随机语料。
- 后台守护进程：随机时段每日任务、随机巡检、夜间静默、日志轮转、WAF / 登录失效退避重试。
- 首次启动向导与偏好设置面板。
- 依赖自动安装与环境自检 `doctor`。
- 24 位色界面、渐变标题、动画与 44 列窄终端适配（盒子宽度自适应、按显示宽度截断）。
- 单元测试与 pty 界面测试。

## [1.0.0] - 2026-12-26

### 新增
- 每日签到、自动存银行、交互面板、`run` / `status` / `cookie` 命令。

[2.5.2]: https://github.com/Caesar1486/minebbs-auto/compare/v2.5.1...v2.5.2
[2.5.1]: https://github.com/Caesar1486/minebbs-auto/compare/v2.5.0...v2.5.1
[2.5.0]: https://github.com/Caesar1486/minebbs-auto/compare/v2.4.1...v2.5.0
[2.4.1]: https://github.com/Caesar1486/minebbs-auto/compare/v2.4.0...v2.4.1
[2.4.0]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.7...v2.4.0
[2.3.7]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.6...v2.3.7
[2.3.6]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.5...v2.3.6
[2.3.5]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.4...v2.3.5
[2.3.4]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.3...v2.3.4
[2.3.3]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.2...v2.3.3
[2.3.2]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.1...v2.3.2
[2.3.1]: https://github.com/Caesar1486/minebbs-auto/compare/v2.3.0...v2.3.1
[2.3.0]: https://github.com/Caesar1486/minebbs-auto/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/Caesar1486/minebbs-auto/compare/v2.1.1...v2.2.0
[2.1.1]: https://github.com/Caesar1486/minebbs-auto/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/Caesar1486/minebbs-auto/releases/tag/v2.1.0
[2.0.0]: https://github.com/Caesar1486/minebbs-auto/releases/tag/v2.0.0
[1.0.0]: https://github.com/Caesar1486/minebbs-auto/releases/tag/v1.0.0