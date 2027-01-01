DEFAULT_CONFIG = {
    # ── 账号与登录 ────────────────────────────────────────────────────
    "cookies": {},              # 登录 Cookie 字典；向导 / cookie 子命令自动写入，别提交到仓库
    "user_agent": DEFAULT_UA,   # 请求头用的 User-Agent
    "random_delay_max": 900,    # `run --jitter` 先随机等 0~N 秒（让执行时刻更像人）

    # ── 每日签到 ──────────────────────────────────────────────────────
    "signin": {
        "reward": 50,               # 签到一次奖励的金粒数，只用于界面回执显示
        "before_midnight": True,    # 零点前兜底：守护启动或到点发现当天未签就自动补签
        "fallback_time": "23:10",   # 每天兜底检查时刻（HH:MM）；到点仍未签则自动补签
    },

    # ── 银行 ──────────────────────────────────────────────────────────
    "bank": {
        "auto_deposit": True,                        # 每日任务 / 红包巡检后是否自动把钱包闲钱存进银行（面板打开和刷新时也会一并结算）
        "deposit_reserve": 0.0,                      # 存银行时钱包保留的零钱
        "page_path": "/tool-shop/bank/",             # 银行页面路径
        "deposit_path": "/tool-shop/bank/1/deposit", # 存款表单提交地址
        "withdraw_path": "/tool-shop/bank/1/withdraw",  # 取款表单地址
        "tx_path": "/credits/transactions/",         # 金粒流水页面路径
        "tx_limit": 8,                               # 账户概览显示最近几条流水
    },

    # ── 红包巡检 ──────────────────────────────────────────────────────
    "red_packet": {
        "enabled": True,
        "keywords": ["红包", "发红包", "抢红包", "金粒红包", "发金粒", "送金粒", "领金粒", "金粒", "福利",
                     "回帖奖励", "奖励", "白嫖", "白给", "回馈", "发福利", "送福利", "庆祝", "抽奖", "散财",
                     "送钱", "发钱", "白送", "送钻石", "发钻石"],  # 站内搜索关键词，每轮换一个
        "title_keywords": ["红包", "福利", "金粒", "发金粒", "送金粒", "领金粒",
                           "回帖奖励", "奖励", "白嫖", "白给", "回馈", "发福利", "送福利", "庆祝", "抽奖", "散财",
                           "送钱", "发钱", "白送", "送钻石", "发钻石"],  # 版块 / 最新回复列表的标题过滤词
        "search_title_only": True,     # 站内搜索只匹配标题，减少正文噪声并抓全标题带红包字眼的旧帖
        "forum": "water",              # 水区版块 slug（版块链接里的 /forums/<slug>/）
        "sources": {                   # 发现来源开关，可单独关闭
            "whats_new": True,         # 全站「最新回复」列表
            "search": True,            # 站内关键词搜索
            "forum_pages": True,       # 水区与补充版块历史页轮转
        },
        "whats_new_pages": 2,          # 每轮翻最新回复的页数
        "forum_pages_per_scan": 3,     # 每轮翻水区列表的页数
        "forum_total_pages": 125,      # 水区列表游标回绕的总页数（覆盖水区全部历史页）
        "extra_forums": ["/forums/questions/", "/employ/", "/servers/"],  # 额外观检版块路径（你问我答 / 服主直聘 / 服务器宣传），不按标题过滤
        "extra_forums_pages_per_scan": 1,  # 普通巡检每轮在额外版块翻的总页数，按列表顺序轮转
        "extra_forums_total_pages": 140,   # 额外版块游标回绕的页数上限，全量巡检也按此上限逐页翻
        "max_threads_per_scan": 16,    # 每轮最多进入检查的帖子数
        "scan_timeout_seconds": 60,    # 单轮巡检最长秒数，到点收工（0 = 不限）
        "recheck_hours": 6,            # 同一帖多久之后才重新检查（小时）
        "claim_message": ["感谢楼主的红包！", "谢谢老板！", "蹲到了，谢谢楼主～"],
        "claimed_keep": 200,           # state 里保留最近多少条已领红包记录
        "checked_keep_days": 30,       # red_checked 记录保留天数，0 = 永不过期
    },

    # ── 官方水楼回帖 ──────────────────────────────────────────────────
    "water_reply": {
        "enabled": True,
        "thread": "minebbs.1632",      # 水楼帖的 slug（/threads/<slug>/）
        "daily_max": 1,                # 每天最多回几帖
        "min_gap_hours": 4,            # 两次回帖的最小间隔（小时）
        "used_keep": 20,               # 记住最近用过多少条语料，避免连着重复
        "messages": WATER_REPLIES,     # 回帖语料池，可自行替换
    },

    # ── 在线时长挂机 ──────────────────────────────────────────────────
    # 论坛按「两次访问之间的间隔」累计在线时长：只要间隔没超过论坛的
    # 在线判定窗口（XenForo 默认 15 分钟），这段间隔就整段算作在线。
    # 所以挂机 = 每隔几分钟带 Cookie 访问一个页面，默认全天不断。
    "online": {
        "enabled": True,               # 在线挂机总开关
        "mode": "always",              # always = 一直在线；schedule = 按计划上下线
        "start_time": "07:00",         # schedule：每天第一次上线时刻（HH:MM）
        "online_minutes": 120,         # schedule：每次上线挂多久（分钟）
        "offline_minutes": 30,         # schedule：下线休息多久后再上线（分钟）
        "repeat": True,                # schedule：下线后是否再上线（true=循环，false=每天只挂一段）
        "heartbeat_min": 3,            # 心跳间隔下限（分钟）
        "heartbeat_max": 6,            # 心跳间隔上限（分钟）
        "jitter_seconds": 20,          # 每次心跳时刻随机提前 / 推迟的秒数（0 = 不抖）
        "paths": ["/", "/whats-new/", "/forums/water/"],  # 心跳轮流访问的页面
        "retry_minutes": 10,           # 心跳失败后多久再试（分钟）
    },

    # ── 后台守护进程 ──────────────────────────────────────────────────
    "daemon": {
        "window_start": "07:30",       # 每日任务时间窗起点（HH:MM）
        "window_end": "11:30",         # 每日任务时间窗终点
        "daily_center": 0.4,           # 正态分布中心在窗口的位置（0=开头，1=末尾）
        "daily_sigma_ratio": 0.2,      # 标准差 = 窗口长度 × 该比例
        "scan_min_minutes": 45,        # 两次红包巡检的最小间隔（分钟）
        "scan_max_minutes": 110,       # 最大间隔
        "first_scan_min_sec": 25,      # 守护启动后第一次巡检的等待范围（秒）
        "first_scan_max_sec": 90,
        "quiet_start": "00:30",        # 夜间静默段起点，不排巡检
        "quiet_end": "07:00",          # 静默段终点
        "quiet_jitter_min": 3,         # 静默结束后再随机等几分钟（下限）
        "quiet_jitter_max": 25,        # 上限
        "tick_seconds": 10,            # 守护主循环的轮询间隔（秒）
        "auth_retry_minutes": 30,      # 遇到 WAF / 登录失效后多久再试（分钟）
        "retry_daily_minutes": 60,     # 每日任务异常后多久重试（分钟）
        "retry_scan_minutes": 30,      # 红包巡检异常后多久重试（分钟）
        "start_timeout_seconds": 6,    # `daemon start` 等进程起来的最长时间
        "stop_timeout_seconds": 12,    # `daemon stop` 等进程退出的最长时间
    },

    # ── 网络 ──────────────────────────────────────────────────────────
    "http": {
        "timeout": 30,                 # 单次请求超时（秒）
        "pace_min": 0.35,              # 每次请求后停顿的下限（秒）
        "pace_max": 1.2,               # 上限
    },

    # ── 像人一点的节奏 ────────────────────────────────────────────────
    "human": {
        "pause_scale": 1.0,            # 所有操作间停顿的倍率：1=默认，2=慢一倍
        "typing_min": 0.16,            # 打字时间：每字最少秒数
        "typing_max": 0.32,            # 每字最多秒数
        "typing_cap": 14.0,            # 单次打字时间的上限（秒）
    },

    # ── 界面 ──────────────────────────────────────────────────────────
    "ui": {
        "refresh_seconds": 5,          # 主菜单等待按键的轮询间隔（不按这个间隔重画）
        "live_refresh_seconds": 60,    # 主菜单空闲时多少秒自动拉一次最新数据（0 = 不自动拉）
        "log_tail": 5,                 # 守护页显示最近几行日志
        "log_lines": 30,               # 「看完整日志」显示几行
    },

    # ── VIP 会员 ──────────────────────────────────────────────────────
    "vip": {
        "auto_renew": False,           # 到期前自动花金粒续月度会员（默认关；开启后启动 / 每日流程开头的「开始时候」自动检查）
        "renew_days_before": 2,        # 剩余天数 <= 这个值就续费（天）
        "upgrade_id": 1,               # 兼容旧配置的升级 ID（页面能解析出套餐时按套餐名/ID 选择）
        "preferred_plan": "",          # 续费优先套餐名或升级 ID；留空=当前套餐/最便宜可购套餐
        "cost_gold": 1000,             # 兜底续费价（页面读不到套餐价时用于余额判断和提示）
        "min_gold_reserve": 100,       # 续费后钱包至少还要剩多少金粒，低了就不续
        "upgrades_path": "/account/upgrades",  # 兑换 VIP 页面
        "remind_days": [3, 1],         # 到期前哪几天在面板提醒
    },

    # ── 积分账本 / 资源销售统计 ───────────────────────────────────────
    "ledger": {
        "max_pages": 3,                # 统计时最多翻几页流水（每页约 20 条）
        "export_dir": "exports",       # `ledger --csv` 导出的目录（相对脚本目录）
        "resource_event": "出售资源",   # 交易事件里代表「资源卖出」的名字
    },

    # ── 社区动态：提醒 / 私信 / 排行榜 / 我的资源 ─────────────────────
    "community": {
        "alerts_limit": 5,             # 面板显示最近几条提醒
        "dm_limit": 5,                 # 面板显示最近几条私信
        "rank_keys": ["brcb", "brcd", "most_messages", "xfrm_most_resources", "most_tso"],  # 排行榜页要看的榜
        "rank_max_pages": 6,           # 查「我的排名」最多往后翻几页（找不到就显示未进前 N）
        "alerts_path": "/account/alerts",
        "dm_path": "/direct-messages/",
        "members_path": "/members/",
        "resources_path": "/resources/authors/{uid}/",  # 我的资源列表（{uid} 自动换成账号 UID）
    },

    # ── 工具商店：自动顶贴 / 高亮（默认全部关闭，会花货币） ───────────
    "shop": {
        "enabled": False,              # 工具商店自动化的总开关（关着时守护和启动都不会买东西）
        "auto_bump": False,            # 自动买顶贴卡并给 bump_threads 里的主题顶贴
        "bump_item_id": 17,            # 金粒顶贴卡 ID（/tool-shop/17/，100 金粒）
        "bump_item_cost": 100,         # 一张顶贴卡的大致价格，用于预算判断
        "bump_threads": [],            # 要顶的主题 URL / slug 列表
        "bump_budget_per_day": 100,    # 每天最多在顶贴上花多少金粒
        "auto_highlight": False,       # 自动买高亮卡并高亮 highlight_threads 里的主题
        "highlight_budget_per_day": 500,  # 每天最多在高亮上花多少金粒
        "highlight_item_id": 9,        # 蓝色高亮卡 ID（/tool-shop/9/，500 金粒）
        "highlight_item_cost": 500,    # 一张高亮卡的大致价格
        "highlight_threads": [],       # 要高亮的主题列表
        "min_gold_reserve": 1000,      # 买完东西钱包至少保留多少金粒，低于这个不买
    },

    # ── 自动转账 / 发红包（默认关闭，写操作，属于高风险） ─────────────
    "transfer": {
        "auto_enabled": False,         # 自动给 recipients 转金粒的总开关（默认关）
        "recipients": [],              # 收款用户名列表（轮到谁转谁）
        "amount": 0.0,                 # 每次转多少金粒
        "min_gold_reserve": 1000,      # 转完钱包至少保留多少金粒
        "max_per_day": 1,              # 每天最多自动转几次
        "message": "每日金粒",          # 附言
        "send_path": "/credits/send-credit",  # 转账页面路径
    },

    # ── 日志与历史 ────────────────────────────────────────────────────
    "logging": {
        "max_bytes": 2097152,          # daemon.log 超过多少字节轮转成 .1（默认 2MB）
        "history_max_lines": 5000,     # history.jsonl 最多保留多少行，0 = 不限
    },

}

# 每个配置项的说明（`config` 子命令用来打印批注版）。
# 键是点号路径，跟 DEFAULT_CONFIG 一一对应；改了默认值要同步改这里。
CONFIG_NOTES = {
    "cookies": "登录 Cookie 字典（浏览器的登录凭证，见使用说明第 4 节）；向导 / cookie 子命令自动写入，不要提交到仓库",
    "user_agent": "请求头里的 User-Agent，默认是安卓 Chrome",
    "random_delay_max": "run --jitter 先随机等 0~N 秒再开始（0 = 不等）",
    "signin.reward": "签到一次奖励的金粒数，只用于界面回执显示",
    "signin.before_midnight": "零点前兜底签到：守护启动或到点发现当天未签时自动补签",
    "signin.fallback_time": "每天兜底检查时刻（HH:MM），到点未签则自动补签",
    "bank.auto_deposit": "每日任务 / 红包巡检 / 面板刷新时是否自动把钱包闲钱存进银行（开 / 关）",
    "bank.deposit_reserve": "存银行时钱包保留的零钱，0 = 整数全存",
    "bank.page_path": "银行页面路径",
    "bank.deposit_path": "存款表单提交地址",
    "bank.withdraw_path": "取款表单地址",
    "bank.tx_path": "金粒流水页面路径",
    "bank.tx_limit": "账户概览显示最近几条流水",
    "red_packet.enabled": "红包巡检总开关（开 / 关）",
    "red_packet.keywords": "站内搜索关键词列表，每轮换一个",
    "red_packet.title_keywords": "版块 / 最新回复列表的标题过滤词",
    "red_packet.search_title_only": "站内搜索只匹配标题（c[title_only]=1）",
    "red_packet.forum": "轮转的水区版块 slug（链接里的 /forums/<slug>/）",
    "red_packet.sources.whats_new": "从全站「最新回复」列表找红包帖",
    "red_packet.sources.search": "用站内关键词搜索找红包帖",
    "red_packet.sources.forum_pages": "翻水区与额外版块历史页找旧红包帖",
    "red_packet.whats_new_pages": "每轮翻最新回复的页数",
    "red_packet.forum_pages_per_scan": "每轮翻水区列表的页数（在总页数范围内轮转）",
    "red_packet.forum_total_pages": "水区列表游标回绕的总页数（默认 125 覆盖水区全部历史页）",
    "red_packet.extra_forums": "额外巡检的版块路径列表；这些版块不按标题过滤，求助帖也会进入候选",
    "red_packet.extra_forums_pages_per_scan": "普通巡检每轮在额外版块翻的总页数，按列表顺序轮转",
    "red_packet.extra_forums_total_pages": "额外版块游标回绕的页数上限，全量巡检按此上限逐页翻到空页",
    "red_packet.max_threads_per_scan": "每轮最多进入检查几个帖子",
    "red_packet.scan_timeout_seconds": "单轮巡检最长多少秒，到点自动收工并提示本轮没找到红包（0 = 不限）",
    "red_packet.recheck_hours": "同一帖多久之后才重新检查（小时）",
    "red_packet.claim_message": "领红包时附带的留言语料，随机选一句",
    "red_packet.claimed_keep": "state 里保留最近多少条已领红包记录",
    "red_packet.checked_keep_days": "已检查记录保留天数，0 = 永不过期",
    "water_reply.enabled": "官方水楼回帖开关（开 / 关）",
    "water_reply.thread": "水楼帖的 slug（/threads/<slug>/）",
    "water_reply.daily_max": "每天最多回几帖",
    "water_reply.min_gap_hours": "两次回帖的最小间隔（小时）",
    "water_reply.used_keep": "记住最近用过多少条语料，避免连着重复",
    "water_reply.messages": "回帖语料池，一条一句，可以换成自己的话",
    "online.enabled": "在线时长挂机总开关（开 / 关）",
    "online.mode": "always = 一直挂着不下线；schedule = 按计划上下线",
    "online.start_time": "schedule 模式：每天第一次上线时刻（HH:MM）",
    "online.online_minutes": "schedule 模式：每次上线挂多久（分钟）",
    "online.offline_minutes": "schedule 模式：下线休息多久后再上线（分钟）",
    "online.repeat": "schedule 模式：下线后是否循环再上线（false = 每天只挂一段）",
    "online.heartbeat_min": "两次心跳的最小间隔（分钟），要小于论坛的在线判定阈值",
    "online.heartbeat_max": "两次心跳的最大间隔（分钟）",
    "online.jitter_seconds": "每次心跳时刻随机提前 / 推迟的秒数（0 = 不抖）",
    "online.paths": "心跳轮流访问的页面路径列表",
    "online.retry_minutes": "心跳失败（非 WAF / 登录问题）后多久再试（分钟）",
    "daemon.window_start": "每日任务时间窗起点（HH:MM）",
    "daemon.window_end": "每日任务时间窗终点（HH:MM）",
    "daemon.daily_center": "正态分布中心在窗口里的位置：0=开头，1=末尾",
    "daemon.daily_sigma_ratio": "正态分布标准差 = 窗口长度 × 该比例",
    "daemon.scan_min_minutes": "两次红包巡检的最小间隔（分钟）",
    "daemon.scan_max_minutes": "两次红包巡检的最大间隔（分钟）",
    "daemon.first_scan_min_sec": "守护启动后第一次巡检的最短等待（秒）",
    "daemon.first_scan_max_sec": "守护启动后第一次巡检的最长等待（秒）",
    "daemon.quiet_start": "夜间静默段起点（HH:MM），这段不排巡检",
    "daemon.quiet_end": "夜间静默段终点（HH:MM）",
    "daemon.quiet_jitter_min": "静默结束后再随机等几分钟（下限）",
    "daemon.quiet_jitter_max": "静默结束后再随机等几分钟（上限）",
    "daemon.tick_seconds": "守护主循环的轮询间隔（秒）",
    "daemon.auth_retry_minutes": "遇到 WAF / 登录失效后多久再试（分钟）",
    "daemon.retry_daily_minutes": "每日任务异常后多久重试（分钟）",
    "daemon.retry_scan_minutes": "红包巡检异常后多久重试（分钟）",
    "daemon.start_timeout_seconds": "daemon start 等进程起来的最长时间（秒）",
    "daemon.stop_timeout_seconds": "daemon stop 等进程退出的最长时间（秒）",
    "http.timeout": "单次请求超时（秒）",
    "http.pace_min": "每次请求后停顿的下限（秒）",
    "http.pace_max": "每次请求后停顿的上限（秒）",
    "human.pause_scale": "所有操作间停顿的倍率：1=默认，2=慢一倍",
    "human.typing_min": "打字时间：每字最少秒数",
    "human.typing_max": "打字时间：每字最多秒数",
    "human.typing_cap": "单次打字时间的上限（秒）",
    "ui.refresh_seconds": "主菜单等待按键的轮询间隔（秒）；重画由按键或 live_refresh_seconds 触发",
    "ui.live_refresh_seconds": "主菜单和账户看板空闲时多少秒自动拉一次最新数据（0 = 不自动拉）",
    "ui.log_tail": "守护页显示最近几行日志",
    "ui.log_lines": "「看完整日志」显示几行",
    "vip.auto_renew": "是否到期前自动花金粒续月度会员（默认关；开启后在启动和每日流程开头检查）",
    "vip.renew_days_before": "剩余天数 <= 这个值就自动续费（天）",
    "vip.upgrade_id": "兼容旧配置的升级 ID（续费地址 /account/upgrades/<id>/purchase）",
    "vip.preferred_plan": "续费优先套餐（套餐名或升级 ID；留空自动选当前套餐或最便宜可购套餐）",
    "vip.cost_gold": "兜底续费价（页面读不到套餐价时用于余额判断和提示）",
    "vip.min_gold_reserve": "续费后钱包至少保留多少金粒，低了就不续",
    "vip.upgrades_path": "兑换 VIP 页面路径",
    "vip.remind_days": "到期前哪几天在面板提醒续费",
    "ledger.max_pages": "统计时最多翻几页流水（每页约 20 条）",
    "ledger.export_dir": "`ledger --csv` 导出的目录（相对脚本目录）",
    "ledger.resource_event": "交易事件里代表「资源卖出」的名字",
    "community.alerts_limit": "面板显示最近几条提醒",
    "community.dm_limit": "面板显示最近几条私信",
    "community.rank_keys": "排行榜页要看的榜单 key（如 brcb 金粒榜、brcd 钻石榜）",
    "community.rank_max_pages": "查「我的排名」最多往后翻几页",
    "community.alerts_path": "提醒列表页面路径",
    "community.dm_path": "私信列表页面路径",
    "community.members_path": "排行榜页面路径",
    "community.resources_path": "我的资源列表路径模板，{uid} 会替换成账号 UID",
    "shop.enabled": "工具商店自动化总开关（默认关；关闭时守护进程与启动流程跳过商店自动操作）",
    "shop.auto_bump": "自动买顶贴卡并给 bump_threads 里的主题顶贴（会花金粒）",
    "shop.bump_item_id": "顶贴卡商品 ID（/tool-shop/<id>/）",
    "shop.bump_item_cost": "一张顶贴卡的大致价格，用于预算判断",
    "shop.bump_threads": "要顶的主题 URL 或 slug 列表",
    "shop.bump_budget_per_day": "每天最多在顶贴上花多少金粒",
    "shop.highlight_budget_per_day": "每天最多在高亮上花多少金粒（独立预算；默认 500，一张蓝高亮卡约 500 金粒）",
    "shop.auto_highlight": "自动买高亮卡并高亮 highlight_threads 里的主题（会花金粒）",
    "shop.highlight_item_id": "高亮卡商品 ID",
    "shop.highlight_item_cost": "一张高亮卡的大致价格",
    "shop.highlight_threads": "要高亮的主题 URL 或 slug 列表",
    "shop.min_gold_reserve": "买东西后钱包至少保留多少金粒，低了不买",
    "transfer.auto_enabled": "是否自动给 recipients 转金粒（默认关；写操作）",
    "transfer.recipients": "自动转账的收款用户名列表，按天轮换",
    "transfer.amount": "每次自动转多少金粒",
    "transfer.min_gold_reserve": "转完钱包至少保留多少金粒",
    "transfer.max_per_day": "每天最多自动转几次",
    "transfer.message": "自动转账的附言",
    "transfer.send_path": "转账页面路径",
    "logging.max_bytes": "daemon.log 超过多少字节轮转成 .1（默认 2MB）",
    "logging.history_max_lines": "history.jsonl 最多保留多少行，0 = 不限",
}
