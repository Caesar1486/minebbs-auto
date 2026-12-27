# 更新记录

格式参照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [2.6.18] - 2026-12-27

### 新增

- 红包巡检增加补充版块来源：`red_packet.extra_forums` 默认 `/forums/questions/`（你问我答）、`/employ/`（服主直聘）、`/servers/`（服务器宣传），版块内不按标题过滤，标题里没写红包的求助帖也会进入候选。
- 新增 `red_packet.extra_forums_pages_per_scan`（默认 1）与 `red_packet.extra_forums_total_pages`（默认 140）：普通巡检每轮翻 1 页并按版块轮转，全量巡检逐页翻到空页；状态记录 `extra_forum_index` 与 `extra_forum_cursors`。
- 新增 `section_threads()` 统一翻取 `/forums/<slug>/`、`/employ/`、`/servers/` 等版块路径，`forum_threads()` 改为调用它；发现进度回调增加补充版块说明。

### 变更

- 配置项从 115 项增至 118 项，`config.example.json`、`config.schema.json`、`docs/配置说明.md` 同步；README、`docs/使用说明.md`、`docs/方案与规范.md`、`docs/测试报告.md`、`CONTRIBUTING.md` 与本文件同步；代码批注与帮助文案同步补充版块行为。
- 本地 `config.json` 由 `load_config()` / `save_config()` 补齐新增默认项，保留原有 Cookie 与自定义关键词。

### 测试

- 新增 `tests/test_v2618.py`（6 项）：版本与文档同步、补充版块默认值与示例 / Schema 一致、旧配置加载补齐默认值、`section_threads` 路径与标题过滤、全量发现补充版块不按标题过滤且遇空页停止、普通模式按版块轮转与空页回到第 1 页、关闭 `forum_pages` 后不请求补充版块。
- 全量单测 278 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端，16 个测试文件）、11 套离线 PTY UI 测试、静态检查见测试报告第 33 节。

## [2.6.17] - 2026-12-27

### 新增

- 红包搜索关键词从 9 个扩到 24 个，标题过滤词从 6 个扩到 21 个：新增「回帖奖励、奖励、白嫖、白给、回馈、发福利、送福利、庆祝、抽奖、散财、送钱、发钱、白送、送钻石、发钻石」。仍保持旧默认值（v2.6.15 的 4/2 词或 v2.6.16 的 9/6 词）的配置自动迁移，用户自定义关键词原样保留。
- 新增 `red_claim_summary()` 与 `_claim_ts()`：`load_state()` 把 `red_claimed` 里只有 `time` 的旧记录补成 `ts`，`status` 输出「红包记录：今日 N 个 +X 金粒 · 近 7 天 N 个 +Y 金粒」，主菜单今日红包统计兼容 `time` 字段。
- 新增扫描进度回调 `on_progress`：`discover_red_threads()` 汇报关键词序号与候选数、每 20 页及末页水区历史页进度；`scan_red_packets()` 汇报发现阶段、检查候选序号与已领数量；`scan --all` 在终端旋转动画中显示当前阶段。

### 变更

- README 配置项计数从 113 修正为 115；`config.example.json`、`config.schema.json`、`docs/配置说明.md`、`docs/使用说明.md`、`docs/方案与规范.md`、`CONTRIBUTING.md` 与本报告同步；版本号升到 2.6.17，`install.sh` / `install.ps1` 回退标签同步。

### 测试

- 新增 `tests/test_v2617.py`（6 项）：版本与文档同步、红包默认 24/21 词与 4/2、9/6 旧默认迁移及自定义保留、`load_state` 旧 `time` 记录补 `ts`、`red_claim_summary` 今日/近 7 天与旧字段统计、发现阶段进度回调与回调异常容错、扫描阶段进度传递。
- 全量单测 272 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端，15 个测试文件）、11 套离线 PTY UI 测试、静态检查与真实站验证见测试报告第 32 节。
- 真实站红包补扫：18 个全文搜索词共 1,299 个候选，其中 657 个未检查；完成 625 个（剩余 32 个因 WAF 票据过期暂停），新领 13 个红包共 +249.07 金粒（含 72.90、120.45 两笔大额），当日累计 19 个 +304.86 金粒，钱包 125.72 金粒。

## [2.6.16] - 2026-12-27

### 新增

- 红包搜索关键词从 4 个扩到 9 个：保留「红包、发红包、抢红包、金粒红包」，新增「发金粒、送金粒、领金粒、金粒、福利」；版块与最新回复标题过滤词从 2 个扩到 6 个（新增金粒、发金粒、送金粒、领金粒）。实测通过新词补领到标题为「我回来啦{ 发金粒 }」的旧红包 +49.21 金粒。
- 新增 `red_packet.search_title_only`（默认 `true`）：`search_threads()` 在 POST `/search/search` 时附带 `c[title_only]=1`，只匹配标题，减少正文噪声并抓全标题带金粒字眼的旧帖；同时去掉搜索 POST 前的固定 `human_pause`，只保留 HTTP 客户端随机间隔。
- 全量巡检首页没有 `openBonus` 表单时，使用新增的 `thread_last_page_url()` 解析主题分页并补查末页，红包发在回复楼里的多页主题也能领到；普通模式不额外翻页。
- `migrate_config()` 增加红包配置迁移：仅当 `keywords`、`title_keywords`、`forum_total_pages` 仍等于旧默认值时升级到新默认值（9 词 / 6 词 / 125 页），用户自定义过的值保持不变。
- 新增零点前兜底签到：`signin.before_midnight`（默认 `true`）与 `signin.fallback_time`（默认 `23:10`）。守护启动时若当天还没签到记录，几秒内自动向首页确认并补签；每天到兜底时刻再核对一次，当天已签只记状态不重复提交；补签成功写入 `last_signin_date` 并在 `history.jsonl` 追加带 `catchup` 标记的记录；`status` 与 `daemon status` 显示兜底签到配置、下次核对时间与上次已签日期。状态新增 `last_signin_date`、`last_signin_ts`、`next_signin_check`。

### 变更

- `red_packet.forum_total_pages` 默认值由 40 调为 125，全量巡检覆盖水区全部历史页；普通巡检仍每轮翻 `forum_pages_per_scan`（默认 3）页并轮转。
- 配置项从 112 项增至 115 项，`config.example.json`、`config.schema.json`、`docs/配置说明.md` 同步；README、`docs/使用说明.md`、`docs/方案与规范.md`、`CONTRIBUTING.md` 与本报告同步；版本号升到 2.6.16，`install.sh` / `install.ps1` 回退标签同步。

### 测试

- 新增 `tests/test_v2616.py`（15 项）：版本与文档同步、红包默认值及 Schema、旧默认迁移与自定义保留、仅标题搜索参数、全量发现全部关键词使用仅标题检索、末页 URL 提取、全量巡检末页补查领取、末页无表单记已检查；签到兜底配置与 Schema、兜底时间计算、守护启动排期、补签成功记录、已签跳过、`run_daily` 写入签到状态与下次核对、文档同步。
- 全量单测 266 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端，14 个测试文件）、11 套离线 PTY UI 测试、`pyflakes`、`compileall`、`vermin -t=3.6-`、`sh -n install.sh` 通过。

## [2.6.15] - 2026-12-26

### 修复

- 修复红包搜索只取搜索结果第 1 页的问题：`search_threads()` 读取搜索页 `_xfToken` 后 POST `/search/search`，解析跳转的 `/search/<id>/`，并按页码顺序翻完后续分页，按 URL 去重；每页遇到雷池 WAF 仍抛出 `WafBlocked` 交给上层退避。
- 修复红包候选超过单轮上限后直接丢失的问题：`scan_red_packets()` 把新发现候选插到 `state["red_queue"]` 队首，旧队列保留继续消化，按 `max_threads_per_scan` 与 `scan_timeout_seconds` 分批处理，失败候选回队尾。`DEFAULT_STATE` 新增 `red_queue`，旧 `state.json` 载入时自动补齐。
- 修复同一帖子存在多个 `openBonus` 表单时只提交第一个的问题：新增 `find_bonus_forms()` 返回全部带 token 的表单并依次领取，`find_bonus_form()` 保留为返回首个的兼容入口。
- 修复最新回复与水区版块列表解析不兼容真实标题锚点的问题：新增 `parse_thread_links()`，优先匹配带 `data-tp-primary="on"`、允许嵌套标签的标题锚点，搜索页等无该属性的页面回退普通 `/threads/` 链接并过滤 `/page-N` 翻页链接。

### 变更

- `discover_red_threads()` 新增 `full` 参数：普通模式仍每轮轮换一个搜索关键词，但翻完该关键词的全部搜索页；`full=True` 遍历全部关键词的全部分页与水区 `1..forum_total_pages`（默认 40 页），不移动 `search_cursor` / `forum_cursor`。`search_threads()` 单关键词最多翻 20 页。
- `scan_red_packets()` 新增 `full` 参数：`full=True` 时跳过所有已检查过的帖子，不限帖数与重新检查间隔，收工后队列剩余的候选留待下轮。`cmd_scan` 与 `scan` 子命令新增 `--all`，对应帮助文案「全量巡检：遍历全部关键词搜索页和水区历史页，只处理未检查过的主题，不限帖数与时间」；巡检结果新增 `queued`，命令行输出提示队列剩余候选。
- 移除红包巡检外层多余的 `human_pause`，翻页只保留 HTTP 客户端内置的 `http.pace_min`–`http.pace_max` 间隔；领取单个红包前仍有 1.2–3.8 秒停顿。

### 测试

- 新增 `tests/test_v2615.py`（9 项）：版本与文档同步、`find_bonus_forms` 多表单、`parse_thread_links` 嵌套标签与关键词过滤、`search_threads` 多页与去重、后续页 WAF 抛出、`discover_red_threads(full=True)` 全关键词全历史页且不动游标、`red_queue` 跨轮续扫、`full` 跳过已检查且忽略上限、同帖多表单依次领取。
- 调整 `tests/test_parsers.py` 两处 `discover_red_threads` mock 接受 `full` 参数、`tests/test_v2611.py` 默认状态字段加入 `red_queue`。
- 全量单测 251 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端，13 个测试文件）、11 套离线 PTY UI 测试、`pyflakes`、`compileall`、`vermin -t=3.6-`、`sh -n install.sh` 通过。

### 说明

- 版本号升到 2.6.15，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。

## [2.6.14] - 2026-12-26

### 修复

- 修复 `/members/?key=xxx` 真实榜单成员页解析不到成员的问题：`parse_member_list()` 现兼容 `<ol class="block-body">` 与 `<li class="block-row ...">`，按 block-row 起点切片避免被嵌套 `<li>` 截断，并支持 `/members/yyt.1/` 这类带 slug 的用户链接；按 `m` 查排名也能正确翻页。
- 修复排行数值显示过长被截成 `1186826.64439…` 的问题：新增 `format_rank_value()`，纯数字按千位分隔并最多保留两位小数，整数与带单位文本（`12,000 金粒`）以及时间（`2379:48`）保持原样；我的排名数值同步格式化。

### 新增

- 排行页新增完整排名列表：`fetch_rank_rows()` 请求 `/members/?key=xxx`，按榜缓存在 `meta["rank_rows"]`，每榜首次进入拉一次，切回不重复请求；若支持翻页的榜单则附带 `has_next`，当前真实页面单页返回 20 名。失败（非 WAF）时回退到榜单首页块前 5 名，不阻断页面渲染。
- 排行页交互调整：数字选榜 + `Enter` 换榜并重置到第 1 名；`↑` `↓`（以及 `j` `k`）改为在当前榜完整排名中滑动，窗口固定显示 5 行并跟随选中行，选中行金底高亮，上下边界提示「已经是第一名 / 最后一名」；标题与榜单列表等说明行不再被默认金底高亮。框标题显示窗口区间（如 `排行榜 · 6-10/20`）。
- 如果当前账号出现在完整排名列表中，进入页面即直接显示「我的排名：第 N 名」；不在列表里仍按 `m` 翻页查询。
- 排行页底部提示更新为「←→ 切页 · 数字选榜+回车 · ↑↓ 看排名 · m 查我 · r 刷新 · q 返回」，窄屏为「←→切页 · 数字+回车 · ↑↓看排名 · q返回」。

### 测试

- 新增 `tests/test_v2614.py`（5 项）：版本与文档同步、`format_rank_value`、真实 block-body 成员列表解析、`fetch_rank_rows` 名次补全与 WAF 抛出、排行滚动代码契约。
- 新增 `tests/ui_v2614_test.py`（5 组）：初始 1-5/12 窗口与长小数格式、单步 `↓` 高亮第 2 名不换榜、连续 `↓` 7 次窗口滚到 6-10/12、上下边界停住、数字 2 + `Enter` 换榜重置位置并切回读缓存。
- 调整 `tests/ui_v2612_test.py`（换榜改用数字 3 + `Enter`）、`tests/ui_v2613_test.py`（`↑↓` 改为滚动排名并清待选）、`tests/ui_account_center_test.py` 动作键序列。
- 全量单测 242 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端，12 个测试文件）、11 套离线 PTY UI 测试、`pyflakes`、`compileall`、`vermin -t=3.6-`、`sh -n install.sh` 通过。

### 说明

- 版本号升到 2.6.14，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。

## [2.6.13] - 2026-12-26

### 新增

- 排行页显示带序号的榜单列表（最多前 9 个）：当前榜标 `● 当前`，所选待看榜标 `→ 回车查看`，超过 9 个时提示其余榜单用 `↑↓` 切换。
- 排行页支持「数字选榜 + `Enter` 查看」：按数字进入待选状态并提示「已选第 N 个：榜名，按回车查看」，不会切走分页或立刻换榜；`Enter` 按缓存切换并显示「已切到：榜名」，不发网络请求。无待选时 `Enter` 仍返回主菜单；无效序号只提示；`↑↓` 立即换榜并清除待选；切页、`r` 刷新与回车提交后也会清除待选。
- 排行页提示同步改为「←→ 切页 · 数字选榜+回车 · ↑↓ 换榜 · m 查我 · r 刷新 · q 返回」，窄屏精简版为「←→切页 · 数字+回车换榜 · m查我 · q返回」；榜单头精简为「榜单 x/y · 榜名（数字+回车换榜）」。

### 测试

- 新增 `tests/test_v2613.py`（3 项）：版本与文档同步、排行页序号选榜代码契约、待选状态清理点。
- 新增 `tests/ui_v2613_test.py`（5 组）：序号榜单列表、数字待选不切页不换榜、数字 + 回车读缓存换榜、无效序号提示与无待选回车返回主菜单、`↑↓` 立即换榜并清待选。
- 调整 `tests/ui_account_center_test.py` 动作键测试：从排行页切回总览改用 `Home`（排行页数字改为选榜）。
- 全量单测 237 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端，11 个测试文件）、10 套离线 PTY UI 测试、`pyflakes`、`compileall`、`vermin -t=3.6-`、`sh -n install.sh` 通过。

### 说明

- 版本号升到 2.6.13，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。

## [2.6.12] - 2026-12-26

### 修复

- 修复界面刷新或网络请求期间按方向键被终端回显成控制字符的问题：`App.loop()` 与 `action_overview()` 全程保持终端 raw 模式，输入侧关闭回显与行缓冲，输出侧保留原 `OPOST/ONLCR` 设置，整帧与普通输出换行不会错位；`read_line()` 在交互中读取整行前临时恢复行缓冲，结束或异常后重新进入 raw。
- 修复慢速终端分段发送方向键时被当成 Esc 的问题：`read_key()` 的 ESC 后续等待由 0.25 秒提高到 0.45 秒；外层已处于 raw 模式时不再重复切换终端属性。

### 新增

- 账户中心 `↑↓` 逐行选择与自动滚动：内容区按完整分区展开，普通文字行可作为选中项，整行金底高亮；超出可视行数时按选中位置自动滚动，底部提示显示当前行区间。社区页列出全部解析出的提醒、私信与资源（最多 20 条）。VIP 多套餐页 `↑↓` 仍切套餐，排行页 `↑↓` 仍换榜；总览、账本、社区、单套餐 VIP、商店页 `↑↓` 用于选择滚动。
- 排行页新增 `m` 查询我的排名：首次进入只请求榜单首页 1 次，前 5 名有自己时直接显示名次；未进前 5 时提示「按 m 查我的排名」，按 `m` 才顺序翻成员列表页。换榜读取缓存的榜单字典，不再重复请求首页；`r` 刷新时重新拉首页并清空手动查询缓存。
- 总览页复用主面板刚拉取的数据：`ui.live_refresh_seconds` 内的 `snap / bank / vip / profile` 直接复用，只补一次流水请求；进入账户中心或按 `r` 时重新拉取首页、银行、VIP 与资料。

### 测试

- 新增 `tests/test_v2612.py`（6 项）：版本号、`raw_terminal` 嵌套与异常恢复、`read_line` 暂停和恢复 raw、排行榜缓存不发请求、前 5 名命中不发请求、按需翻页只请求成员列表。
- 新增 `tests/ui_v2612_test.py`（5 组）：社区 20 个资源 `↑↓` 滚动到末尾、换榜零请求、`m` 查排名、总览缓存复用与 `r` 强制刷新、加载忙时方向键无回显且按顺序消费、0.30 秒分段慢速方向键识别。
- 全量单测 234 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端）、9 套离线 PTY UI 测试、`pyflakes`、`compileall`、`vermin -t=3.6-`、`sh -n install.sh` 通过。

### 说明

- 版本号升到 2.6.12，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。

## [2.6.11] - 2026-12-26

### 变更

- 删除未引用的代码：`GREY`、`bold()`、`count_up()`、`UPDATE_MIRROR`。
- `DEFAULT_STATE` 补齐运行中读写的字段：`search_cursor`、`forum_cursor`、`vip_auto_last_date`、`vip_last_renew`、`shop_attempts`、`transfer_today`；`load_state()` 改为与 `DEFAULT_STATE` 递归合并：旧状态文件缺少的顶层和嵌套字段补上默认值，已有字段与额外字段保留。
- 清理主程序、README、使用说明与方案规范中的口语、宣传性表述及过时符号名（`count_up`、`parse_dm_list`、`parse_rank`、`parse_ledger`、`parse_report`、`build_ledger`、`build_report`、`transfer_auto`）。
- 文档与安装脚本内的版本引用统一更新到 `2.6.11` / `v2.6.11`。

### 测试

- 新增 `tests/test_v2611.py`：版本号与安装脚本回退标签一致、`load_state()` 为旧状态补齐默认字段、配置项计数 112 且示例 / 默认值一致、已删除符号不再出现、文档版本引用同步。
- 全量单测 228 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端）、9 套 PTY UI 测试、`pyflakes`、`py_compile`、`vermin -t=3.6-`、`sh -n install.sh` 均通过。

### 说明

- 版本号升到 2.6.11，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。
- 本版本只清理代码与文档，不改变运行行为。

## [2.6.10] - 2026-12-26

### 新增

- 账户中心商店页支持翻页：每页显示 10 个商品，`n` 下一页、`p` 上一页（循环），页头显示当前页码，盒内显示「第 X-Y 个 / 共 N 个」；商品数量变化后越界页码自动夹回最后一页。
- 商店页新增 `v` 查看商品详情：输入商品 ID（支持 `17` 或 `#17`），只读预检并显示名称、价格、库存与最多可买件数、可购买用户组、限购、钱包余额和可购买状态；再次按 `v` 留空关闭详情。详情只读取商品页，不发 POST。
- 手动操作历史：`shop buy --yes`、`vip --renew --yes`、`transfer --yes`、`withdraw --yes`（包括面板上的买入、续费、取款）无论成功失败都会向 `history.jsonl` 追加 `kind="manual"` 记录，包含 `action`、`ok`、`summary`、金额 / 币种、失败原因等字段；`--dry-run` 和只读预览不写记录。
- `report` 分开统计每日流程与手动操作：手动买商品 / VIP 续费 / 转账按币种汇总成功金额，取款显示成功次数与合计金额，失败次数单独显示；JSON 输出新增 `manual` 汇总字段。`history` 文本输出标出「手动 买商品 / VIP 续费 / 转账 / 取款」、成功或失败标记与失败原因。

### 测试

- 新增 `tests/test_v2610.py`（8 项）：手动记录辅助函数字段与摘要、四条命令行写操作的记录与 `--dry-run` 不写记录、`report` 每日 / 手动分开统计与按币种汇总、`history` 手动记录展示。
- 新增 `tests/ui_v2610_test.py`（5 组）：12 件商品 `n` / `p` 翻页、`v` 查看详情全部字段、留空关闭详情、面板 `b` 买入后写入手动历史。
- 全量单测 221 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端）、8 套 PTY UI 测试、`pyflakes`、`py_compile`、`vermin -t=3.6-`、`sh -n install.sh` 均通过。

### 说明

- 版本号升到 2.6.10，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。

## [2.6.9] - 2026-12-26

### 新增

- `do_buy_item()` 增加库存预检：解析详情页库存文本（`10 / 10`、`库存 9 / 10`、`5`、`不限` 等）为 `_shop_stock_limit()`，购买数量超过当前可买数量时直接返回「库存不足：当前可买 X 件，想买 Y 件」，不打开购买页、不发 POST；返回字典新增 `stock`、`stock_limit`、`stock_ok` 字段。
- 账户中心商店页 `b` 与 `shop buy` 预览识别 `stock_ok=False` 并显示库存不足原因；`shop buy` 预览额外显示详情页库存文本。
- `doctor` 自检扩展为 `doctor_report()`：检查 `config.json` / `state.json` 是否可解析及 POSIX 权限是否 600、`daemon.pid` 是否残留（仅提示，下次启动自动覆盖）、`state.json` 上次错误与 `daemon.log` 最近异常线索；损坏的 `config.json` 在回退默认配置前备份为 `config.json.bak`（权限 600）。
- 新增 `doctor --online`：发一次只读首页请求，区分登录有效、WAF 拦截（HTTP 468 / 安全验证页）、Cookie 失效与普通网络错误。
- 新增 `tests/test_v269.py`（17 项）与 `tests/ui_v269_test.py`（1 组），覆盖库存文本解析、非法数量零请求、库存不足 / 充足 / 不限库存分支、CLI 库存提示，以及 doctor 的配置损坏备份、权限、状态损坏、残留 PID、上次错误、日志线索与 `--online` 四种结果。

### 修复

- 修复 `do_buy_item()` 把非法 `quantity` 静默改成 1 的问题：0、负数、小数、布尔值、空串与非数字文本现在直接返回「购买数量要是大于等于 1 的整数」，不发出任何请求；纯数字字符串与整数值继续兼容。
- 修复 `config.json` 损坏时仅打印提示、`doctor` 仍判定「可以跑了」的问题；现在 doctor 判定失败并保留 `.bak`，避免损坏配置被后续保存覆盖后无现场可查。

### 说明

- 版本号升到 2.6.9，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。
- 全量单测 213 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端）、7 套 PTY UI 测试、`pyflakes`、`py_compile`、`vermin -t=3.6-`、`sh -n install.sh` 均通过。

## [2.6.8] - 2026-12-26

### 新增

- 账户中心商店页 `b` 买入支持数量语法：`17`（1 件）、`17x2`、`17*2`、`17×2` 或 `17 2`（2 件），由 `parse_shop_buy_input()` 统一解析；确认框按数量显示总价、权限组警告与限购提示，提交时把数量传给 `do_buy_item()`，加购与付款台都按该数量结算。
- 商店页新增 `x` 清空购物车：购物车为空时直接提示；非空时先确认件数，确认后调用 `remove_cart_items()` 删除全部行并刷新商店页，取消时不发请求。
- `shop buy <id> --quantity N` 的预览输出补上「仅限某权限组购买」与「限购」提示，和面板确认框保持一致。

### 修复

- 修复 `shop buy --quantity` 传入 0、负数或非数字时被静默改成 1 的问题；现在直接输出错误并以退出码 1 结束，不请求详情页，也不会误买。

### 测试

- 新增 `tests/test_v268.py`（4 项）：购买输入解析、权限组与限购预览提示、非法数量在联网前拦截。
- 新增 `tests/ui_v268_test.py`（2 组）：面板 `b` 输入 `17x2` 走完真实购买闭环（确认框总价 200.00 金粒、付款台数量字段为 2、背包显示 x2、余额 500 → 300）；面板 `x` 清空购物车并验证提交的 `cart_key` 与模拟站点状态。
- 既有 `tests/ui_account_center_test.py`、`tests/ui_v265_test.py` 的购买桩函数补上 `quantity` 参数，适配新调用签名。
- 全量单测 196 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端）、6 套 PTY UI 测试、`pyflakes`、`py_compile`、`vermin -t=3.6-`、`sh -n install.sh` 均通过。

### 说明

- 版本号升到 2.6.8，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。

## [2.6.7] - 2026-12-26

### 文档

- 补全工具商店相关函数的注释与文档字符串：`parse_inventory()`、`parse_shop_checkout()`、`_purchase_form_info()`、`_shop_wallet()`、`_form_block_html()`、`_xf_response_success()`、`_xf_response_error()`、`remove_cart_items()`、`_inventory_quantity()`、`do_buy_item()`、`_buy_via_cart()` 补齐参数、返回值、字段格式、解析顺序与关键分支说明；`_norm_title()` 等原先缺少说明的小函数也补充用途。
- 账户中心 `_load_shop()`、`sections_shop()`、面板 `b` 购买分支和 `cmd_shop()` 补充数据来源、子命令行为、退出码与确认流程说明。
- `tests/test_v266.py` 补充测试类分组说明，修正个别口语化描述。
- 注释统一为平实技术表述，去掉口语化措辞；只修改注释与文档字符串，不改变程序逻辑。

### 说明

- 版本号升到 2.6.7，`install.sh` / `install.ps1` 回退标签与文档示例同步更新；配置项不变（112 项）。
- 全量单测 192 项（`requests` 与 `MINEBBS_HTTP=urllib` 双后端）、5 套 PTY UI 测试、`pyflakes`、`py_compile`、`vermin -t=3.6-`、`sh -n install.sh` 均通过。

## [2.6.6] - 2026-12-26

### 修复

- 修复工具商店购买流程与真实站点不一致的问题：真实站点的 `/tool-shop/<id>/purchase` 页面按钮是「加入购物车」，POST 后只会把商品放进购物车，并不会直接扣款发货。`do_buy_item()` 现在按真实流程走：详情页核对价格 / 用户组 / 限购 / 钱包 → `POST /tool-shop/<id>/purchase` 加购 → 读取 `/tool-shop/checkout` 确认目标商品出现 → 只勾选目标商品向 `/tool-shop/checkout/update` 提交 `_xfToken`、`cart_keys[]`、`quantity[<key>]`、`purchase=""` → 再读付款台、背包与详情页钱包核验结果。旧版按钮为「购买 / 确认」的直接购买模板继续兼容。
- 修复背包解析只扫全页链接、无法区分条目的问题：`parse_inventory()` 识别空背包提示「没有要显示的项目」，优先按表格行 / `dataList-row` / `<li>` 行解析 `/tool-shop/<id>/` 标题链接、数量（「数量 / 剩余 / 次数」、`xN`）与到期时间，无行结构时退回旧扫描。
- 购买失败时自动清理本次新加购的商品（`delete=1`），不把失败商品留在购物车；如果目标商品本来就在购物车里，不重复加购、失败时也不误删。
- 购买页识别「已达限额 / 已售罄 / 已下架 / 库存不足」等拦截文案并直接返回，不再把限额提示当成可购买；数量按单价乘总价先查余额，余额不足在打开购买页和提交前直接拦下并显示差额。

### 新增

- 付款台解析 `parse_shop_checkout()`：解析购物车行（key、商品 ID、标题、规格、数量、金额、币种）、总金额、钱包与 `_xfToken`；新增 `shop cart` 查看购物车、`shop clear [--yes]` 清空购物车，`shop buy <id> [--quantity N]` 支持购买数量。
- 购买结果返回字段补齐 `quantity / cost / cart_added / delivered / charged / wallet_after / inventory_item / flow`；成功时优先显示「购买成功，已到背包：<名字> ×N」，若已扣款或付款台已清空但背包暂未刷新，会提示稍后查看背包。
- 账户中心商店页读取付款台并显示「购物车：N 件 · 金额」；`b` 购买确认文案改为「将加入购物车并结算，钱会直接扣，买错不退」，仍先预检再确认。
- 新增 `tests/test_v266.py`（17 项）与 `tests/ui_v266_test.py`（2 组），覆盖真实付款台样本解析、加购结算闭环、数量 2、余额不足零提交、限额拦截、失败清理、已在购物车不重复加购、加购 JSON 错误、扣款但背包延迟、空提示响应靠背包 + 钱包确认、CLI `cart` / `clear` / `--quantity` 和面板 `b` 完整闭环。

### 说明

- 2026-12-26 只读核对真实站点：购买页按钮为「加入购物车」，付款台结算表单 action 为 `/tool-shop/checkout/update`，字段 `_xfToken`、`cart_keys[]`（真实值示例 `136214-9-0`）、`quantity[<key>]`，按钮 `name="purchase"` 才是最终购买，`name="delete" value="1"` 删除所选；背包空状态为「没有要显示的项目」。
- 在真实账号上验证过「加入购物车 → 付款台出现 → 删除所选 → 购物车为空」，未提交真实 `purchase`，没有产生扣费或订单；当前账号余额 197 金粒 / 0 钻石 / 15 紫水晶，且没有同时满足余额和权限组的商品，因此真实最终扣款与到背包仍待有可购商品后验证。
- 2026-12-26 真实站点交互中，headless Chromium 页面内 JS AJAX 提交会触发 468 安全验证；在刷新后的页面移除表单 `data-xf-init` 并以原生 `HTMLFormElement.prototype.submit` 普通提交可通过验证。程序内仍使用普通 HTTP 表单提交，不依赖该浏览器操作。
- 版本号升到 2.6.6，`install.sh` / `install.ps1` 内置回退标签与文档示例同步更新；配置项不变（仍为 112 项）。

### 测试

- 单元测试 192 项（`test_parsers.py` 82 + `test_v26.py` 57 + `test_v264.py` 24 + `test_v265.py` 12 + `test_v266.py` 17），`requests` 与 `MINEBBS_HTTP=urllib` 双后端通过；`ui_account_center_test.py`、`ui_v264_test.py`、`ui_v265_test.py`、`ui_v266_test.py`、`ui_stability_test.py` 通过。
- `pyflakes`、`py_compile`、`vermin -t=3.6-`（最低 3.6）通过。

## [2.6.5] - 2026-12-26

### 修复

- VIP 有效期内页面只显示「已购买升级资格」时，补齐官方公告里的其他档位：`兑换月度会员 1000 金粒/月`、`兑换半年会员 5000 金粒/半年`、`兑换年度会员 10000 金粒/年`（来源：MineBBS 官方公告《增加半年、年度VIP套餐》 https://www.minebbs.com/threads/vip.6170/ ，月度价另见《MineBBSのVIP会员正式推出》 https://www.minebbs.com/threads/minebbs-vip.3703/ ）。公告注明「需等现有套餐过期后才能兑换新套餐」，所以当前会员有效期内页面不渲染其他档位；补齐项带 `catalog=True`、`source="official_announcement"`，只显示「公告价」参考价和提示，不生成购买入口，也不会在有效期内自动换档或提交续费。
- VIP 页面到期并给出真实可购套餐后，按套餐名合并覆盖公告参考目录，采用页面上的最新价格与真实购买入口，`catalog` 清除；`↑↓` 可先把半年/年度存为 `vip.preferred_plan`，有效期内按 `n` 直接提示「有效期内无购买入口，到期后才可兑换」，不询问、不提交。
- 工具商店购买增加详情页前置检查：`parse_shop_item_detail()` 解析「可购买用户组」「限购」「库存」、购买须知与钱包三币种余额；余额不足时 `do_buy_item()` 在打开购买页和提交表单前直接返回「余额不足：需要 X，当前只有 Y（差 Z）」。余额足够但道具限用户组时，面板 `b` 的确认框会带上「仅限某用户组购买」警告；`shop buy <id>` 预览同样显示权限组提示。
- 购买响应解析补齐 XenForo JSON：`_xf_response_error()` 同时识别 HTML `blockMessage--error` 与 JSON `error` / `errors` / 非 ok 的 `message`，失败时显示站点原始原因，不再只给笼统的「可能余额不足或站点限制」；JSON `{"status":"ok"}` 视作成功信号，背包页未及时刷新时仍正确判定成功。

### 新增

- 新增 `tests/test_v265.py`（12 项）：VIP 有效期内三档补齐、名称/价格/入口安全边界、到期页面合并覆盖、已有多档不注入目录、目录项无入口续费跳过；`parse_shop_item_detail()`、余额不足零提交、权限组提示、JSON 错误/成功与背包确认。
- 新增 `tests/ui_v265_test.py`（4 组）：VIP 三档补齐与 `↑↓` 保存偏好、有效期内 `n` 拦截、商店余额不足前置拦截、权限组警告与取消后不提交。
- 面板文案：多套餐价格标签缩短为「套餐价」；公告参考价提示拆成两行，适配手机窄终端。

### 说明

- 此前 v2.6.4 只看到当前登录态 `/account/upgrades` 的「已购买升级资格」区块就判断只有月卡，这个判断不完整：该区块在有效期内隐藏其他档位，官方公告实际列出月度 / 半年 / 年度三档。程序不编造页面之外的可购入口，公告价仅作参考展示，到期后以真实兑换页为准。
- 2026-12-26 核对真实道具详情页：`#17 金粒顶贴卡` 100 金粒、`#18 紫晶顶贴卡` 1 紫水晶、`#20 万能顶贴卡` 3 紫水晶、`#21 钻石置顶卡` 2 钻石均限「服务器宣传权限组」；`#23 自动签到卡` 限「管理员」；`#9 主题高亮卡（蓝）` 等 500 金粒档为「无限制」。当前账号余额 197 金粒 / 0 钻石 / 15 紫水晶，暂时没有同时满足余额与权限的可购商品，这是购买失败的实际原因。
- 版本号升到 2.6.5，`install.sh` / `install.ps1` 内置回退标签与文档示例同步更新；配置项不变（仍为 112 项）。

### 测试

- 单元测试 175 项（`test_parsers.py` 82 + `test_v26.py` 57 + `test_v264.py` 24 + `test_v265.py` 12）；`ui_account_center_test.py`、`ui_v264_test.py`、`ui_v265_test.py`、`ui_stability_test.py` 通过。
- 真实 `/account/upgrades` 登录态样本解析输出：`兑换月度会员 1000 金粒 / 月`、`兑换半年会员 5000 金粒 / 半年（公告价）`、`兑换年度会员 10000 金粒 / 年（公告价）`。

## [2.6.4] - 2026-12-26

### 修复

- 重写 `read_key()` 的方向键解析：支持 CSI 与 SS3 的 `↑ ↓ ← →`、带修饰参数的序列（如 `ESC [ 1;5 C`）、`Home` / `End` / `PgUp` / `PgDn`、`Tab` / `Shift-Tab`；ESC 后等待 0.25 秒再判定单独 Esc，慢速远程终端不再把方向键误判成退出；未知转义序列一次消费完，不把残留字节留给下一个菜单；UTF-8 字符按完整多字节读取。
- 修复 `read_key()` 每次调用 `tty.setraw()` 默认使用 `TCSAFLUSH` 清空输入队列、导致连续按键被吞的问题，改用 `TCSADRAIN` 保留两次读取之间已按下的键。Windows 扫描码补齐左右方向键、Home / End / PgUp / PgDn。
- 账户中心切页补齐 `h` / `l`、`Tab` / `Shift-Tab`、`PgUp` / `PgDn`、`Home` / `End`，与文档说明一致；`←` `→` 与 `1-6` 保持原样。
- 修复工具商店商品名称为空：标题解析跳过商品前面的头像图片链接，优先取 `structItem-title` 里带 `data-tp-primary` 的标题链接；售罄 / 下架商品的 `已售罄` 标签与 `available=False` 正确解析，商店页和 `shop list` 不再显示 `价格未知`；`b` 买商品直接拦截售罄、下架、不存在或没有价格的商品。
- 修复商品详情页价格读不到：真实页面购买按钮文字只有「兑换」，价格在「价格信息」的 `pairs--price` 行；`do_buy_item` 改为读取该行并保留旧按钮文字兜底，同时在没有购买链接时拒绝提交购买。
- VIP 解析支持页面上的全部套餐：逐项解析名称、价格、币种、周期、升级 ID、购买入口与到期时间；同名或同升级 ID 的已购 / 可购项合并，续费价采用可购区的最新价格；已到期页面不会再出现同一个套餐重复两行、续费价仍显示旧价的问题。

### 新增

- 账户中心 VIP 页展示页面解析出的所有套餐；多套餐时 `↑` `↓` 切换并保存 `vip.preferred_plan`，`n` 按所选套餐续费，自动续费也按所选套餐计算余额并提交表单。
- 配置项 `vip.preferred_plan`（默认空）：可填套餐名或升级 ID；留空时优先当前套餐，当前套餐有效但页面没有续费入口时不会擅自换购其他档位，已到期或没有当前套餐时选最便宜的可购套餐。
- `vip --plan <套餐名|升级ID>` 指定续费套餐；`vip --json` 输出里包含完整 `options` 列表；`pick_vip_option()` 提供统一的选择与安全规则。
- 新增 `tests/test_v264.py`（24 项）：真实 PTY 键盘字节流、慢速 ESC、连续按键、Windows 扫描码映射、商店标题与售罄解析、VIP 多套餐与合并、指定套餐续费、详情页价格与售罄拦截。
- 新增 `tests/ui_v264_test.py`（4 组）：不经 mock 的真实方向键 PTY 账户中心切页、商店名称与售罄界面、VIP 多套餐与 `↑↓` 切换、售罄商品购买拦截。

### 说明

- 2026-12-26 抓取的真实 `/account/upgrades` 页面（当前账号有效期内）只提供一个 `兑换月度会员 · 1000 金粒/月` 套餐，没有其他价格档位；程序按页面实际内容解析，不内置或编造价格。站点以后增加季卡、年卡等档位时，VIP 页会直接列出并支持选择。
- 版本号升到 2.6.4，`install.sh` / `install.ps1` 内置回退标签与文档示例同步更新。

### 测试

- 单元测试 163 项（`test_parsers.py` 82 + `test_v26.py` 57 + `test_v264.py` 24）连续 10 轮通过（累计 1630 项，失败 0）；`requests` 与 `urllib` 后端各 163 项通过。
- `ui_account_center_test.py`、`ui_v264_test.py`、`ui_stability_test.py` 通过；`pyflakes`、`py_compile`、`vermin -t=3.6-`、`sh -n install.sh`、`install.ps1` 检查通过。

## [2.6.3] - 2026-12-26

### 修复

- `install.sh` 下载顺序改为优先 jsDelivr 精确版本节点（fastly → testingcf → gcore → cdn），全部失败再回退 GitHub Release 与 raw；GitHub 单次请求最长 8 秒。移动网络访问 GitHub 超时时不再让进度条长时间停在 0B。
- 修复 `install.sh` 记录已成功镜像节点时，循环变量与进度条宽度变量同名导致后续文件请求地址变成数字的问题。
- `install.ps1` 同步改为优先 jsDelivr 镜像，再回退 GitHub。
- 版本号升到 2.6.3，安装脚本内置回退版本与文档示例同步更新；v2.6.2 的跨平台剪贴板、Windows 计划任务自启与元数据滞后处理全部保留。

### 测试

- 本地 pty 实跑安装脚本约 9 秒完成：依次显示 `正在连接…`、百分比进度条与 `已下载完`，GitHub 请求 0 次，下载到 v2.6.3。
- 单元测试 139 项连续 10 轮通过（累计 1390 项，失败 0）；`requests` 与 `urllib` 双后端各 139 项通过。

## [2.6.2] - 2026-12-26

### 新增

- **跨平台剪贴板读取**：Cookie 输入留空回车时，Windows 用 PowerShell `Get-Clipboard`，macOS 用 `pbpaste`，Linux 依次尝试 Termux `termux-clipboard-get`、Wayland `wl-paste`、X11 `xclip` / `xsel`；某个工具失败会自动换下一个。读取结果限制在 20000 字符以内。
- **Windows 开机自启**：`autostart enable|disable|status` 在 Windows 上通过 `schtasks` 创建、删除、查询登录任务 `MineBBS-Auto`，执行 `pythonw.exe minebbs_auto.py daemon run`；`schtasks` 不可用或执行失败时输出任务计划程序手动配置步骤。
- **其他平台提示**：FreeBSD / OpenBSD 的 `autostart` 输出把 `daemon start` 加入启动脚本或 cron `@reboot` 的命令，不再混用 Windows 的 `pythonw.exe` 提示。
- README 与使用说明的运行环境表补齐 Windows / Linux / macOS / Termux 的剪贴板与开机自启说明，Pydroid 3 的一次性命令列表补到 v2.6 的完整 CLI 子命令。

### 修复

- `install.sh` 在 curl / wget 请求失败后仍会继续运行 Python 兜底，导致不可达的 GitHub 地址叠加 `curl 45s + Python 20s` 超时；现在系统有 curl 或 wget 时不再进入 Python 兜底，单次连接超时降到 4–5 秒，并在获取文件大小阶段显示 `正在连接…` 旋转提示。GitHub Release 与 raw 都失败后，后续文件直接走 jsDelivr 镜像，不再为每个文件重复等待。
- `install.ps1` 同样优先 jsDelivr 镜像（fastly → testingcf → gcore → cdn），全部失败再试 GitHub；下载前打印当前文件名。
- `install.sh` / `install.ps1` 解析镜像版本时，取 jsDelivr 元数据与脚本内置当前版本中的较高者，避免新版本发布初期元数据未刷新时装回旧版。

### 测试

- 新增 `TestPlatformParity` 4 项：Windows / macOS / Linux 剪贴板命令探测、读取失败回退、五个平台的开机自启类型判定、Windows 计划任务命令与创建参数。
- 单元测试 139 项连续 10 轮通过（累计 1390 项，失败 0）；`requests` 与 `urllib` 双后端各 139 项通过。

## [2.6.1] - 2026-12-26

### 修复

- jsDelivr 的 `@2` 浮动标签在 cdn / gcore / fastly / testingcf 四个节点上缓存版本不一致：v2.6.0 发布后 cdn 已更新，其余三个节点仍返回 2.5.x。`update` 现在先读取 jsDelivr 元数据解析最新版本，再按精确标签 `@vX.Y.Z` 依次校验四个节点；`@2` 仅作为元数据不可达时的兜底。
- `install.sh` / `install.ps1` 的镜像兜底同步改为解析精确版本标签；元数据请求失败时回退到当前版本标签。使用精确标签时四个节点返回同一份文件。
- 更新 README 中的安装镜像示例，改用带版本标签的 jsDelivr 地址，避免节点对 `@2` 的缓存差异。

### 文档

- 重写 README、使用说明、配置说明、方案与规范、参与开发中的口语化、夸张或反复强调的表述，统一为平实、直接的技术文档语气。
- 安装与更新说明补充 jsDelivr 精确版本解析流程；测试报告与测试计数同步到 135 项。

### 测试

- 新增 `test_jsdelivr_latest_tag_uses_exact_version_not_stale_float_tag`：覆盖元数据版本解析、精确版本候选排序，以及 `@2` 缓存旧版时仍能更新到新版。
- 单元测试 135 项连续 10 轮通过（累计 1350 项，失败 0）。

## [2.6.0] - 2026-12-26

### 新增

- **账户中心 6 分页看板**：主菜单 `[04]` 改为账户中心，分「总览 / 账本 / VIP / 社区 / 排行 / 商店」六页；`←` `→` / `h` `l` / `Tab` 切页，`r` 刷新，`q` 返回；总览补充 VIP、社区未读与守护状态，小终端（40×24）下框线不超宽。
- **VIP 与自动续费**：`vip` 子命令查看状态、开关自动续费、手动续费（`--dry-run` / `--yes`）；`vip.auto_renew` 开启后在面板启动、一键执行和每日流程开头先检查是否到期，再按余额与保留线自动续费；同一天最多自动续一次，WAF / 异常不写当天完成标记。新增 `vip` 配置分组。
- **积分账本与资源销售统计**：`ledger` 翻多页流水按事件汇总，统计资源出售收入与占比，`--csv` 导出到 `exports/`；新增 `ledger` 配置分组。
- **社区动态**：抓取未读提醒、最近私信、我的资源与多维度排行榜；`community`、`rank`、`report`（周报，支持 `--offline` 和 `--save`）子命令；新增 `community` 配置分组。
- **银行取款**：`withdraw <金额>` / `--all` / `--dry-run` / `--yes`，表单字段自动识别；新增 `bank.withdraw_path`。
- **工具商店与自动顶贴 / 高亮**：解析商品列表、背包与购买按钮；`shop list|inventory|buy <id>`；开启 `shop.auto_bump` / `shop.auto_highlight` 后按主题每天尝试一次，顶贴和高亮各自有每日预算（新增 `shop.highlight_budget_per_day`），余额低于 `shop.min_gold_reserve` 时跳过。新增 `shop` 配置分组，自动写操作默认关闭。
- **自动转账**：`transfer <用户> <金额>` 手动转账（需确认 / `--yes`）；`transfer.auto_enabled` 开启后按收款人列表、单次金额、每日次数与保留线自动转账。新增 `transfer` 配置分组，默认关闭。
- **配置单改**：`config --set key=value` 可重复传入，自动识别布尔 / 数字 / 列表 / 字符串并落盘，拒绝 `cookies*` 与未知键。
- **偏好设置扩充**：从 12 项扩到三组 18 项，新增巡检间隔、单轮巡检上限、VIP 自动续费、自动转账、自动顶贴、自动高亮、账本 / 排行开关；开启花钱的自动任务需二次确认并提示前置配置；时间输入统一 `HH:MM` 严格校验。
- **Cookie 输入**：面板粘贴为空时尝试从 Termux 剪贴板读取（`termux-clipboard-get`，3 秒超时）；解析后只显示字段名与数量，不泄露字段值。

### 修复

- **自动任务接入**：面板一键执行与每日流程开头按配置处理 VIP 自动续费、自动转账、自动顶贴 / 高亮，避免钱包先存银行后不够续费；面板一键执行补上自动顶贴 / 高亮调用。
- **自动高亮预算记账错误**：之前高亮误用 `shop.bump_budget_per_day`；现在顶贴 / 高亮分别按 `shop_attempts.spent.bump` / `.highlight` 记账，并兼容旧版单个数字格式。
- **未读提醒解析**：`parse_alerts` 之前把捕获组只当内部 HTML，永远判不出 `is-unread`；改为保留完整 `<li>` 块并检查 `is-unread` 类。
- **商店购买按钮识别**：`do_buy_item` 改为匹配 class 任意位置包含 `button--purchase` 的按钮，不再要求 class 以该串开头。
- **主题顶贴 / 高亮表单识别**：`_find_thread_item_action` 改为检查表单开标签后 600 字符窗口，能同时匹配 action 与按钮文案。
- **更新防降级**：`update` 任何来源（含 GitHub Release）版本号低于当前都拒绝，`--force` 也不再降级。
- **守护进程句柄泄漏**：`daemon_start` 拉起子进程后关闭父进程日志文件句柄。
- **WAF 重试与自动任务**：`maybe_auto_renew_vip` 遇到 WAF / 异常不再写 `vip_auto_last_date`；`maybe_auto_shop` 遇到 WAF 清除 `trying` 标记，保留当天重试机会。
- **面板刷新与渲染**：`hbox` 按显示宽度截断标题与内容并保留 ANSI 颜色码，防止长内容折行撑破边框；银行解析为空时不再用空值覆盖已有缓存；概览行、排行值、输入提示按终端宽度裁剪；`read_key` 在 POSIX 读到 EOF 时返回 `esc` 避免空串循环。
- **向导保存 Cookie**：修复首次向导验证通过后用旧 `cfg` 保存导致新 Cookie 丢失的问题。
- 清理 `pyflakes` 报出的未用导入与变量，补齐 `config.example.json` / `config.schema.json` 到 111 个配置叶子。

### 界面

- 主菜单状态卡新增 VIP 与社区未读摘要；账户中心每个分页独立排版，支持动作键：`v` 开关 VIP 自动续费、`c` 导出账本 CSV、`↑` `↓` 换榜、`b` 购买当前商品、`d` 快捷存银行。
- 加载与刷新时不再堆积重复画面；长文本、窄终端、小终端统一走宽度裁剪，保持框线对齐。

### 文档与仓库

- 更新 `README.md`、`docs/使用说明.md`、`docs/配置说明.md`、`docs/方案与规范.md`、`docs/测试报告.md`、`CONTRIBUTING.md`，补全新功能、CLI、配置项与接口说明。
- `.gitignore` 加入 `exports/`；CI 编译与最低版本检查覆盖新测试文件，并安装 `pyte` 运行两份离线 UI 测试脚本。

### 测试

- 新增 `tests/test_v26.py` 52 项：VIP 解析 / 提醒 / 续费 / 自动续费、取款、账本汇总与 CSV、社区提醒 / 私信 / 排行 / 我的资源、商店解析 / 背包 / 购买 / 自动顶贴 / 自动高亮独立预算、转账 / 自动转账、`config --set`、Cookie 剪贴板兜底与落盘、偏好设置 18 项、更新拒绝降级、CLI 帮助、离线周报；包含 1200 轮脏 HTML 解析 fuzz、2000 轮宽度 / ANSI 裁剪 fuzz、500 组随机账本不变量。
- 新增 `tests/ui_account_center_test.py`（pyte PTY）：6 分页关键内容、300 次随机按键、40×24 框线宽度、自动刷新次数、5 个动作键全部通过。
- 全部 134 项单元测试连续 10 轮通过（累计 1340 项，失败 0）；`requests` 与 `urllib` 双后端各 134 项通过；`ui_stability_test.py` 2 轮、`ui_account_center_test.py` 3 轮通过。

## [2.5.3] - 2026-12-26

### 修复
- 自动存银行不再只在每日流程末尾跑一次：红包巡检（守护进程定时巡检、面板单轮巡检、`scan` 命令）、面板启动 / 静默刷新、账户看板刷新都会按 `bank.auto_deposit` 把钱包闲钱存进银行。保留零钱填 0 时整数全存，钱包只剩余不足 1 金粒的小数零头。
- 修复一键执行存完银行后状态卡仍显示存前钱包余额的问题：存完立刻同步钱包、存款、利率的缓存。
- `run_daily` 记录的 `wallet_after` 改用存款后的钱包余额。

### 新增
- `python3 minebbs_auto.py deposit`：立刻按 `bank.deposit_reserve` 设置把钱包闲钱存进银行（不受 `auto_deposit` 开关限制）。

### 测试
- 新增 6 项离线单测：零保留全存、保留零钱、不足 1 金粒不发 POST、开关与 force、面板缓存同步、刷新时一并结算；单元测试共 82 项。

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