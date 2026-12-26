#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MineBBS 金粒管家 · minebbs_auto.py
===================================

在 MineBBS 论坛里自动打理每天那点金粒：

    1. 每日签到            +50 金粒
    2. 红包巡检            搜出还有红包的帖子，点「开」领走
    3. 官方水楼回帖        版规允许的那个水楼，一天最多一帖
    4. 自动存银行          钱包零钱取整存进去，吃 0.05% 日息
    5. 在线挂机            定时带 Cookie 访问页面，累计在线时长
    6. 守护进程            每天随机时段自己跑，白天不定时巡逻红包

用法：
    python3 minebbs_auto.py                # 交互面板（推荐）
    python3 minebbs_auto.py run            # 无人值守跑一轮每日流程
    python3 minebbs_auto.py scan           # 只巡检红包
    python3 minebbs_auto.py water          # 只去水楼回一帖
    python3 minebbs_auto.py online         # 看在线挂机状态
    python3 minebbs_auto.py online --beat  # 立刻发一次在线心跳
    python3 minebbs_auto.py status         # 账户概览
    python3 minebbs_auto.py daemon start   # 启动后台守护
    python3 minebbs_auto.py daemon stop    # 停止
    python3 minebbs_auto.py daemon status  # 看状态
    python3 minebbs_auto.py cookie "xf_user=...; xf_session=..."
    python3 minebbs_auto.py cookie --check # 检查当前 Cookie 是否还有效
    python3 minebbs_auto.py history        # 查看最近执行记录
    python3 minebbs_auto.py autostart enable   # 配置开机自启
    python3 minebbs_auto.py update         # 更新到 GitHub 最新 Release
    python3 minebbs_auto.py doctor         # 环境自检
    python3 minebbs_auto.py config         # 查看当前生效配置和每项说明

所有参数都在 config.json 里（结构见 config.schema.json / docs/配置说明.md），
改完存盘即生效；config.json 没写的键自动用 DEFAULT_CONFIG 里的默认值。

环境：Python 3.6+，装了 requests 会自动用，没装走标准库 urllib。
"""

import argparse
import copy
import http.cookiejar
import json
import os
import random
import re
import select
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

VERSION = "2.5.3"
BASE = "https://www.minebbs.com"

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
HISTORY_PATH = os.path.join(APP_DIR, "history.jsonl")
STATE_PATH = os.path.join(APP_DIR, "state.json")
PID_PATH = os.path.join(APP_DIR, "daemon.pid")
LOG_PATH = os.path.join(APP_DIR, "daemon.log")
STOP_PATH = os.path.join(APP_DIR, "daemon.stop")

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13; WDY-AN00) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/146.0.0.0 Mobile Safari/537.36"
)

# ---------------------------------------------------------------------------
# 颜色 / 宽度 / 盒子
# ---------------------------------------------------------------------------

def _enable_windows_ansi():
    """Windows 10 控制台默认不认 ANSI 颜色，打开 VT 处理；其他系统什么都不做。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


_enable_windows_ansi()

COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

GOLD = (250, 204, 92)
AMBER = (245, 158, 11)
MINT = (94, 234, 212)
GREEN = (74, 222, 128)
RED = (248, 113, 113)
GREY = (148, 163, 184)
DIMC = (100, 116, 139)
BLUE = (125, 211, 252)
BG_SEL = (250, 204, 92)
FG_SEL = (38, 28, 8)


def fg(text, col):
    """24 位色前景色（col 是 (r, g, b)）；终端不支持颜色时原样返回。"""
    if not COLOR:
        return str(text)
    r, g, b_ = col
    return f"\033[38;2;{r};{g};{b_}m{text}\033[0m"


def style(text, fgc=None, bgc=None, b=False):
    """一次上色（前景 + 背景 + 粗体），避免嵌套 ANSI 互相截断。"""
    if not COLOR:
        return str(text)
    codes = []
    if b:
        codes.append("1")
    if fgc:
        codes.append(f"38;2;{fgc[0]};{fgc[1]};{fgc[2]}")
    if bgc:
        codes.append(f"48;2;{bgc[0]};{bgc[1]};{bgc[2]}")
    if not codes:
        return str(text)
    return f"\033[{';'.join(codes)}m{text}\033[0m"


def bold(text):
    """加粗；终端不支持颜色时原样返回。"""
    return f"\033[1m{text}\033[0m" if COLOR else str(text)


def dim(text):
    """变暗（次要信息用）；终端不支持颜色时原样返回。"""
    return f"\033[2m{text}\033[0m" if COLOR else str(text)


_ANSI_RE = re.compile(r"\033\[[0-9;]*m")


def dw(text):
    """终端显示宽度（中文 / 全角算 2 列）。"""
    text = _ANSI_RE.sub("", str(text))
    n = 0
    for ch in text:
        if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return n


def pad(text, width):
    """右侧补空格，把文本撑到显示宽度 width（只补不截）。"""
    return text + " " * max(0, width - dw(text))


def clip(text, width):
    """按显示宽度截断（超长就砍掉尾巴，加个省略号）。"""
    text = _ANSI_RE.sub("", str(text))
    out, n = [], 0
    cut = False
    for ch in text:
        w = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if n + w > width:
            cut = True
            break
        out.append(ch)
        n += w
    if cut and out:
        while out and n + 1 > width:
            ch = out.pop()
            n -= 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if out and out[-1] == " ":
            out.pop()
        return "".join(out) + "…"
    return "".join(out)


def short_time(s):
    """把 '2026/12/26， 11:44' 这类时间压成 '12/26 11:44'。"""
    s = str(s or "—")
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})[，,]\s*(\d{1,2}:\d{2})", s)
    if m:
        return f"{int(m.group(2))}/{int(m.group(3))} {m.group(4)}"
    return clip(s, 14)


def draw_frame(lines):
    """整帧一次写出：清屏（含回滚）→ 回家 → 整段文本，避免半帧残影。"""
    sys.stdout.write("\033[3J\033[2J\033[H" + "\n".join(lines) + "\n")
    sys.stdout.flush()


def term_cols():
    """当前终端列数；取不到就按 46 列算。"""
    try:
        return shutil.get_terminal_size((46, 40)).columns
    except Exception:
        return 46


def term_rows():
    """当前终端行数；取不到就按 40 行算。"""
    try:
        return shutil.get_terminal_size((46, 40)).lines
    except Exception:
        return 40


def ui_width():
    """盒子宽度：终端列数扣掉左边 2 格缩进。手机 40 列左右也能装下。"""
    return max(38, min(56, term_cols() - 2))


def hbox(title, lines, width=None):
    """画一个带标题的盒子（lines 里可以带颜色）。"""
    width = width or ui_width()
    inner = width - 2
    if title:
        head = "─ " + title + " "
        k = inner - dw(head)
        top = "╭" + head + "─" * max(k, 0) + "╮"
    else:
        top = "╭" + "─" * inner + "╮"
    out = ["  " + fg(top, DIMC)]
    for ln in lines:
        out.append("  " + fg("│", DIMC) + " " + pad(ln, inner - 2) + " " + fg("│", DIMC))
    out.append("  " + fg("╰" + "─" * inner + "╯", DIMC))
    return "\n".join(out)


def gradient(text, c1, c2):
    """逐字渐变（金色 → 薄荷）。"""
    if not COLOR:
        return text
    out = []
    n = max(len(text) - 1, 1)
    for i, ch in enumerate(text):
        t = i / n
        col = (
            int(c1[0] + (c2[0] - c1[0]) * t),
            int(c1[1] + (c2[1] - c1[1]) * t),
            int(c1[2] + (c2[2] - c1[2]) * t),
        )
        out.append(f"\033[38;2;{col[0]};{col[1]};{col[2]}m{ch}")
    return "".join(out) + "\033[0m"


def say(text=""):
    """打印一行并立刻 flush（普通输出、动画、管道里都用它）。"""
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


# ---------------------------------------------------------------------------
# 配置 / 状态 / 历史
# ---------------------------------------------------------------------------

# 水楼回帖的默认语料池：全是日常闲话，随机挑一条，不连续重复。
# 想换成自己的话，改 config.json 里 water_reply.messages 就行。
WATER_REPLIES = [
    "今天也要元气满满地水一楼。",
    "签到打卡，顺路来水楼转一圈。",
    "路过，顺手顶一下水楼。",
    "今天天气不错，来水楼冒个泡。",
    "嗯，水一楼，证明我今天来过。",
    "水楼好久没来了，继续盖楼。",
    "冒个泡，今天也在努力攒金粒。",
    "下午好，来水楼坐一会儿。",
    "晚上好，水楼的各位还在吗。",
    "继续盖楼，一楼一层往上叠。",
    "今天也是平平无奇的一天。",
    "来水楼打卡，混个脸熟。",
    "搬个小板凳，水楼前排。",
    "水一楼，各位大佬好。",
    "今天有点困，来水楼醒醒神。",
    "水楼盖得越来越高了。",
    "来晚了，还是来水一楼。",
    "路过水楼，留个脚印。",
    "各位晚上好，来水一楼。",
    "今天也是签到的一天。",
    "水一下，接着潜水。",
    "来看看水楼又长高了多少层。",
]

# ---------------------------------------------------------------------------
# 默认配置
# ---------------------------------------------------------------------------
# 所有能调的参数都集中在这里。load_config() 会把 config.json 和这份默认值深合并：
# 配置文件里只写想改的键，没写的自动用默认值，新版本加的键也会自动补齐。
# 每项的单位、取值范围、例子写在 config.schema.json 和 docs/配置说明.md 里；
# 终端里跑 `python3 minebbs_auto.py config` 也能看带批注的当前配置。

DEFAULT_CONFIG = {
    # ── 账号与登录 ────────────────────────────────────────────────────
    "cookies": {},              # 登录 Cookie 字典；向导 / cookie 子命令自动写入，别提交到仓库
    "user_agent": DEFAULT_UA,   # 请求头用的 User-Agent
    "random_delay_max": 900,    # `run --jitter` 先随机等 0~N 秒（让执行时刻更像人）

    # ── 每日签到 ──────────────────────────────────────────────────────
    "signin": {
        "reward": 50,           # 签到一次奖励的金粒数，只用于界面回执显示
    },

    # ── 银行 ──────────────────────────────────────────────────────────
    "bank": {
        "auto_deposit": True,                        # 每日任务 / 红包巡检后是否自动把钱包闲钱存进银行（面板打开和刷新时也会顺手结算）
        "deposit_reserve": 0.0,                      # 存银行时钱包保留的零钱
        "page_path": "/tool-shop/bank/",             # 银行页面路径
        "deposit_path": "/tool-shop/bank/1/deposit", # 存款表单提交地址
        "tx_path": "/credits/transactions/",         # 金粒流水页面路径
        "tx_limit": 8,                               # 账户概览显示最近几条流水
    },

    # ── 红包巡检 ──────────────────────────────────────────────────────
    "red_packet": {
        "enabled": True,
        "keywords": ["红包", "发红包", "抢红包", "金粒红包"],  # 站内搜索关键词，每轮换一个
        "title_keywords": ["红包", "福利"],                  # 版块 / 最新回复列表的标题过滤词
        "forum": "water",              # 水区版块 slug（版块链接里的 /forums/<slug>/）
        "sources": {                   # 三路发现开关，嫌慢可以只留一路
            "whats_new": True,         # 全站「最新回复」列表
            "search": True,            # 站内关键词搜索
            "forum_pages": True,       # 水区版块历史页轮转
        },
        "whats_new_pages": 2,          # 每轮翻最新回复的页数
        "forum_pages_per_scan": 3,     # 每轮翻水区列表的页数
        "forum_total_pages": 40,       # 水区列表游标回绕的总页数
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
    "bank.auto_deposit": "每日任务 / 红包巡检 / 面板刷新时是否自动把钱包闲钱存进银行（开 / 关）",
    "bank.deposit_reserve": "存银行时钱包保留的零钱，0 = 整数全存",
    "bank.page_path": "银行页面路径",
    "bank.deposit_path": "存款表单提交地址",
    "bank.tx_path": "金粒流水页面路径",
    "bank.tx_limit": "账户概览显示最近几条流水",
    "red_packet.enabled": "红包巡检总开关（开 / 关）",
    "red_packet.keywords": "站内搜索关键词列表，每轮换一个",
    "red_packet.title_keywords": "版块 / 最新回复列表的标题过滤词",
    "red_packet.forum": "轮转的水区版块 slug（链接里的 /forums/<slug>/）",
    "red_packet.sources.whats_new": "从全站「最新回复」列表找红包帖",
    "red_packet.sources.search": "用站内关键词搜索找红包帖",
    "red_packet.sources.forum_pages": "翻水区版块历史页找旧红包帖",
    "red_packet.whats_new_pages": "每轮翻最新回复的页数",
    "red_packet.forum_pages_per_scan": "每轮翻水区列表的页数（在总页数范围内轮转）",
    "red_packet.forum_total_pages": "水区列表游标回绕的总页数",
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
    "ui.refresh_seconds": "主菜单等待按键的轮询间隔（秒）；不会按这个间隔重画，只在按键或到 live_refresh_seconds 时重画",
    "ui.live_refresh_seconds": "主菜单和账户看板空闲时多少秒自动拉一次最新数据（0 = 不自动拉）",
    "ui.log_tail": "守护页显示最近几行日志",
    "ui.log_lines": "「看完整日志」显示几行",
    "logging.max_bytes": "daemon.log 超过多少字节轮转成 .1（默认 2MB）",
    "logging.history_max_lines": "history.jsonl 最多保留多少行，0 = 不限",
}

# 运行时全局参数：给那些没有 cfg 参数的函数（human_pause / typing_time /
# daemon_log / append_history）读。load_config() 和 save_config() 都会刷新它。
_RUNTIME = {
    "pause_scale": 1.0,
    "typing_min": 0.16,
    "typing_max": 0.32,
    "typing_cap": 14.0,
    "log_max_bytes": 2 * 1024 * 1024,
    "history_max_lines": 5000,
}


def _rt(key, default):
    """读 _RUNTIME 里的一项；没设置过就用 default。"""
    v = _RUNTIME.get(key)
    return default if v is None else v


def apply_runtime_config(cfg):
    """把配置里被全局函数读取的几项刷进 _RUNTIME。"""
    h = cfg.get("human") or {}
    lg = cfg.get("logging") or {}
    try:
        _RUNTIME["pause_scale"] = max(0.0, float(h.get("pause_scale", 1.0)))
        _RUNTIME["typing_min"] = max(0.0, float(h.get("typing_min", 0.16)))
        _RUNTIME["typing_max"] = max(0.0, float(h.get("typing_max", 0.32)))
        _RUNTIME["typing_cap"] = max(1.0, float(h.get("typing_cap", 14.0)))
        _RUNTIME["log_max_bytes"] = max(0, int(lg.get("max_bytes", 2 * 1024 * 1024)))
        _RUNTIME["history_max_lines"] = max(0, int(lg.get("history_max_lines", 5000)))
    except Exception:
        pass


def migrate_config(data):
    """把旧版配置迁到新结构（原地改，返回 data）。

    v2.0.0 及之前把 auto_deposit / deposit_reserve 放在顶层，现在收进 bank 分组；
    旧值会原样带过去，用户设置不丢。
    """
    if not isinstance(data, dict):
        return {}
    if "auto_deposit" in data or "deposit_reserve" in data:
        bank = data.get("bank")
        if not isinstance(bank, dict):
            bank = {}
            data["bank"] = bank
        for k in ("auto_deposit", "deposit_reserve"):
            if k in data:
                bank.setdefault(k, data.pop(k))
    return data

DEFAULT_STATE = {
    "next_daily": 0,
    "next_scan": 0,
    "last_daily": 0,
    "last_daily_date": "",
    "last_scan": 0,
    "water_dates": [],
    "water_last": 0,
    "water_used": [],
    "online_last": 0,          # 上次在线心跳的时间戳
    "online_next": 0,          # 下次在线心跳的时间戳（0 = 马上）
    "online_beats": 0,         # 累计心跳次数
    "online_cursor": 0,        # 心跳访问路径的游标（轮流访问 online.paths）
    "red_checked": {},
    "red_claimed": [],
    "last_error": "",
}


def _deep_merge(base, over):
    """递归合并两个字典：over 覆盖 base，返回新对象（不改动原字典）。

    base 里有、over 里没有的键保留；两边都是字典时继续往下合并。
    """
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config():
    """读 config.json 并和 DEFAULT_CONFIG 深合并；顺带刷新运行时参数。"""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
            cfg = _deep_merge(cfg, migrate_config(data))
        except Exception as e:  # noqa
            say(f"config.json 读不出来，用默认配置：{e}")
    apply_runtime_config(cfg)
    return cfg


def _private_write(tmp, path):
    """限制只有自己能读（cookie 在里面）"""
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, path)


def save_config(cfg):
    """原子写入 config.json（临时文件 + 0600 + replace），并刷新运行时参数。"""
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    _private_write(tmp, CONFIG_PATH)
    apply_runtime_config(cfg)


def load_state():
    """读 state.json；文件不存在或损坏时用 DEFAULT_STATE，缺的键自动补齐。"""
    st = copy.deepcopy(DEFAULT_STATE)
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                st.update(data)
        except Exception:
            pass
    return st


def save_state(state):
    """原子写 state.json（临时文件 + 0600 + replace）；写失败静默忽略，不影响主流程。"""
    tmp = STATE_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        _private_write(tmp, STATE_PATH)
    except Exception:
        pass


def append_history(rec):
    """往 history.jsonl 追加一行战报；超过 logging.history_max_lines 行只留最新的。"""
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        max_lines = int(_rt("history_max_lines", 5000) or 0)
        if max_lines > 0:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                lines = f.readlines()
            if len(lines) > max_lines:
                with open(HISTORY_PATH, "w", encoding="utf-8") as f:
                    f.writelines(lines[-max_lines:])
    except Exception:
        pass


def load_history(n=5):
    """读 history.jsonl 最后 n 行，坏行直接跳过。"""
    out = []
    try:
        if os.path.exists(HISTORY_PATH):
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                for line in f.readlines()[-n:]:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# HTTP 后端 / 环境自检
# ---------------------------------------------------------------------------

def load_requests():
    """返回 requests 模块；没装（或 MINEBBS_HTTP=urllib）时返回 None，改用内置 urllib 实现。"""
    if (os.environ.get("MINEBBS_HTTP") or "").strip().lower() == "urllib":
        return None
    try:
        import requests  # noqa
        return requests
    except ImportError:
        return None


class _UrllibCookies:
    """给 _UrllibSession 用的 cookie 集合，接口对齐 requests 的 cookies（set / 迭代）。"""

    def __init__(self, jar):
        """包一层 http.cookiejar.CookieJar。"""
        self._jar = jar

    def set(self, name, value, domain="", path="/"):
        """写入一条会话 cookie；服务端 Set-Cookie 会覆盖同一条。"""
        cookie = http.cookiejar.Cookie(
            version=0, name=name, value=value, port=None, port_specified=False,
            domain=domain or "", domain_specified=bool(domain),
            domain_initial_dot=str(domain).startswith("."), path=path or "/",
            path_specified=True, secure=False, expires=None, discard=True,
            comment=None, comment_url=None, rest={}, rfc2109=False,
        )
        self._jar.set_cookie(cookie)

    def __iter__(self):
        """按加入顺序迭代 cookie（元素有 name / value 属性）。"""
        return iter(list(self._jar))


class _UrllibResponse:
    """_UrllibSession 的返回值，只保留调用方用到的 status_code 和 text。"""

    def __init__(self, status_code, text):
        """记下状态码和解码后的正文。"""
        self.status_code = status_code
        self.text = text


class _UrllibSession:
    """没装 requests 时顶上的标准库会话：Cookie、重定向、POST 表单、非 2xx 状态码都照常处理。"""

    def __init__(self):
        """建 CookieJar 与 opener，暴露和 requests.Session 一样的 headers / cookies。"""
        self.headers = {}
        self._jar = http.cookiejar.CookieJar()
        self.cookies = _UrllibCookies(self._jar)
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar))

    def request(self, method, url, data=None, headers=None, timeout=None, **kw):
        """发请求返回 _UrllibResponse；HTTP 错误码（含 WAF 的 468）当普通响应返回。"""
        h = dict(self.headers)
        if headers:
            h.update(headers)
        body = None
        if data is not None:
            if isinstance(data, (dict, list)):
                body = urllib.parse.urlencode(data).encode("utf-8")
            elif isinstance(data, str):
                body = data.encode("utf-8")
            else:
                body = data
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        try:
            resp = self._opener.open(req, timeout=timeout)
            raw = resp.read()
            status = resp.getcode()
            charset = resp.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
            charset = (e.headers.get_content_charset() if e.headers else None) or "utf-8"
        return _UrllibResponse(status, raw.decode(charset, "replace"))


def env_report():
    """环境自检，返回 (ok, lines)"""
    lines = []
    ok = True
    v = sys.version_info
    lines.append(f"Python   {v.major}.{v.minor}.{v.micro}  ({sys.executable})")
    if (v.major, v.minor) < (3, 6):
        ok = False
        lines.append("  ✗ 需要 Python 3.6+")
    else:
        lines.append("  ✓ 版本够用")
    lines.append("终端     " + ("是（彩色界面）" if sys.stdout.isatty() else "否（纯文本模式）"))
    lines.append("平台     " + ("Termux" if os.environ.get("TERMUX_VERSION") else sys.platform))
    rq = load_requests()
    if rq is not None:
        lines.append(f"HTTP     requests {getattr(rq, '__version__', '')}（已装，自动使用）")
    else:
        lines.append("HTTP     标准库 urllib（无需装任何包）")
    lines.append("目录     " + APP_DIR)
    cfg = load_config()
    lines.append("Cookie   " + ("已配置" if cfg.get("cookies") else "未配置（面板里选「更新 Cookie」）"))
    return ok, lines


# ---------------------------------------------------------------------------
# 网络层
# ---------------------------------------------------------------------------

class WafBlocked(Exception):
    """被雷池 WAF 的 JS 安全验证拦了（cookie 里的 sl_* 失效 / 没有）。"""


class NotLoggedIn(Exception):
    """没登录 / 登录态失效。"""


def _num(s):
    """「1,234.50」→ 1234.5。"""
    return float(str(s).replace(",", "").strip())


class MineBBS:
    """带 Cookie 的 HTTP 会话（requests 或标准库 urllib）：统一限速，负责 WAF / 登录态判定和 Cookie 回写。

    http.timeout / http.pace_min / http.pace_max 从这里读，改配置即刻生效。
    """

    def __init__(self, cfg):
        """从配置里取 UA / Cookie / http.* 参数，建 HTTP 会话（有 requests 用它，没有用标准库）。"""
        rq = load_requests()
        self.cfg = cfg
        http = cfg.get("http") or {}
        self.timeout = float(http.get("timeout", 30) or 30)
        self.pace_min = float(http.get("pace_min", 0.35) or 0)
        self.pace_max = float(http.get("pace_max", 1.2) or 0)
        self.ua = cfg.get("user_agent") or DEFAULT_UA
        if rq is not None:
            self.s = rq.Session()
            self.backend = "requests"
        else:
            self.s = _UrllibSession()
            self.backend = "urllib"
        self.s.headers.update({
            "User-Agent": self.ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        for name, value in (cfg.get("cookies") or {}).items():
            self.s.cookies.set(name, value, domain="www.minebbs.com", path="/")
        self.pace = True          # True = 每次请求后歇 pace_min~pace_max 秒，像人一样
        self.request_count = 0

    def cookie_dict(self):
        """当前会话里的 cookie 字典。"""
        return {c.name: c.value for c in self.s.cookies}

    def sync_cookies(self):
        """把最新的 cookie（含服务端续期过的）写回配置。"""
        cur = self.cookie_dict()
        old = dict(self.cfg.get("cookies") or {})
        merged = dict(old)
        merged.update(cur)
        if merged != old:
            self.cfg["cookies"] = merged
            save_config(self.cfg)

    def _req(self, method, path, **kw):
        """发一个请求：统一超时、计数、按配置的节奏停一下。"""
        url = path if path.startswith("http") else BASE + path
        kw.setdefault("timeout", self.timeout)
        try:
            r = self.s.request(method, url, **kw)
        except Exception as e:  # noqa
            raise RuntimeError(f"网络错误：{e}")
        self.request_count += 1
        if self.pace and self.pace_max > 0:
            time.sleep(random.uniform(min(self.pace_min, self.pace_max), self.pace_max))
        return r

    def get(self, path, **kw):
        """GET 请求，返回 (状态码, 页面文本)。"""
        r = self._req("GET", path, **kw)
        return r.status_code, r.text

    def post(self, path, data=None, headers=None, **kw):
        """POST 请求（默认带上站内 Referer / Origin），返回 (状态码, 页面文本)。"""
        h = {"Referer": BASE + "/", "Origin": BASE}
        if headers:
            h.update(headers)
        r = self._req("POST", path, data=data, headers=h, **kw)
        return r.status_code, r.text


def is_waf(status, html):
    """判断响应是不是雷池 WAF 的验证页（HTTP 468 / 挑战页特征文本）。"""
    if status == 468:
        return True
    if "slg-title" in html or "challenge.rivers.chaitin.cn" in html:
        return True
    return "安全检测能力由" in html and "WAF" in html


# ---------------------------------------------------------------------------
# 页面解析
# ---------------------------------------------------------------------------

def parse_home(html):
    """从首页 HTML 读登录态、昵称、签到状态、签到统计和钱包余额。"""
    d = {
        "logged_in": 'data-logged-in="true"' in html,
        "username": "",
        "signed": "今日签到已完成" in html,
        "signed_count": None,
        "sign_count": None,
        "month_reward": None,
        "wallet": None,
    }
    m = re.search(r'<span class="p-navgroup-linkText">([^<]+)</span>', html)
    if m:
        d["username"] = m.group(1).strip()
    m = re.search(r"今日已有\s*<strong>\s*(\d+)\s*</strong>\s*人签到", html)
    if m:
        d["signed_count"] = int(m.group(1))
    m = re.search(r"签到次数</span>\s*<span class=\"mjc-stat-value\">\s*([\d,]+)", html)
    if m:
        d["sign_count"] = int(m.group(1).replace(",", ""))
    m = re.search(r"本月奖励</span>\s*<span class=\"mjc-stat-value\">\s*([\d,.]+)\s*金粒", html)
    if m:
        d["month_reward"] = _num(m.group(1))
    m = re.search(r"<dt>\s*金粒\s*</dt>\s*<dd>\s*([\d,.]+)\s*金粒", html)
    if m:
        d["wallet"] = _num(m.group(1))
    return d


def cookie_uid(cfg):
    """从 xf_user Cookie 里取当前账号 UID（xf_user 形如 136214%2C...）。"""
    raw = (cfg.get("cookies") or {}).get("xf_user") or ""
    try:
        raw = urllib.parse.unquote(str(raw))
    except Exception:
        pass
    m = re.match(r"^\s*(\d+)", raw)
    return int(m.group(1)) if m else None


def parse_member(html):
    """从个人主页 HTML 读资料栏（<dt>标签</dt><dd>值</dd>）。

    返回 {fields: [(标签, 值)], online, joined, messages, ...}，
    读不到的键不出现，调用方按存在与否显示。
    """
    import html as _h
    d = {"fields": []}
    seen = set()
    kmap = {
        "在线时长": "online",
        "注册时间": "joined", "注册日期": "joined", "加入日期": "joined", "注册": "joined",
        "消息": "messages", "帖子": "messages", "帖子数": "messages",
        "资源": "resources", "获赞": "likes", "分": "points", "积分": "points",
        "紫水晶": "crystals", "钻石": "diamonds", "勋章": "medals",
    }
    for m in re.finditer(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", html, re.S):
        label = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip()
        value = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        if not label or not value or len(label) > 12 or len(value) > 80:
            continue
        if label.startswith("最后浏览"):
            continue
        if label not in seen:
            seen.add(label)
            d["fields"].append((label, value))
        key = kmap.get(label)
        if key and key not in d:
            if key in ("crystals", "diamonds") and value.endswith(label):
                value = value[:-len(label)].strip()
            d[key] = value
    m = re.search(r'<h1[^>]*class="[^"]*username[^"]*"[^>]*>(.*?)</h1>', html, re.S)
    if m:
        d["username"] = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", "", m.group(1)))).strip()
    return d


def fetch_profile(client, cfg):
    """拉当前账号的个人主页资料；拿不到（WAF / 改版 / 无 UID）返回 {}，不影响主流程。"""
    uid = cookie_uid(cfg)
    if not uid:
        return {}
    try:
        st, html = client.get(f"/members/{uid}/")
        if is_waf(st, html) or st != 200:
            return {}
        return parse_member(html)
    except WafBlocked:
        return {}
    except Exception:
        return {}


def parse_bank(html):
    """从银行页读存款、日利率、上次结息时间和钱包余额。"""
    d = {"deposit": None, "rate": None, "last_interest": None, "wallet": None}
    m = re.search(r"当前存款</label>.*?</dt>\s*<dd>\s*([\d,.]+)\s*金粒", html, re.S)
    if m:
        d["deposit"] = _num(m.group(1))
    m = re.search(r"每日利息</label>.*?</dd>", html, re.S)
    if m:
        mm = re.search(r"([\d.]+)\s*%", m.group(0))
        if mm:
            d["rate"] = float(mm.group(1))
    m = re.search(r"上次收取：.*?<time[^>]*title=\"([^\"]+)\"", html, re.S)
    if m:
        d["last_interest"] = m.group(1)
    m = re.search(r"<dt>\s*金粒\s*</dt>\s*<dd>\s*([\d,.]+)\s*</dd>", html)
    if m:
        d["wallet"] = _num(m.group(1))
    return d


def parse_tx(html, limit=10):
    """从金粒流水页读最近 limit 条记录：事件名、金额（带正负）、时间。"""
    out = []
    for m in re.finditer(r'<tr class="dataList-row[^"]*">(.*?)</tr>', html, re.S):
        row = m.group(1)
        if "dataList-row--header" in row:
            continue
        tm = re.search(r'<a href="/credits/transactions/[^"]+"[^>]*>([^<]+)</a>', row)
        am = re.search(r"([+-][\d,.]+)\s*金粒", row)
        if not (tm and am):
            continue
        tim = re.search(r'<span class="dataList-secondRow">\s*([^<]+?)\s*</span>', row)
        out.append({
            "event": tm.group(1).strip(),
            "amount": _num(am.group(1)),
            "time": tim.group(1).strip() if tim else "",
        })
        if len(out) >= limit:
            break
    return out


def _form_fields(form_html):
    """从一段表单 HTML 里抽出所有带 name 的 input / submit button 字段。"""
    fields = []
    for im in re.finditer(r"<input\b[^>]*>|<button\b[^>]*>", form_html):
        tag = im.group(0)
        nm = re.search(r'name="([^"]+)"', tag)
        if not nm:
            continue
        if tag.startswith("<button") and 'type="submit"' not in tag:
            continue
        vm = re.search(r'value="([^"]*)"', tag)
        fields.append((nm.group(1), vm.group(1) if vm else ""))
    return fields


def find_form(html, class_keyword=None, action_keyword=None):
    """返回 (action, fields) 或 None。"""
    for fm in re.finditer(r"<form\b[^>]*>", html):
        tag = fm.group(0)
        if class_keyword and class_keyword not in tag:
            continue
        start = fm.end()
        end = html.find("</form>", start)
        if end < 0:
            continue
        inner = html[start:end]
        if action_keyword and action_keyword not in (tag + inner[:400]):
            continue
        action = ""
        am = re.search(r'action="([^"]*)"', tag)
        if am:
            action = am.group(1)
        fields = _form_fields(inner)
        if not any(k == "_xfToken" for k, _ in fields):
            cm = re.search(r'data-csrf="([^"]+)"', html)
            if cm:
                fields.append(("_xfToken", cm.group(1)))
        return action, fields
    return None


# ---------------------------------------------------------------------------
# 业务动作（不带动画，CLI / 面板 / 守护进程共用）
# ---------------------------------------------------------------------------

def fetch_home(client):
    """拉首页并解析；WAF / 未登录 / HTTP 错误分别抛对应异常。"""
    status, html = client.get("/")
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError(f"首页返回 HTTP {status}")
    snap = parse_home(html)
    if not snap["logged_in"]:
        raise NotLoggedIn()
    return html, snap


def current_wallet(client):
    """读一次首页，返回当前钱包金粒数。"""
    _, snap = fetch_home(client)
    return snap.get("wallet")


def do_signin(client, home_html, snap):
    """返回 (did_sign, snap_after)。已签过则 did_sign=False。"""
    if snap.get("signed"):
        return False, snap

    form = find_form(home_html, class_keyword="mjc-signin-form")
    if form is None:
        form = find_form(home_html, class_keyword="mjc-clock-form")
    if form is None:
        raise RuntimeError("页面上没找到签到表单（可能论坛改版了）")

    action, fields = form
    data = dict(fields)
    url = action if action else "/"
    if url.startswith("/"):
        url = BASE + url

    human_pause(0.8, 2.4)
    status, html = client.post(url, data, headers={
        "Referer": BASE + "/",
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, html):
        raise WafBlocked()

    _, snap2 = fetch_home(client)
    if snap2.get("signed"):
        return True, snap2
    if "签到" in html and ("成功" in html or "已完成" in html):
        return True, snap2
    raise RuntimeError("提交了签到表单，但首页状态没变（可能需要更新 Cookie 或论坛改了规则）")


def bank_page_path(cfg):
    """银行页面路径（config.bank.page_path），各处统一从这里拿。"""
    return str((cfg.get("bank") or {}).get("page_path") or "/tool-shop/bank/")


def do_deposit(client, cfg, force=False):
    """把钱包里的金粒（留出 reserve）存进银行。返回 dict。

    路径全部走 config.bank：page_path / deposit_path。
    金额取整数（表单只吃整数），以存款余额的前后差判断实际存进去多少。
    force=True 时忽略 auto_deposit 开关（`deposit` 手动命令用）。
    """
    bk = cfg.get("bank") or {}
    page_path = bank_page_path(cfg)
    dep_path = str(bk.get("deposit_path") or "/tool-shop/bank/1/deposit")
    res = {"deposited": 0.0, "deposit_before": None, "deposit_after": None, "rate": None,
           "wallet_before": None, "wallet_after": None, "skipped": False}

    status, bank_html = client.get(page_path)
    if is_waf(status, bank_html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError(f"银行页返回 HTTP {status}")

    bank = parse_bank(bank_html)
    res["deposit_before"] = bank["deposit"]
    res["rate"] = bank["rate"]
    wallet = bank["wallet"]
    res["wallet_before"] = wallet

    if not force and not bk.get("auto_deposit", True):
        res["skipped"] = True
        return res

    reserve = float(bk.get("deposit_reserve", 0) or 0)
    if wallet is None:
        raise RuntimeError("银行页没解析到钱包余额")
    amount = float(int(wallet - reserve))  # 表单只吃整数
    if amount <= 0:
        res["skipped"] = True
        res["wallet_after"] = wallet
        res["deposit_after"] = bank["deposit"]
        return res

    status, dep_html = client.get(dep_path)
    if is_waf(status, dep_html):
        raise WafBlocked()
    form = find_form(dep_html, action_keyword=dep_path)
    if form is None:
        raise RuntimeError("没找到存款表单")
    action, fields = form
    data = dict(fields)
    data["points"] = f"{amount:.2f}"

    human_pause(0.8, 2.2)
    status, html = client.post(action if action else dep_path, data, headers={
        "Referer": BASE + page_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, html):
        raise WafBlocked()

    status, bank_html2 = client.get(page_path)
    if is_waf(status, bank_html2):
        raise WafBlocked()
    bank2 = parse_bank(bank_html2)
    res["deposit_after"] = bank2["deposit"]
    res["wallet_after"] = bank2["wallet"]
    if bank["deposit"] is not None and bank2["deposit"] is not None:
        moved = round(bank2["deposit"] - bank["deposit"], 2)
        res["deposited"] = moved if moved > 0 else 0.0
    return res


def get_transactions(client, cfg=None, limit=None):
    """读最近金粒流水。路径取 bank.tx_path，条数默认取 bank.tx_limit。"""
    bk = (cfg or {}).get("bank") or {}
    path = str(bk.get("tx_path") or "/credits/transactions/")
    n = int(limit or bk.get("tx_limit", 8) or 8)
    status, html = client.get(path)
    if is_waf(status, html):
        raise WafBlocked()
    return parse_tx(html, n)


# ---------------------------------------------------------------------------
# 仿真人：停顿 / 打字节奏
# ---------------------------------------------------------------------------

def human_pause(lo=0.8, hi=2.6):
    """两次操作之间随机停顿。

    实际时长 = [lo, hi] 里的随机数 × human.pause_scale；
    非彩色终端（重定向 / 测试）下缩到 0.3~0.5 倍，减少等待。
    """
    scale = float(_rt("pause_scale", 1.0) or 1.0)
    lo, hi = lo * scale, hi * scale
    if COLOR:
        time.sleep(random.uniform(lo, hi))
    else:
        time.sleep(random.uniform(lo * 0.3, hi * 0.5))


def typing_time(text):
    """按字数估一个像手机打字的时长（秒）：每字 typing_min~typing_max 秒，上限 typing_cap。"""
    tmin = float(_rt("typing_min", 0.16))
    tmax = float(_rt("typing_max", 0.32))
    cap = float(_rt("typing_cap", 14.0))
    tmin, tmax = min(tmin, tmax), max(tmin, tmax)
    return max(1.0, min(cap, len(text) * random.uniform(tmin, tmax)))


# ---------------------------------------------------------------------------
# 红包：找帖 → 找「开」表单 → 领 → 钱包前后对比
# ---------------------------------------------------------------------------

def _norm_thread(href):
    """把 /threads/xxx/post-xxx 这类链接归一到帖子首页 URL。"""
    m = re.match(r"(/threads/[^/?#]+)", href)
    if not m:
        return None
    return BASE + m.group(1) + "/"


def find_bonus_form(html):
    """帖子里有没有还能领的红包：<form action="/posts/123/openBonus">"""
    m = re.search(r'<form[^>]+action="(/posts/(\d+)/openBonus)"[^>]*>(.*?)</form>', html, re.S)
    if not m:
        return None
    inner = m.group(3)
    tm = re.search(r'name="_xfToken"[^>]*value="([^"]+)"', inner)
    if not tm:
        tm = re.search(r'value="([^"]+)"[^>]*name="_xfToken"', inner)
    if not tm:
        return None
    return {"action": m.group(1), "post_id": m.group(2), "token": tm.group(1)}


def search_threads(client, keyword):
    """站内搜索，返回帖子链接列表。"""
    st, html = client.get("/search/")
    if is_waf(st, html):
        raise WafBlocked()
    m = re.search(r'name="_xfToken"\s+value="([^"]+)"', html)
    if not m:
        return []
    human_pause(1.0, 2.6)
    st, html = client.post("/search/search", {"keywords": keyword, "_xfToken": m.group(1)},
                           headers={"Referer": BASE + "/search/"})
    if is_waf(st, html):
        raise WafBlocked()
    out = []
    for mm in re.finditer(r'href="(/threads/[^"#]+)"', html):
        u = _norm_thread(mm.group(1))
        if u and u not in out:
            out.append(u)
    return out


def forum_threads(client, forum="water", page_from=1, page_to=2, keywords=None):
    """版块列表里的主题链接（按标题关键词筛）。"""
    out = []
    seen = set()
    for p in range(int(page_from), int(page_to) + 1):
        path = f"/forums/{forum}/" if p == 1 else f"/forums/{forum}/page-{p}/"
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            continue
        for m in re.finditer(r'<a href="(/threads/[^"#]+)"[^>]*>([^<]{1,80})</a>', html):
            u = _norm_thread(m.group(1))
            title = m.group(2).strip()
            if not u or u in seen:
                continue
            if keywords and not any(k in title for k in keywords):
                continue
            seen.add(u)
            out.append((u, title))
    return out


def whats_new_threads(client, keywords, pages=2):
    """全站「最新回复」里标题带关键词的帖子。"""
    out = []
    seen = set()
    for p in range(1, max(1, int(pages)) + 1):
        path = "/whats-new/posts/" if p == 1 else f"/whats-new/posts/{p}/"
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            continue
        for m in re.finditer(r'<a href="(/threads/[^"#]+)"[^>]*>([^<]{1,80})</a>', html):
            u = _norm_thread(m.group(1))
            title = m.group(2).strip()
            if not u or u in seen:
                continue
            if keywords and not any(k in title for k in keywords):
                continue
            seen.add(u)
            out.append((u, title))
    return out


def discover_red_threads(client, cfg, state=None, deadline=None):
    """全站撒网：最新回复 + 关键词搜索 + 水区历史页轮转，返回 {url: title}。

    三路来源分别由 red_packet.sources.{whats_new,search,forum_pages} 控制；
    任何一路被 WAF 拦都直接上抛，其他异常只跳过该路。
    搜索关键词和版块游标存在 state 里，每轮往后挪，逐步翻遍全站。
    deadline 是 time.time() 的时间戳，到点就停止往后翻，返回已经拿到的候选。
    """
    rp = cfg.get("red_packet", {})
    kws = list(rp.get("keywords") or ["红包"])
    title_kws = list(rp.get("title_keywords") or ["红包"])
    src = rp.get("sources") or {}
    forum = str(rp.get("forum") or "water")
    cands = {}

    def late():
        return deadline is not None and time.time() >= deadline

    # 1) 全站最新回复里标题带关键词的（新红包基本都在这）
    if src.get("whats_new", True) and not late():
        try:
            for u, t in whats_new_threads(client, title_kws, pages=int(rp.get("whats_new_pages", 2) or 2)):
                cands.setdefault(u, t)
                if late():
                    break
        except WafBlocked:
            raise
        except Exception:
            pass

    # 2) 全站搜索：每轮换一个关键词（省请求，也避开搜索冷却）
    st_s = state if state is not None else {}
    if src.get("search", True) and kws and not late():
        cur = int(st_s.get("search_cursor", 0) or 0)
        kw = kws[cur % len(kws)]
        st_s["search_cursor"] = cur + 1
        try:
            for u in search_threads(client, kw):
                cands.setdefault(u, "")
        except WafBlocked:
            raise
        except Exception:
            pass

    # 3) 水区历史页轮转：很早发但没领完的红包也能翻出来
    if src.get("forum_pages", True) and not late():
        cur = int(st_s.get("forum_cursor", 1) or 1)
        per = int(rp.get("forum_pages_per_scan", 3) or 3)
        total = max(1, int(rp.get("forum_total_pages", 40) or 40))
        moved = 0
        for i in range(per):
            if late():
                break
            pg = ((cur - 1 + i) % total) + 1
            try:
                for u, t in forum_threads(client, forum, pg, pg, title_kws):
                    cands.setdefault(u, t)
                    if late():
                        break
            except WafBlocked:
                raise
            except Exception:
                pass
            moved += 1
        if moved >= per:
            st_s["forum_cursor"] = ((cur - 1 + per) % total) + 1
        else:
            st_s["forum_cursor"] = ((cur - 1 + moved) % total) + 1

    return cands


def claim_red_packet(client, claim, thread_url, message):
    """点「开」。返回 (ok, amount)。用钱包前后差判断。"""
    w0 = current_wallet(client)
    human_pause(1.2, 3.8)
    st, html = client.post(claim["action"], {"_xfToken": claim["token"], "bonus_message": message},
                           headers={"Referer": thread_url, "X-Requested-With": "XMLHttpRequest"})
    if is_waf(st, html):
        raise WafBlocked()
    w1 = current_wallet(client)
    if w0 is None or w1 is None:
        return False, 0.0
    amt = round(w1 - w0, 2)
    return (amt > 0), max(amt, 0.0)


def _thread_title(html):
    """从 <title> 提帖子标题：去掉「| MineBBS 我的世界中文论坛」后缀和「闲聊 - 」前缀。"""
    m = re.search(r"<title>\s*(.*?)\s*</title>", html, re.S)
    if not m:
        return ""
    t = re.sub(r"\s+", " ", m.group(1)).strip()
    t = re.sub(r"\s*[|\-–—]\s*MineBBS\s*(?:我的世界中文论坛)?\s*$", "", t).strip()
    t = re.sub(r"^闲聊\s*-\s*", "", t).strip()
    try:
        import html as _h
        t = _h.unescape(t)
    except Exception:
        pass
    return t


def scan_red_packets(client, cfg, state, limit=None, on_msg=None):
    """巡检一轮红包。返回 {scanned, claimed:[{url,title,amount}], earned, skipped, elapsed, timed_out}

    流程：discover_red_threads 撒网 → 过滤掉 recheck_hours 内看过的帖 →
    逐个打开找 openBonus 表单 → 提交并对比钱包差额。
    limit 不传时取 red_packet.max_threads_per_scan。
    单轮总时长受 red_packet.scan_timeout_seconds 限制（默认 60 秒，0 = 不限），
    到点就把 timed_out 置 True 收工，不会一直翻下去。
    """
    rp = cfg.get("red_packet", {})
    res = {"scanned": 0, "claimed": [], "earned": 0.0, "skipped": 0,
           "elapsed": 0.0, "timed_out": False}
    if not rp.get("enabled", True):
        res["disabled"] = True
        return res

    started = time.time()
    budget = float(rp.get("scan_timeout_seconds", 60) or 0)
    scan_deadline = started + budget if budget > 0 else None

    def late():
        return scan_deadline is not None and time.time() >= scan_deadline

    checked = state.setdefault("red_checked", {})
    now = started
    # 清理太老的已检查记录，state 不会越滚越大（checked_keep_days=0 时不清）
    keep_days = float(rp.get("checked_keep_days", 30) or 0)
    if keep_days > 0:
        cutoff = now - keep_days * 86400
        checked = {u: t for u, t in checked.items() if float(t or 0) >= cutoff}
        state["red_checked"] = checked

    cands = discover_red_threads(client, cfg, state, deadline=scan_deadline)
    limit = int(limit or rp.get("max_threads_per_scan", 16) or 16)
    recheck = float(rp.get("recheck_hours", 6) or 6) * 3600
    claimed_keep = max(1, int(rp.get("claimed_keep", 200) or 200))
    tried = 0
    for url in list(cands.keys()):
        if tried >= limit:
            break
        if late():
            res["timed_out"] = True
            break
        try:
            last = float(checked.get(url, 0) or 0)
        except Exception:
            last = 0
        if now - last < recheck:
            continue
        tried += 1
        res["scanned"] += 1
        try:
            human_pause(1.0, 2.8)
            if late():
                res["scanned"] -= 1
                res["timed_out"] = True
                break
            st, html = client.get(url)
            if is_waf(st, html):
                raise WafBlocked()
            if st != 200:
                continue
            checked[url] = now
            claim = find_bonus_form(html)
            if not claim:
                continue
            title = _thread_title(html)
            human_pause(1.5, 4.5)
            if late():
                res["scanned"] -= 1
                res["timed_out"] = True
                break
            msgs = rp.get("claim_message") or ["感谢楼主的红包！"]
            msg = random.choice(msgs)
            ok, amt = claim_red_packet(client, claim, url, msg)
            if ok:
                item = {"url": url, "title": title or url, "amount": amt}
                res["claimed"].append(item)
                res["earned"] = round(res["earned"] + amt, 2)
                state.setdefault("red_claimed", []).append(
                    {"ts": int(time.time()), "url": url, "title": item["title"], "amount": amt})
                state["red_claimed"] = state["red_claimed"][-claimed_keep:]
                if on_msg:
                    on_msg(f"领到 {amt:,.2f} 金粒 · {item['title'][:18]}")
            else:
                res["skipped"] += 1
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            res.setdefault("errors", []).append(str(e))
    res["elapsed"] = round(time.time() - started, 1)
    if scan_deadline is not None and time.time() >= scan_deadline:
        res["timed_out"] = True
    return res


# ---------------------------------------------------------------------------
# 官方水楼回帖
# ---------------------------------------------------------------------------

def do_water_reply(client, cfg, state, force=False):
    """去官方水楼回一帖。返回 {ok/skipped, message, reason}

    限制：water_reply.daily_max（每天最多几帖）和 min_gap_hours（两次最小间隔），
    force=True 时无视这两条。语料从 water_reply.messages 里随机挑，避开 recently used。
    """
    wr = cfg.get("water_reply", {})
    if not wr.get("enabled", True) and not force:
        return {"skipped": True, "reason": "水楼回帖已在设置里关掉"}
    today = time.strftime("%Y-%m-%d")
    dates = state.setdefault("water_dates", [])
    # 只留这个月的记录
    dates[:] = [d for d in dates if isinstance(d, str) and d[:7] == today[:7]][-40:]
    if not force:
        if dates.count(today) >= int(wr.get("daily_max", 1) or 1):
            return {"skipped": True, "reason": "今天水楼已经回过帖了"}
        gap = float(wr.get("min_gap_hours", 4) or 4) * 3600
        if time.time() - float(state.get("water_last", 0) or 0) < gap:
            return {"skipped": True, "reason": "离上次回帖还没隔够时间"}

    thread = wr.get("thread", "minebbs.1632")
    st, html = client.get(f"/threads/{thread}/latest")
    if is_waf(st, html):
        raise WafBlocked()
    if st != 200:
        raise RuntimeError(f"水楼打不开 HTTP {st}")

    m = re.search(r'<form[^>]+action="([^"]+/add-reply)"[^>]*>', html)
    if not m:
        raise RuntimeError("水楼页没找到回复表单（可能论坛改版了）")
    action = m.group(1)
    end = html.find("</form>", m.end())
    inner = html[m.end():end if end > 0 else len(html)]
    fields = dict(_form_fields(inner))
    if "_xfToken" not in fields:
        tm = re.search(r'data-csrf="([^"]+)"', html)
        if tm:
            fields["_xfToken"] = tm.group(1)
        else:
            raise RuntimeError("回帖表单缺 _xfToken")

    used_keep = max(1, int(wr.get("used_keep", 20) or 20))
    messages = [str(x) for x in (wr.get("messages") or WATER_REPLIES) if str(x).strip()] or WATER_REPLIES
    used = state.get("water_used", [])[-used_keep:]
    cand = [x for x in messages if x not in used] or messages
    msg = random.choice(cand)
    fields["message"] = msg

    # 先停留片刻再输入文字，节奏接近真人
    human_pause(1.5, 3.5)
    time.sleep(typing_time(msg))
    st, html = client.post(action, fields, headers={
        "Referer": BASE + f"/threads/{thread}/",
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(st, html):
        raise WafBlocked()

    ok = msg[:10] in html
    err = ""
    if not ok:
        em = re.search(r'blockMessage--error[^>]*>(.*?)</div>', html, re.S)
        if em:
            err = re.sub(r"<[^>]+>", " ", em.group(1))
            err = re.sub(r"\s+", " ", err).strip()
    if ok:
        dates.append(today)
        state["water_last"] = time.time()
        used.append(msg)
        state["water_used"] = used[-used_keep:]
    return {"ok": ok, "message": msg, "error": err}


# ---------------------------------------------------------------------------
# 在线时长挂机
# ---------------------------------------------------------------------------
# MineBBS 的在线时长（个人主页「在线时长」那一栏）按「相邻两次访问的间隔」累计：
# 两次访问的间隔只要没有超出论坛的在线判定窗口（XenForo 默认 15 分钟），
# 整段间隔都算在线；超出窗口就不再算（默认 3–6 分钟一次心跳，留了很大余量）。
# 所以挂机不需要保持长连接——每隔几分钟带着 Cookie 访问一个页面就行，
# 默认模式（always）全天不断，像一直挂在网站上一样。

def online_mode(cfg):
    """取 online.mode 的规范值：只有 'schedule' 走计划模式，其余都当 'always'。"""
    on = cfg.get("online") or {}
    return "schedule" if str(on.get("mode") or "always").strip().lower() == "schedule" else "always"


def _fmt_span(sec):
    """秒数 → 人话：「2 小时 15 分」「45 分钟」「30 秒」。"""
    sec = max(0, int(round(float(sec))))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    if h:
        return f"{h} 小时" + (f" {m} 分" if m else "")
    if m:
        return f"{m} 分钟"
    return f"{s} 秒"


def _fmt_clock(ts, now=None):
    """时间戳 → 「HH:MM」；不是今天就带上日期（明天 HH:MM / 12-27 08:00）。"""
    if not ts:
        return "—"
    now = time.time() if now is None else float(now)
    dt = datetime.fromtimestamp(float(ts))
    nd = datetime.fromtimestamp(now)
    if dt.date() == nd.date():
        return dt.strftime("%H:%M")
    if (dt.date() - nd.date()).days == 1:
        return "明天 " + dt.strftime("%H:%M")
    return dt.strftime("%m-%d %H:%M")


def online_window(cfg, now=None):
    """根据 online 配置判断此刻该不该在线，并给出当前阶段的时间。

    返回 dict：
      online       bool          此刻是否在线（该不该发心跳）
      mode         "always" | "schedule"
      reason       str           给人看的一句话
      phase_end    float | None  当前阶段（在线段 / 休息段）结束的时间戳
      next_online  float | None  下次上线时间戳（休息段才有）

    schedule 模式以 start_time 为锚点：
      repeat=True   周期 = online_minutes + offline_minutes，循环「上线 → 下线 → 再上线」；
      repeat=False  每天只有 start_time 起 online_minutes 分钟在线，下线后当天不再上。
    """
    on = cfg.get("online") or {}
    now = time.time() if now is None else float(now)
    mode = online_mode(cfg)
    if mode == "always":
        return {"online": True, "mode": mode, "reason": "一直在线（不下线）",
                "phase_end": None, "next_online": None}

    start_min = _min_of(on.get("start_time") or "07:00")
    online_s = max(60.0, float(on.get("online_minutes", 120) or 120) * 60.0)
    offline_s = max(0.0, float(on.get("offline_minutes", 30) or 30) * 60.0)
    repeat = bool(on.get("repeat", True))
    # 锚点：最近一次已经到来的 start_time（今天还没到就取昨天的）
    dt = datetime.fromtimestamp(now)
    anchor = dt.replace(hour=start_min // 60, minute=start_min % 60, second=0, microsecond=0)
    if anchor > dt:
        anchor -= timedelta(days=1)
    elapsed = (dt - anchor).total_seconds()

    if repeat and offline_s <= 0:          # 没有休息时间：从 start_time 起一直在线
        return {"online": True, "mode": mode, "reason": "一直在线（每段休息 0 分钟）",
                "phase_end": None, "next_online": None}

    if repeat:
        period = online_s + offline_s
        pos = elapsed % period
        if pos < online_s:
            end = now + (online_s - pos)
            return {"online": True, "mode": mode,
                    "reason": f"在线中（{_fmt_clock(end, now)} 下线，休息 {_fmt_span(offline_s)} 后再上）",
                    "phase_end": end, "next_online": None}
        nxt = now + (period - pos)
        return {"online": False, "mode": mode,
                "reason": f"下线休息中（{_fmt_clock(nxt, now)} 再上线）",
                "phase_end": nxt, "next_online": nxt}

    # repeat=False：每天只挂一段
    if elapsed < online_s:
        end = (anchor + timedelta(seconds=online_s)).timestamp()
        return {"online": True, "mode": mode,
                "reason": f"在线中（{_fmt_clock(anchor.timestamp(), now)} 上线，"
                          f"{_fmt_clock(end, now)} 下线，今天不再上）",
                "phase_end": end, "next_online": None}
    nxt = (anchor + timedelta(days=1)).timestamp()
    return {"online": False, "mode": mode,
            "reason": f"已下线（{_fmt_clock(nxt, now)} 再上线）",
            "phase_end": nxt, "next_online": nxt}


def next_online_beat(cfg, now=None):
    """下一次心跳的时间戳：now + heartbeat_min~heartbeat_max 分钟，再加 ±jitter 秒抖动。"""
    on = cfg.get("online") or {}
    lo = max(0.5, float(on.get("heartbeat_min", 3) or 3))
    hi = max(lo, float(on.get("heartbeat_max", 6) or 6))
    sec = random.uniform(lo, hi) * 60.0
    jitter = max(0.0, float(on.get("jitter_seconds", 20) or 0))
    if jitter > 0:
        sec += random.uniform(-jitter, jitter)
    now = time.time() if now is None else float(now)
    return now + max(15.0, sec)


def online_due(cfg, state, now=None):
    """守护循环用：现在是不是该发下一次在线心跳了。"""
    on = cfg.get("online") or {}
    if not on.get("enabled", True):
        return False
    now = time.time() if now is None else float(now)
    if not online_window(cfg, now)["online"]:
        return False
    return now >= float(state.get("online_next") or 0)


def do_online_beat(client, cfg, state, now=None):
    """发一次在线心跳：访问 online.paths 里轮到的那个页面，让论坛把这次访问算作在线。

    返回 dict：{ok, path, status, at, next_beat, beats, error?}
      ok=False 只表示「没成功但不算致命」（如 HTTP 非 200），已将
      state['online_next'] 推到 retry_minutes 之后，避免空转。
      被雷池 WAF 拦 / 登录态失效则照常抛 WafBlocked / NotLoggedIn，
      由调用方决定退避并重试。
    """
    on = cfg.get("online") or {}
    paths = [str(p) for p in (on.get("paths") or ["/"]) if str(p).strip()] or ["/"]
    cur = int(state.get("online_cursor") or 0) % len(paths)
    path = paths[cur]

    st, html = client.get(path)
    if is_waf(st, html):
        raise WafBlocked("在线心跳被 WAF 拦截")
    done = time.time() if now is None else float(now)
    if st != 200:
        retry_s = max(1.0, float(on.get("retry_minutes", 10) or 10)) * 60.0
        state["online_next"] = done + retry_s
        return {"ok": False, "path": path, "status": st, "at": done,
                "next_beat": state["online_next"], "beats": int(state.get("online_beats") or 0),
                "error": f"HTTP {st}"}
    # 不登录的游客访问不算账号在线：页面 <html> 标签上有 data-logged-in
    if 'data-logged-in="false"' in html and 'data-logged-in="true"' not in html:
        raise NotLoggedIn("在线心跳时发现登录态失效")

    state["online_cursor"] = (cur + 1) % len(paths)
    state["online_last"] = done
    state["online_beats"] = int(state.get("online_beats") or 0) + 1
    state["online_next"] = next_online_beat(cfg, done)
    return {"ok": True, "path": path, "status": st, "at": done,
            "next_beat": state["online_next"], "beats": state["online_beats"]}


# ---------------------------------------------------------------------------
# 每日总流程（CLI / 面板 / 守护进程 共用）
# ---------------------------------------------------------------------------

def run_daily(cfg, state, emit=None, want_scan=True, want_water=True):
    """签到 → 红包 → 水楼 → 存银行 → 在线心跳。返回战报 dict。"""
    emit = emit or (lambda s: None)
    rep = {
        "username": None, "signed": False, "sign_earned": 0.0,
        "red_earned": 0.0, "red_claimed": [], "red_scanned": 0,
        "red_timed_out": False, "red_elapsed": 0.0,
        "water": None, "deposited": 0.0, "deposit_after": None,
        "rate": None, "wallet_after": None, "online": None,
        "date": time.strftime("%Y-%m-%d"), "ts": int(time.time()),
    }
    client = MineBBS(cfg)
    html, snap = fetch_home(client)
    rep["username"] = snap.get("username")
    sign_reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
    if snap.get("signed"):
        emit("今日已签到")
    else:
        did, snap = do_signin(client, html, snap)
        rep["signed"] = bool(did)
        rep["sign_earned"] = sign_reward if did else 0.0
        emit(f"签到成功 +{sign_reward:g} 金粒" if did else "今日已签到")

    if want_scan and cfg.get("red_packet", {}).get("enabled", True):
        human_pause(1.0, 3.0)
        rr = scan_red_packets(client, cfg, state, on_msg=emit)
        rep["red_earned"] = rr.get("earned", 0.0)
        rep["red_claimed"] = rr.get("claimed", [])
        rep["red_scanned"] = rr.get("scanned", 0)
        rep["red_timed_out"] = bool(rr.get("timed_out"))
        rep["red_elapsed"] = rr.get("elapsed", 0.0)
        if rr.get("timed_out"):
            emit("红包巡检到时间上限，先收工（本轮%s）" % ("已领 %d 个" % len(rep["red_claimed"]) if rep["red_claimed"] else "没找到红包"))

    if want_water and cfg.get("water_reply", {}).get("enabled", True):
        human_pause(1.0, 2.6)
        try:
            rep["water"] = do_water_reply(client, cfg, state)
            if rep["water"].get("skipped"):
                emit("水楼：" + str(rep["water"].get("reason")))
            elif rep["water"].get("ok"):
                emit("水楼回帖成功")
            else:
                emit("水楼回帖失败：" + str(rep["water"].get("error") or "未知"))
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            rep["water"] = {"ok": False, "error": str(e)}
            emit(f"水楼出错：{e}")

    if (cfg.get("bank") or {}).get("auto_deposit", True):
        human_pause(0.8, 2.2)
        bk = do_deposit(client, cfg)
        rep["deposited"] = bk.get("deposited", 0.0)
        rep["deposit_after"] = bk.get("deposit_after")
        rep["wallet_after"] = bk.get("wallet_after")
        rep["rate"] = bk.get("rate")
        if rep["deposited"] > 0:
            emit(f"存入银行 {rep['deposited']:,.2f} 金粒")
        else:
            emit("银行：钱包没余额可存")

    # 在线时长挂机：发一次心跳（失败不影响当天其他结果）
    if (cfg.get("online") or {}).get("enabled", True) and online_window(cfg)["online"]:
        human_pause(0.5, 1.5)
        try:
            bt = do_online_beat(client, cfg, state)
            rep["online"] = bool(bt.get("ok"))
            if bt.get("ok"):
                emit(f"在线心跳 ✓（{bt.get('path')}）")
            else:
                emit(f"在线心跳失败：{bt.get('error') or bt.get('status')}")
        except Exception as e:  # noqa
            rep["online"] = False
            emit(f"在线心跳没成：{e}")

    client.sync_cookies()
    if rep.get("wallet_after") is None:
        rep["wallet_after"] = snap.get("wallet")
    state["last_daily"] = time.time()
    state["last_daily_date"] = rep["date"]
    append_history({
        "ts": rep["ts"], "date": rep["date"],
        "signed": rep["signed"], "red_earned": rep["red_earned"],
        "deposited": rep["deposited"], "deposit_after": rep["deposit_after"],
        "water": bool(rep["water"] and rep["water"].get("ok")),
    })
    return rep


# ---------------------------------------------------------------------------
# 动画小件
# ---------------------------------------------------------------------------

SPIN_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def _clear_line():
    """清掉当前行（配合 \\r 覆盖转圈 / 逐步动画）。"""
    sys.stdout.write("\r\033[2K")
    sys.stdout.flush()


def scan_spin_label(cfg):
    """红包巡检转圈文案：把单轮时间上限一起标出来。"""
    lim = float((cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0)
    return "最多 %g 秒，到点自动收工" % lim if lim else "不限时"


def spin(label, fn):
    """在转圈动画里跑 fn()；返回 fn 的返回值。非 TTY 直接跑。label 可以是函数。"""
    if not sys.stdout.isatty():
        return fn()
    result = {}
    error = {}

    def work():
        """在后台线程里执行 fn，把结果或异常放进闭包字典交给主线程。"""
        try:
            result["v"] = fn()
        except BaseException as e:  # noqa
            error["e"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    i = 0
    t0 = time.time()
    while t.is_alive():
        fr = SPIN_FRAMES[i % len(SPIN_FRAMES)]
        text = label() if callable(label) else label
        sys.stdout.write("\r\033[2K  " + fg(fr, GOLD) + " " + str(text) + dim(f"  {time.time() - t0:.1f}s"))
        sys.stdout.flush()
        i += 1
        time.sleep(0.08)
    _clear_line()
    if "e" in error:
        raise error["e"]
    return result.get("v")


def step_ok(text, detail=""):
    """一行绿色 ✓ 回执；TTY 下带 · → • → ✓ 的小动画。"""
    if sys.stdout.isatty():
        for ch in ("·", "•", "✓"):
            sys.stdout.write("\r\033[2K  " + fg(ch, GREEN) + " " + text + ("  " + dim(detail) if detail else ""))
            sys.stdout.flush()
            time.sleep(0.06)
        sys.stdout.write("\n")
    else:
        say(f"  ✓ {text} {detail}".rstrip())


def step_fail(text, detail=""):
    """一行红色 ✘ 回执。"""
    _clear_line()
    say("  " + fg("✘", RED) + " " + text + ("  " + dim(detail) if detail else ""))


def count_up(prefix, value, suffix, duration=0.55):
    """数字滚动动画（终端下从 0 滚到 value）；非 TTY 直接打印结果。"""
    if not sys.stdout.isatty() or duration <= 0:
        say(f"  {prefix}{value:,.2f}{suffix}")
        return
    steps = 16
    for i in range(steps + 1):
        v = value * i / steps
        sys.stdout.write("\r\033[2K  " + prefix + fg(f"{v:,.2f}", GOLD) + suffix)
        sys.stdout.flush()
        time.sleep(duration / steps)
    sys.stdout.write("\n")


def screen_clear():
    """清屏（含回滚缓冲区）并把光标挪到左上角。"""
    sys.stdout.write("\033[3J\033[2J\033[H")
    sys.stdout.flush()


def fmt_money(v):
    """金粒数格式化：千分位 + 两位小数，None 显示 —。"""
    if v is None:
        return "—"
    return f"{v:,.2f}"


def fmt_ts(ts):
    """时间戳 → 「今天 08:25 / 明天 08:25 / 12-26 08:25」。"""
    if not ts:
        return "—"
    try:
        dt = datetime.fromtimestamp(float(ts))
    except Exception:
        return "—"
    d = (dt.date() - datetime.now().date()).days
    if d == 0:
        pre = "今天"
    elif d == 1:
        pre = "明天"
    elif d == -1:
        pre = "昨天"
    else:
        pre = dt.strftime("%m-%d")
    return f"{pre} {dt.strftime('%H:%M')}"


def _tail(path, n=5):
    """读文件最后 n 行（读不到就返回空列表）。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return [x.rstrip("\n") for x in f.readlines()[-n:]]
    except Exception:
        return []


def onoff(b):
    """布尔开关 → 绿色的「开」/ 红色的「关」。"""
    return fg("开", GREEN) if b else fg("关", RED)


# ---------------------------------------------------------------------------
# 键盘输入
# ---------------------------------------------------------------------------

def read_key(timeout=None):
    """读一个键：up / down / enter / esc / 其他字符。timeout 秒没按返回 None。"""
    if os.name == "nt":
        import msvcrt
        t0 = time.time()
        while True:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    ch2 = msvcrt.getwch()
                    return {"H": "up", "P": "down"}.get(ch2, "")
                if ch in ("\r", "\n"):
                    return "enter"
                if ch == "\x1b":
                    return "esc"
                if ch == "\x03":
                    raise KeyboardInterrupt
                return ch.lower()
            if timeout is not None and time.time() - t0 > timeout:
                return None
            time.sleep(0.05)

    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)

    def _rd1():
        """从 stdin 读 1 个字节并按 UTF-8 解码（转义序列逐字节读）。"""
        return os.read(fd, 1).decode("utf-8", "ignore")

    try:
        tty.setraw(fd)
        if timeout is not None:
            r, _, _ = select.select([fd], [], [], timeout)
            if not r:
                return None
        ch = _rd1()
        if ch == "\x1b":
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                seq = _rd1()
                if seq == "[":
                    r2, _, _ = select.select([fd], [], [], 0.05)
                    if r2:
                        ch2 = _rd1()
                        return {"A": "up", "B": "down", "C": "right", "D": "left"}.get(ch2, "")
                if seq == "O":
                    r2, _, _ = select.select([fd], [], [], 0.05)
                    if r2:
                        ch2 = _rd1()
                        return {"A": "up", "B": "down"}.get(ch2, "")
            return "esc"
        if ch in ("\r", "\n"):
            return "enter"
        if ch == "\x03":
            raise KeyboardInterrupt
        return ch.lower()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


# ---------------------------------------------------------------------------
# 交互面板
# ---------------------------------------------------------------------------

MENU = [
    ("一键执行", "签到·红包·存钱"),
    ("红包巡检", "搜帖领红包"),
    ("水楼回帖", "官方水楼一帖"),
    ("账户概览", "余额·利息·流水"),
    ("全自动守护", "开关·日志"),
    ("在线挂机", "挂着刷在线时长"),
    ("更新 Cookie", "换新 cookie"),
    ("偏好设置", "改参数"),
    ("退出", ""),
]



def ask_yn(prompt, default=True):
    """命令行 y/n 询问：回车取 default，Ctrl+C 也返回 default。"""
    try:
        ans = input(f"  {prompt} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except Exception:
        return default
    if not ans:
        return default
    return ans in ("y", "yes", "是", "好", "1", "true")


def first_run_wizard(app):
    """第一次启动的向导：问 Cookie、问偏好、验证、保存。返回 True 表示配置成功。"""
    screen_clear()
    W = ui_width()
    say()
    say("  " + gradient("✦ 欢迎使用 MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
    say()
    say(hbox("第一次用，先把 Cookie 装上", [
        "Cookie 是浏览器登录后的“通行证”，",
        "脚本带上它才被论坛认成你。",
        "",
        "1) 浏览器登录 www.minebbs.com",
        "2) 电脑：F12 → Network → 刷新",
        "   → 点同域请求 → 复制 Request",
        "   Headers 里的 Cookie 整串",
        "3) 手机：用可看请求头的浏览器",
        "   或抓包工具抄同款 Cookie 串",
        "",
        "Cookie 存在本机 config.json(600)",
        "请求只发往 minebbs.com",
    ], W))
    say()
    say("  " + dim("把 Cookie 整串贴进来，回车确认（会完整显示出来，太长折行是正常的）"))
    try:
        raw = input("  Cookie ❯ ").strip()
    except (Exception, KeyboardInterrupt):
        return False
    if not raw:
        return False
    pairs = App.parse_cookie_string(raw)
    if not pairs:
        step_fail("没解析出 cookie", "格式应该像 xf_user=...; xf_session=...")
        app._pause()
        return False

    cfg = app.cfg
    tc = dict(cfg.get("cookies") or {})
    tc.update(pairs)
    trial = copy.deepcopy(cfg)
    trial["cookies"] = tc
    try:
        cli = MineBBS(trial)
        html, snap = spin("验证 Cookie …", lambda: fetch_home(cli))
    except WafBlocked:
        step_fail("被雷池 WAF 拦了", "Cookie 里要带上 sl_jwt_session / sl-session")
        app._pause()
        return False
    except NotLoggedIn:
        step_fail("Cookie 无效", "xf_user / xf_session 没对上")
        app._pause()
        return False
    except Exception as e:  # noqa
        step_fail("出错了", str(e)[:40])
        app._pause()
        return False

    cli.sync_cookies()
    app.cfg = trial
    app.client = cli
    app.snap = snap
    app.err = None
    say()
    step_ok("登录成功", snap.get("username") or "")
    say()
    say("  接下来几个小问题，直接回车就是默认值：")
    bk = cfg.setdefault("bank", {})
    bk["auto_deposit"] = ask_yn("1) 钱包零钱自动存银行？", True)
    try:
        ans = input("  2) 存银行时钱包留多少零钱？[0] ").strip()
        if ans:
            bk["deposit_reserve"] = max(0.0, float(ans))
    except Exception:
        pass
    cfg.setdefault("water_reply", {})["enabled"] = ask_yn("3) 去官方水楼回帖（每天≤1帖）？", True)
    cfg.setdefault("red_packet", {})["enabled"] = ask_yn("4) 自动巡检并领取帖子红包？", True)
    try:
        ans = input("  5) 每日时段 07:30 11:30（回车默认）: ").strip()
        parts = ans.replace("-", " ").replace("~", " ").split()
        if len(parts) == 2 and all(re.match(r"^\d{1,2}:\d{2}$", p) for p in parts):
            cfg.setdefault("daemon", {})["window_start"] = parts[0]
            cfg["daemon"]["window_end"] = parts[1]
    except Exception:
        pass
    save_config(cfg)
    say()
    step_ok("设置已保存", CONFIG_PATH)
    if ask_yn("6) 现在启动后台守护？", False):
        daemon_start()
        app._pause()
    return True


class App:
    """交互面板：状态卡 + 9 个菜单项 + 键盘循环。"""

    def __init__(self):
        """加载配置和状态；client / snap / bank / profile / err 等连上后再填。"""
        self.cfg = load_config()
        self.state = load_state()
        self.client = None
        self.snap = None
        self.bank = None
        self.profile = {}
        self.last_live = 0.0
        self.err = None

    # ---- 初始连接 -------------------------------------------------------
    def _apply_bank_result(self, bk):
        """把 do_deposit 的结果同步到面板缓存（钱包、存款、利率）。"""
        if not isinstance(bk, dict):
            return
        if isinstance(self.snap, dict) and bk.get("wallet_after") is not None:
            self.snap["wallet"] = bk["wallet_after"]
        b = dict(self.bank or {}) if isinstance(self.bank, dict) else {}
        if bk.get("deposit_after") is not None:
            b["deposit"] = bk["deposit_after"]
        if bk.get("wallet_after") is not None:
            b["wallet"] = bk["wallet_after"]
        if bk.get("rate") is not None:
            b["rate"] = bk["rate"]
        self.bank = b

    def _auto_sweep_bank(self):
        """面板加载 / 静默刷新时顺手把钱包闲钱存银行（开了 auto_deposit 且够 1 金粒才动）。"""
        bkcfg = self.cfg.get("bank") or {}
        if not bkcfg.get("auto_deposit", True):
            return None
        wallet = (self.bank or {}).get("wallet") if isinstance(self.bank, dict) else None
        if wallet is None and isinstance(self.snap, dict):
            wallet = self.snap.get("wallet")
        reserve = float(bkcfg.get("deposit_reserve", 0) or 0)
        if not isinstance(wallet, (int, float)) or wallet - reserve < 1:
            return None
        bk = do_deposit(self.client, self.cfg)
        self._apply_bank_result(bk)
        try:
            self.client.sync_cookies()
        except Exception:
            pass
        return bk

    def bootstrap(self):
        """连一次 MineBBS：拉首页 + 银行页，失败时把原因记在 self.err。"""
        screen_clear()
        say()
        say("  " + gradient("✦ MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
        say()
        if not self.cfg.get("cookies"):
            self.err = "no_cookie"
            return
        try:
            self.client = MineBBS(self.cfg)
            html, snap = spin("正在连接 MineBBS …", lambda: fetch_home(self.client))
            self.snap = snap
            self.err = None
            try:
                st, bh = self.client.get(bank_page_path(self.cfg))
                if not is_waf(st, bh) and st == 200:
                    self.bank = parse_bank(bh)
                    self._auto_sweep_bank()
            except WafBlocked:
                raise
            except Exception:
                pass
            self.profile = fetch_profile(self.client, self.cfg)
            self.client.sync_cookies()
            self.state = load_state()
            self.last_live = time.time()
        except WafBlocked:
            self.err = "waf"
        except NotLoggedIn:
            self.err = "login"
        except Exception as e:  # noqa
            self.err = f"error: {e}"

    def refresh_quietly(self):
        """主菜单空闲时的静默刷新：重新拉首页 / 银行 / 个人资料，失败只记原因不清屏。"""
        if not self.cfg.get("cookies"):
            return
        try:
            self.client = MineBBS(self.cfg)
            html, snap = fetch_home(self.client)
            self.snap = snap
            self.err = None
            try:
                st, bh = self.client.get(bank_page_path(self.cfg))
                if st == 200 and not is_waf(st, bh):
                    self.bank = parse_bank(bh)
                    self._auto_sweep_bank()
            except WafBlocked:
                raise
            except Exception:
                pass
            self.profile = fetch_profile(self.client, self.cfg)
            self.client.sync_cookies()
            self.state = load_state()
        except WafBlocked:
            self.err = "waf"
        except NotLoggedIn:
            self.err = "login"
        except Exception as e:  # noqa
            self.err = f"error: {e}"
        self.last_live = time.time()

    # ---- 画面 -----------------------------------------------------------
    def _status_box(self, W, compact=False):
        """主菜单上方的状态卡：账户资产 + 签到 + 在线 + 守护。

        compact=True 时压成一张不到 8 行的小卡，给行数较少的手机终端用。
        """
        if self.err == "no_cookie":
            return hbox("还没配置 Cookie", [
                "先去 www.minebbs.com 登录，把整串 cookie 贴进来：",
                "命令行也可以：",
                "  " + fg("python3 minebbs_auto.py cookie \"...\"", MINT),
                "或者直接在面板里选「更新 Cookie」。",
            ], W)
        if self.err == "waf":
            return hbox("被安全盾拦了一下", [
                "雷池 WAF 的 JS 验证过期了（cookie 里的 sl_*）。",
                "浏览器打开一次 www.minebbs.com 过验证，",
                "再选「更新 Cookie」把新 cookie 贴进来。",
            ], W)
        if self.err == "login":
            return hbox("登录态失效了", [
                "cookie 被踢了 / 过期了。",
                "选「更新 Cookie」重新贴一串。",
            ], W)
        if self.err and self.err.startswith("error"):
            return hbox("出错了", [self.err[:50]], W)
        if not self.snap:
            return ""
        s = self.snap
        b = self.bank or {}
        p = self.profile or {}
        maxw = max(10, W - 4)

        def cut(text, n=None):
            return clip(str(text), n or maxw)

        def row(left, right, color=MINT):
            l = clip(str(left), 12)
            return fg(l, color) + " · " + cut(right, max(4, maxw - dw(l) - 3))

        if compact:
            uid = cookie_uid(self.cfg)
            name = clip(s.get("username") or "已登录", 12)
            right = ("UID %d" % uid) + " · " + ("✓ 今日已签" if s.get("signed") else "○ 今日未签") if uid else (
                "✓ 今日已签" if s.get("signed") else "○ 今日未签")
            cl = [fg(name, MINT) + " · " + cut(right, max(4, maxw - dw(name) - 3))]
            wallet = s.get("wallet")
            deposit = b.get("deposit")
            if deposit is not None:
                cl.append(row("资产", f"钱包 {fmt_money(wallet)} · 银行 {fmt_money(deposit)}", GOLD))
                total = fmt_money(float(wallet) + float(deposit)) if isinstance(wallet, (int, float)) else "—"
                rate = b.get("rate") or 0
                if rate:
                    cl.append(row("利息", f"总资产 {total} · +{float(deposit) * float(rate) / 100:.2f}/天", GOLD))
                else:
                    cl.append(row("总资产", f"{total} 金粒", GOLD))
            else:
                cl.append(row("钱包", f"{fmt_money(wallet)} 金粒", GOLD))
            bits = []
            if p.get("online"):
                bits.append("在线 " + re.sub(r"\s+", "", str(p["online"])))
            if s.get("sign_count") is not None:
                bits.append("已签 " + str(s["sign_count"]) + " 次")
            if bits:
                cl.append(row("资料", " · ".join(bits), MINT))
            ds = daemon_status()
            on_cfg = self.cfg.get("online") or {}
            if not on_cfg.get("enabled", True):
                on_txt = "挂机未开"
            elif online_window(self.cfg)["online"]:
                on_txt = "挂机中"
            else:
                on_txt = "挂机休息"
            cl.append(row("状态", on_txt + " · " + ("守护运行中" if ds["running"] else "守护未启动"),
                          GREEN if ds["running"] else MINT))
            live = int((self.cfg.get("ui") or {}).get("live_refresh_seconds", 60) or 0)
            stamp = time.strftime("%H:%M:%S", time.localtime(self.last_live or time.time()))
            tail = f" · 巡检 {_fmt_clock(ds['next_scan'])}" if ds.get("next_scan") else ""
            cl.append(dim(cut(f"更新 {stamp}{tail} · " + (f"{live}s 自动" if live else "r 刷新"))))
            return hbox("今日状态", cl, W)

        uid = cookie_uid(self.cfg)
        name = s.get("username") or "已登录"
        main = [row(name, ("UID %d" % uid) if uid else "已登录", MINT)]
        wallet = s.get("wallet")
        deposit = b.get("deposit")
        if deposit is not None:
            main.append(row("钱包/银行", f"{fmt_money(wallet)} / {fmt_money(deposit)} 金粒", GOLD))
            if isinstance(wallet, (int, float)):
                main.append(row("总资产", f"{fmt_money(float(wallet) + float(deposit))} 金粒", GOLD))
            rate = b.get("rate") or 0
            if rate:
                main.append(row("每日利息", f"{rate}% · +{float(deposit) * float(rate) / 100:.2f}/天", GOLD))
        else:
            main.append(row("钱包", f"{fmt_money(wallet)} 金粒", GOLD))
        if s.get("signed"):
            t = "✓ 今日已签到"
            if s.get("signed_count"):
                t += f" · {s['signed_count']} 人已签"
            main.append(fg(cut("签到 · " + t), GREEN))
        else:
            main.append(fg(cut("签到 · ○ 今日未签"), GOLD))
        if s.get("sign_count") is not None:
            main.append(row("本月", f"{s['sign_count']} 次 · 奖励 {fmt_money(s.get('month_reward'))} 金粒", GOLD))
        if p.get("online"):
            main.append(row("资料", "在线 " + re.sub(r"\s+", "", str(p["online"])), MINT))
        community = []
        if p.get("messages"):
            community.append("发帖 " + p["messages"])
        if p.get("resources"):
            community.append("资源 " + p["resources"])
        if p.get("likes"):
            community.append("获赞 " + p["likes"])
        if community:
            main.append(row("社区", " · ".join(community), MINT))

        auto = []
        ds = daemon_status()
        on_cfg = self.cfg.get("online") or {}
        if not on_cfg.get("enabled", True):
            auto.append(dim(cut("在线 · ○ 未开启（菜单 06 开启）")))
        elif online_window(self.cfg)["online"]:
            nxt = self.state.get("online_next")
            auto.append(fg(cut("在线 · ● 挂机中" + (f" · 下次 {_fmt_clock(nxt)}" if nxt else "")), GREEN))
        else:
            win = online_window(self.cfg)
            auto.append(dim(cut("在线 · ◌ 休息中 · " + _fmt_clock(win.get("next_online")) + " 再上")))
        if ds["running"]:
            auto.append(fg(cut("守护 · ● 运行中 · 下次 " + fmt_ts(ds.get("next_daily"))), GREEN))
        else:
            auto.append(dim(cut("守护 · ○ 未启动（菜单 05 开启）")))
        if ds.get("next_scan"):
            auto.append(dim(cut("巡检 · 下次 " + fmt_ts(ds.get("next_scan")))))
        live = int((self.cfg.get("ui") or {}).get("live_refresh_seconds", 60) or 0)
        stamp = time.strftime("%H:%M:%S", time.localtime(self.last_live or time.time()))
        auto.append(dim(cut(f"更新 {stamp} · " + (f"每 {live}s 自动刷新" if live > 0 else "r 手动刷新"))))
        return hbox("账户", main, W) + "\n\n" + hbox("自动运行", auto, W)

    def draw(self, idx):
        """画主菜单一帧：整帧一次写出；完整版装不下终端时自动换紧凑卡片。"""
        cols = term_cols()
        W = ui_width()
        rows = term_rows()

        def build(compact):
            tight = compact and rows < 23
            out = []
            if not compact:
                out.append("")
            out.append("  " + gradient("✦ MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
            if not compact:
                out.append("  " + dim("签到 · 红包 · 银行 · 水楼 —— 金粒自己会长大"))
            if not tight:
                out.append("")
            box = self._status_box(W, compact=compact)
            if box:
                out.append(box)
            if not tight:
                out.append("")
            gap_base = max(dw(m[0]) for m in MENU) + 2
            for i, (label, desc) in enumerate(MENU):
                gap = " " * max(2, gap_base - dw(label))
                content = f" {i + 1:02d}  {label}{gap}{desc}"
                if i == idx:
                    out.append("  " + style(pad(content, W - 4), FG_SEL, BG_SEL, b=True))
                else:
                    out.append("  " + dim(f" {i + 1:02d}  ") + label + gap + dim(desc))
            if not compact:
                out.append("")
                h = load_history(1)
                if h:
                    last = h[-1]
                    bits = []
                    if last.get("signed"):
                        reward = float((self.cfg.get("signin") or {}).get("reward", 50) or 0)
                        bits.append(f"签到+{reward:g}")
                    if last.get("red_earned"):
                        bits.append(f"红包+{last['red_earned']:.2f}")
                    if last.get("deposited"):
                        bits.append(f"存{last['deposited']:.0f}")
                    if bits:
                        out.append("  " + dim("上次 " + str(last.get("date", "")) + "  " + " · ".join(bits)))
            hint = "↑↓ / 1-9 · Enter 确认 · r 刷新 · q 退出"
            if dw(hint) > cols - 2:
                hint = "↑↓/1-9 · Enter · r 刷新 · q 退出"
            if dw(hint) > cols - 2:
                hint = "↑↓ 选 · Enter · q 退出"
            out.append("  " + dim(clip(hint, max(8, cols - 2))))
            return out

        def height(lines):
            return sum(len(str(x).splitlines()) for x in lines)

        compact = rows < 38
        out = build(compact)
        if not compact and height(out) > rows:
            out = build(True)
        draw_frame(out)

    # ---- 动作：一键执行 --------------------------------------------------
    def action_run_all(self):
        """菜单 01：签到 → 红包巡检 → 水楼回帖 → 存银行，逐步出动画和回执。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 一键执行", GOLD, MINT) + dim("   签到 → 红包 → 水楼 → 存银行"))
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "回主菜单选「更新 Cookie」")
            self._pause()
            return
        sign_reward = float((self.cfg.get("signin") or {}).get("reward", 50) or 0)
        rep = {"signed": False, "sign_earned": 0.0, "red_earned": 0.0, "red_claimed": [],
               "red_timed_out": False, "red_elapsed": 0.0,
               "deposited": 0.0, "deposit_after": None, "rate": None, "water": None}
        try:
            html, snap = spin("① 校验登录态 …", lambda: fetch_home(self.client))
            self.snap = snap
            step_ok("① 登录态有效", snap.get("username") or "")
            if snap.get("signed"):
                step_ok("② 今日已签到", f"今日 {snap.get('signed_count') or '?'} 人已签")
            else:
                did, snap2 = spin("② 正在签到 …", lambda: do_signin(self.client, html, snap))
                self.snap = snap2
                if did:
                    step_ok("② 签到成功", f"+{sign_reward:g} 金粒 · 累计 {snap2.get('sign_count')} 次")
                    rep["signed"] = True
                    rep["sign_earned"] = sign_reward
                else:
                    step_ok("② 今日已签到")
            self.client.sync_cookies()

            if self.cfg.get("red_packet", {}).get("enabled", True):
                human_pause(0.8, 1.8)
                rr = spin(lambda: "③ 巡检红包帖 … " + scan_spin_label(self.cfg),
                          lambda: scan_red_packets(self.client, self.cfg, self.state))
                rep["red_earned"] = rr.get("earned", 0.0)
                rep["red_claimed"] = rr.get("claimed", [])
                rep["red_timed_out"] = bool(rr.get("timed_out"))
                rep["red_elapsed"] = rr.get("elapsed", 0.0)
                scan_budget = float((self.cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0)
                if rr.get("claimed"):
                    for c in rr["claimed"]:
                        step_ok("③ 领到红包", f"+{c['amount']:.2f} 金粒 · {c['title'][:16]}")
                    if rr.get("timed_out"):
                        step_ok("③ 巡检到上限", f"用时 {rr.get('elapsed', 0)} 秒，自动收工")
                elif rr.get("timed_out"):
                    step_ok("③ 红包巡检完", f"到 {scan_budget:g} 秒上限，本轮没有新红包")
                else:
                    step_ok("③ 红包巡检完", f"翻了 {rr.get('scanned', 0)} 帖，没有新的可领")

            if self.cfg.get("water_reply", {}).get("enabled", True):
                human_pause(0.8, 1.8)
                wr = spin("④ 水楼回帖 …", lambda: do_water_reply(self.client, self.cfg, self.state))
                rep["water"] = wr
                if wr.get("skipped"):
                    step_ok("④ 水楼", wr.get("reason", ""))
                elif wr.get("ok"):
                    step_ok("④ 水楼回帖", wr.get("message", "")[:16])
                else:
                    step_fail("④ 水楼回帖失败", str(wr.get("error") or "")[:20])

            if (self.cfg.get("bank") or {}).get("auto_deposit", True):
                human_pause(0.6, 1.6)
                bk = spin("⑤ 打理银行 …", lambda: do_deposit(self.client, self.cfg))
                rep["deposited"] = bk.get("deposited", 0.0)
                rep["deposit_after"] = bk.get("deposit_after")
                rep["rate"] = bk.get("rate")
                self._apply_bank_result(bk)
                if rep["deposited"] > 0:
                    step_ok("⑤ 已存银行", f"+{rep['deposited']:,.2f} → 存款 {fmt_money(rep['deposit_after'])} · 钱包 {fmt_money(bk.get('wallet_after'))}")
                else:
                    step_ok("⑤ 银行", "钱包没余额可存")

            self.client.sync_cookies()
            save_state(self.state)
            self._history(rep)
        except WafBlocked:
            step_fail("被雷池 WAF 拦了", "cookie 里的 sl_* 过期，去「更新 Cookie」")
            self.err = "waf"
            self._pause()
            return
        except NotLoggedIn:
            step_fail("登录态失效", "去「更新 Cookie」")
            self.err = "login"
            self._pause()
            return
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
            self._pause()
            return

        self._receipt(rep)
        self._pause()

    @staticmethod
    def _history(r):
        """把「一键执行」这一轮的摘要追加进 history.jsonl（失败不影响主流程）。"""
        try:
            append_history({
                "ts": int(time.time()), "date": time.strftime("%Y-%m-%d"),
                "signed": bool(r.get("signed")),
                "red_earned": r.get("red_earned", 0.0),
                "deposited": r.get("deposited", 0.0),
                "deposit_after": r.get("deposit_after"),
                "water": bool(r.get("water") and r["water"].get("ok")),
            })
        except Exception:
            pass

    @staticmethod
    def _receipt(r):
        """打印「今日战报」盒子（签到 / 红包 / 水楼 / 银行汇总）。"""
        lines = []
        sign_reward = float(r.get("sign_earned", 50.0) or 0)
        lines.append("每日签到  " + (fg(f"+{sign_reward:.2f} 金粒", GREEN) if r.get("signed") else dim("今日已签")))
        if r.get("red_claimed"):
            lines.append("红包      " + fg(f"+{r['red_earned']:.2f} 金粒", GREEN) + dim(f"（{len(r['red_claimed'])} 个）"))
        else:
            tail = " · 到点收工" if r.get("red_timed_out") else ""
            lines.append("红包      " + dim("没捡到" + tail))
        w = r.get("water")
        if w and w.get("ok"):
            lines.append("水楼回帖  " + fg("✓ 已发出", GREEN))
        elif w and w.get("skipped"):
            lines.append("水楼回帖  " + dim(w.get("reason", "跳过")))
        elif w:
            lines.append("水楼回帖  " + fg("✘ 没发出去", RED))
        if r.get("deposit_after") is not None:
            lines.append("存入银行  " + fg(f"+{r.get('deposited', 0):,.2f} 金粒", GOLD))
            lines.append(f"当前存款  {fmt_money(r['deposit_after'])} 金粒")
            if r.get("rate"):
                lines.append("明天利息  " + fg(f"+{r['deposit_after'] * r['rate'] / 100:.2f} 金粒", GOLD))
        say()
        say(hbox(f"今日战报 · {time.strftime('%m 月 %d 日')}", lines))

    # ---- 动作：红包巡检 --------------------------------------------------
    def action_scan(self):
        """菜单 02：只跑一轮红包巡检。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 红包巡检", GOLD, MINT) + dim("   搜帖 → 看有没有红包 → 点「开」"))
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "回主菜单选「更新 Cookie」")
            self._pause()
            return
        try:
            rr = spin(lambda: "正在翻帖子 … " + scan_spin_label(self.cfg),
                      lambda: scan_red_packets(self.client, self.cfg, self.state))
        except WafBlocked:
            self.err = "waf"
            step_fail("被 WAF 拦了", "更新 Cookie")
            self._pause()
            return
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
            self._pause()
            return
        save_state(self.state)
        if rr.get("claimed"):
            for c in rr["claimed"]:
                step_ok("领到红包", f"+{c['amount']:.2f} 金粒 · {c['title'][:18]}")
        say()
        lines = [
            f"翻帖      {rr.get('scanned', 0)} 个",
            f"领到      {len(rr.get('claimed', []))} 个 · " + fg(f"+{rr.get('earned', 0):.2f} 金粒", GREEN),
            f"用时      {rr.get('elapsed', 0)} 秒",
        ]
        if (self.cfg.get("bank") or {}).get("auto_deposit", True):
            try:
                bk = spin("闲钱存银行 …", lambda: do_deposit(self.client, self.cfg))
                self._apply_bank_result(bk)
                self.client.sync_cookies()
                if bk.get("deposited", 0) > 0:
                    lines.append("存银行    " + fg(f"+{bk['deposited']:,.2f} 金粒", GOLD)
                                 + f" · 钱包 {fmt_money(bk.get('wallet_after'))} · 存款 {fmt_money(bk.get('deposit_after'))}")
                elif bk.get("wallet_before") is not None:
                    lines.append("银行      " + dim(f"钱包 {fmt_money(bk.get('wallet_before'))} 金粒，留着当零钱"))
            except Exception as e:  # noqa
                lines.append(fg("银行      自动存没成：" + str(e)[:24], RED))
        if rr.get("timed_out"):
            budget = float((self.cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0)
            lines.append(fg(f"到上限    {budget:g} 秒，自动收工", GOLD))
            if not rr.get("claimed"):
                lines.append("结果      本轮没有红包")
        else:
            lines.append("上限      " + dim(f"{float((self.cfg.get('red_packet') or {}).get('scan_timeout_seconds', 60) or 0):g} 秒"))
        say(hbox("这一轮", lines))
        self._pause()

    # ---- 动作：水楼回帖 --------------------------------------------------
    def action_water(self):
        """菜单 03：只去官方水楼回一帖。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 水楼回帖", GOLD, MINT))
        say()
        say(hbox("说明", [
            "官方水楼，版规允许灌水的地方。",
            "一天最多一帖，随机挑一句日常话。",
            "会先看一会儿帖子，再慢慢打字。",
        ]))
        say()
        say("  现在回一帖？  Enter 确认 / q 取消")
        try:
            k = read_key()
        except KeyboardInterrupt:
            return
        if k not in ("enter", "\r", "\n"):
            return
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "")
            self._pause()
            return
        try:
            wr = spin("正在水楼打字 …", lambda: do_water_reply(self.client, self.cfg, self.state))
            save_state(self.state)
            if wr.get("skipped"):
                step_ok("水楼", wr.get("reason", ""))
            elif wr.get("ok"):
                step_ok("回帖成功", "「" + wr.get("message", "")[:16] + "」")
            else:
                step_fail("没发出去", str(wr.get("error") or "")[:30])
        except WafBlocked:
            self.err = "waf"
            step_fail("被 WAF 拦了", "更新 Cookie")
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
        self._pause()

    # ---- 动作：账户概览 --------------------------------------------------
    def action_overview(self):
        """菜单 04：动态账户看板 —— 定时自动刷新，q / 回车返回，r 立即刷新。"""
        screen_clear()
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "")
            self._pause()
            return
        ui_cfg = self.cfg.get("ui") or {}
        live_n = max(0, int(ui_cfg.get("live_refresh_seconds", 60) or 0))
        meta = {"tx": [], "err": ""}

        def pull(first=False):
            def work():
                cli = self.client
                html, snap = fetch_home(cli)
                self.snap = snap
                bank = {}
                try:
                    st, bh = cli.get(bank_page_path(self.cfg))
                    if st == 200 and not is_waf(st, bh):
                        bank = parse_bank(bh)
                except WafBlocked:
                    raise
                except Exception:
                    bank = self.bank or {}
                self.bank = bank
                try:
                    self._auto_sweep_bank()
                except Exception:
                    pass
                self.profile = fetch_profile(cli, self.cfg)
                try:
                    cli.sync_cookies()
                except Exception:
                    pass
                try:
                    meta["tx"] = get_transactions(cli, self.cfg)
                except WafBlocked:
                    raise
                except Exception:
                    meta["tx"] = []
                return snap
            if first:
                return spin("正在读取账户 …", work)
            return work()

        try:
            pull(first=True)
            self.err = None
            self.last_live = time.time()
        except WafBlocked:
            self.err = "waf"
            step_fail("被 WAF 拦了", "更新 Cookie")
            self._pause()
            return
        except NotLoggedIn:
            self.err = "login"
            step_fail("登录态失效", "更新 Cookie")
            self._pause()
            return
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
            self._pause()
            return

        last_fetch = time.time()

        def draw_board():
            out = ["", "  " + gradient("✦ 账户概览", GOLD, MINT) + dim("   动态看板 · q 返回 · r 刷新"), ""]
            W = ui_width()
            maxw = max(10, W - 4)
            s = self.snap or {}
            b = self.bank or {}
            p = self.profile or {}

            def cut(t, n=None):
                return clip(str(t), n or maxw)

            def row(k, v, color=MINT):
                l = clip(str(k), 10)
                return fg(l, color) + "  " + cut(v, max(4, maxw - dw(l) - 3))

            lines = []
            uid = cookie_uid(self.cfg)
            lines.append(row("用户名", (s.get("username") or "—") + (f"  UID {uid}" if uid else ""), MINT))
            wallet = s.get("wallet")
            deposit = b.get("deposit")
            rate = b.get("rate") or 0
            lines.append(row("钱包", f"{fmt_money(wallet)} 金粒", GOLD))
            if deposit is not None:
                lines.append(row("银行存款", f"{fmt_money(deposit)} 金粒", GOLD))
                if isinstance(wallet, (int, float)):
                    lines.append(row("总资产", f"{fmt_money(float(wallet) + float(deposit))} 金粒", GOLD))
                if rate:
                    lines.append(row("每日利息", f"{rate}% · +{float(deposit) * float(rate) / 100:.2f}/天", GOLD))
                if b.get("last_interest"):
                    lines.append(row("上次结息", short_time(b["last_interest"]), DIMC))
            if s.get("signed"):
                t = "✓ 今日已完成"
                if s.get("signed_count"):
                    t += f" · {s['signed_count']} 人已签"
                lines.append(row("签到", t, GREEN))
            else:
                lines.append(row("签到", "○ 今日未签", GOLD))
            if s.get("sign_count") is not None:
                lines.append(row("本月签到", f"{s['sign_count']} 次 · 奖励 {fmt_money(s.get('month_reward'))} 金粒", GOLD))
            if p.get("online"):
                lines.append(row("在线时长", p["online"], MINT))
            if p.get("joined"):
                lines.append(row("注册时间", p["joined"], MINT))
            community = []
            if p.get("messages"):
                community.append("发帖 " + p["messages"])
            if p.get("resources"):
                community.append("资源 " + p["resources"])
            if p.get("likes"):
                community.append("获赞 " + p["likes"])
            if community:
                lines.append(row("社区", " · ".join(community), MINT))
            pts = []
            if p.get("points"):
                pts.append(p["points"] + " 分")
            if p.get("crystals"):
                pts.append("紫水晶 " + p["crystals"])
            if pts:
                lines.append(row("积分", " · ".join(pts), MINT))
            coll = []
            if p.get("diamonds"):
                coll.append("钻石 " + p["diamonds"])
            if p.get("medals"):
                coll.append("勋章 " + p["medals"])
            if coll:
                lines.append(row("收藏", " · ".join(coll), MINT))
            out.append(hbox("账户", lines, W))
            out.append("")

            ds = daemon_status()
            st = load_state()
            today = time.strftime("%Y-%m-%d")
            red_today = sum(float(x.get("amount", 0)) for x in st.get("red_claimed", [])
                            if time.strftime("%Y-%m-%d", time.localtime(float(x.get("ts", 0)))) == today)
            dlines = []
            on_cfg = self.cfg.get("online") or {}
            if not on_cfg.get("enabled", True):
                dlines.append(row("在线", "○ 未开启", DIMC))
            elif online_window(self.cfg)["online"]:
                nxt = st.get("online_next")
                dlines.append(row("在线", "● 挂机中" + (f" · 下次 {_fmt_clock(nxt)}" if nxt else ""), GREEN))
            else:
                win = online_window(self.cfg)
                dlines.append(row("在线", "◌ 休息中 · " + _fmt_clock(win.get("next_online")) + " 再上", DIMC))
            if ds["running"]:
                dlines.append(row("守护", f"● 运行中 · pid {ds['pid']}", GREEN))
            else:
                dlines.append(row("守护", "○ 未运行", DIMC))
            dlines.append(row("下次每日", fmt_ts(ds.get("next_daily")), MINT))
            dlines.append(row("下次巡检", fmt_ts(ds.get("next_scan")), MINT))
            if ds.get("last_error"):
                dlines.append(row("上次出错", str(ds["last_error"])[:30], RED))
            dlines.append(row("今日红包", (f"+{red_today:.2f} 金粒" if red_today else "0"), GREEN if red_today else DIMC))
            stamp = time.strftime("%H:%M:%S", time.localtime(last_fetch))
            dlines.append(row("最近更新", stamp + (f" · 每 {live_n}s 自动刷新" if live_n else " · r 刷新"), DIMC))
            out.append(hbox("动态", dlines, W))
            tx = meta.get("tx") or []
            if tx:
                out.append("")
                tlines = []
                for t in tx[:5]:
                    sign = fg(f"{t['amount']:+.2f}", GREEN if t["amount"] > 0 else RED)
                    tlines.append(f"{pad(clip(t['event'], 10), 10)} {pad(sign, 10)} {dim(short_time(t['time']))}")
                out.append(hbox("最近金粒流水", tlines, W))
            if meta.get("err"):
                out.append("")
                out.append("  " + fg(clip("刷新失败：" + meta["err"], W - 2), RED))
            out.append("")
            out.append("  " + dim("q / 回车返回 · r 立即刷新"))
            draw_frame(out)

        while True:
            try:
                draw_board()
            except Exception as e:  # noqa
                step_fail("画看板出错", str(e)[:40])
                self._pause()
                return
            key = None
            need_refresh = False
            try:
                while True:
                    wait = None
                    if live_n > 0:
                        remain = live_n - (time.time() - last_fetch)
                        if remain <= 0:
                            need_refresh = True
                            break
                        wait = remain
                    key = read_key(timeout=wait)
                    if key is not None:
                        break
            except KeyboardInterrupt:
                return
            if key in ("q", "enter", "esc"):
                return
            if key == "r":
                need_refresh = True
            elif key is not None:
                continue
            if not need_refresh:
                continue
            try:
                pull()
                meta["err"] = ""
                self.err = None
            except WafBlocked:
                meta["err"] = "WAF 拦截，去更新 Cookie"
                self.err = "waf"
            except NotLoggedIn:
                meta["err"] = "登录态失效，去更新 Cookie"
                self.err = "login"
            except Exception as e:  # noqa
                meta["err"] = str(e)[:40]
            last_fetch = time.time()
            self.last_live = last_fetch

    # ---- 动作：全自动守护 ------------------------------------------------
    def action_daemon(self):
        """菜单 05：守护进程的启动 / 停止 / 立即执行 / 看日志。"""
        W = ui_width()
        ui_cfg = self.cfg.get("ui") or {}
        tail_n = max(1, int(ui_cfg.get("log_tail", 5) or 5))
        full_n = max(1, int(ui_cfg.get("log_lines", 30) or 30))
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 全自动守护", GOLD, MINT))
            say()
            ds = daemon_status()
            st = load_state()
            lines = []
            if ds["running"]:
                lines.append(fg(f"● 运行中 · pid {ds['pid']}", GREEN))
            else:
                lines.append(dim("○ 未运行"))
            lines.append(f"下次每日任务  {fmt_ts(st.get('next_daily'))}")
            lines.append(f"下次红包巡检  {fmt_ts(st.get('next_scan'))}")
            lines.append(f"上次每日任务  {fmt_ts(st.get('last_daily'))}")
            if st.get("last_error"):
                lines.append(fg(f"上次出错  {str(st['last_error'])[:26]}", RED))
            say(hbox("守护状态", lines))
            say()
            tail = _tail(LOG_PATH, tail_n)
            if tail:
                say(hbox("最近日志", [dim(clip(x, W - 6)) for x in tail]))
                say()
            say("  1) 启动守护")
            say("  2) 停止守护")
            say("  3) 立即跑一轮每日流程")
            say("  4) 看完整日志")
            say()
            say("  " + dim("输入编号，回车返回"))
            try:
                c = input("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if c == "1":
                daemon_start()
                self._pause()
            elif c == "2":
                daemon_stop()
                self._pause()
            elif c == "3":
                if self.err:
                    step_fail("先解决登录 / Cookie 问题", "")
                    self._pause()
                    continue
                try:
                    rep = run_daily(self.cfg, self.state, emit=lambda s: say("  " + dim("· " + s)))
                    save_state(self.state)
                    self._receipt(rep)
                    self.snap = None
                    try:
                        _, self.snap = fetch_home(self.client)
                        st2, bh = self.client.get(bank_page_path(self.cfg))
                        if st2 == 200 and not is_waf(st2, bh):
                            self.bank = parse_bank(bh)
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    step_fail("被 WAF 拦了", "更新 Cookie")
                except Exception as e:  # noqa
                    step_fail("出错了", str(e)[:40])
                self._pause()
            elif c == "4":
                screen_clear()
                say()
                for ln in _tail(LOG_PATH, full_n):
                    say("  " + dim(clip(ln, W)))
                if not _tail(LOG_PATH, 1):
                    say("  （还没有日志）")
                self._pause()
            else:
                return

    # ---- 动作：在线挂机 ------------------------------------------------
    def action_online(self):
        """菜单 06：在线挂机 —— 看状态、立刻心跳、切开关、改上下线计划。"""
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 在线挂机", GOLD, MINT) + dim("   挂着刷在线时长"))
            say()
            cfg = load_config()
            self.cfg = cfg
            st = load_state()
            on = cfg.get("online") or {}
            enabled = bool(on.get("enabled", True))
            win = online_window(cfg)
            lines = []
            if not enabled:
                lines.append(dim("○ 已关闭（不挂机）"))
            elif win["online"]:
                if online_mode(cfg) == "always":
                    lines.append(fg("● 挂机中", GREEN) + dim(" · 一直在线，不下线"))
                else:
                    lines.append(fg("● 挂机中", GREEN) + dim(f" · {_fmt_clock(win.get('phase_end'))} 下线"))
            else:
                lines.append(fg("◌ 下线休息中", GOLD) + dim(f" · {_fmt_clock(win.get('next_online'))} 再上线"))
            if online_mode(cfg) == "always":
                lines.append("模式  一直在线（默认）")
            else:
                lines.append(f"计划  每天 {on.get('start_time', '07:00')} 上线，挂 {on.get('online_minutes', 120)} 分")
                if on.get("repeat", True):
                    lines.append(dim(f"      休息 {on.get('offline_minutes', 30)} 分钟后自动再上线"))
                else:
                    lines.append(dim("      下线后今天不再上线（每天一次）"))
            lines.append(f"心跳  {on.get('heartbeat_min', 3)}~{on.get('heartbeat_max', 6)} 分钟一次"
                         f" · 累计 {int(st.get('online_beats') or 0)} 次")
            if enabled:
                lines.append(f"上次  {fmt_ts(st.get('online_last'))} · 下次 {_fmt_clock(st.get('online_next'))}")
            say(hbox("挂机状态", lines))
            say()
            say("  1) 立刻发一次心跳")
            say("  2) " + ("关闭" if enabled else "开启") + "在线挂机")
            say("  3) 改成「一直在线」")
            say("  4) 按计划上下线（几点上/挂多久/休多久）")
            say()
            say("  " + dim("输入编号，回车返回"))
            try:
                c = input("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if c == "1":
                if self.err:
                    step_fail("先解决登录 / Cookie 问题", "回主菜单选「更新 Cookie」")
                    self._pause()
                    continue
                try:
                    client = MineBBS(cfg)
                    bt = spin("在线心跳 …", lambda: do_online_beat(client, cfg, st))
                    client.sync_cookies()
                    save_state(st)
                    if bt.get("ok"):
                        step_ok("心跳成功", f"{bt['path']} · 累计 {bt['beats']} 次")
                        self.state = st
                    else:
                        step_fail("心跳失败", str(bt.get("error") or bt.get("status"))[:20])
                except WafBlocked:
                    self.err = "waf"
                    step_fail("被 WAF 拦了", "更新 Cookie")
                except NotLoggedIn:
                    self.err = "login"
                    step_fail("登录态失效", "更新 Cookie")
                except Exception as e:  # noqa
                    step_fail("出错了", str(e)[:40])
                self._pause()
            elif c == "2":
                on["enabled"] = not enabled
                save_config(cfg)
            elif c == "3":
                on["enabled"] = True
                on["mode"] = "always"
                save_config(cfg)
            elif c == "4":
                screen_clear()
                say()
                say("  " + gradient("✦ 按计划上下线", GOLD, MINT))
                say()
                say("  " + dim("例如 08:00 上线，挂 120 分钟，"))
                say("  " + dim("休息 30 分钟，之后自动再上线。"))
                say()
                try:
                    t = input("  每天几点上线（HH:MM，如 08:00）：").strip()
                    if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", t):
                        step_fail("时间格式不对", "要 HH:MM，例如 08:00")
                        self._pause()
                        continue
                    hh, mm = t.split(":")
                    t = f"{int(hh):02d}:{int(mm):02d}"
                    om = int(float(input("  每次上线挂多久（分钟）：").strip() or "120"))
                    fm = int(float(input("  休息多久再上线（分钟，0 = 每天只一次）：").strip() or "30"))
                except KeyboardInterrupt:
                    continue
                except ValueError:
                    step_fail("输入的不是数字", "")
                    self._pause()
                    continue
                on["enabled"] = True
                on["mode"] = "schedule"
                on["start_time"] = t
                on["online_minutes"] = max(1, om)
                on["offline_minutes"] = max(0, fm)
                on["repeat"] = fm > 0
                save_config(cfg)
            else:
                return

    # ---- 动作：更新 cookie ------------------------------------------------
    def action_cookie(self):
        """菜单 07：粘贴整串 Cookie，验证成功才保存（失败保留原配置）。"""
        screen_clear()
        say()
        say("  " + gradient("🍪 更新登录 Cookie", GOLD, MINT))
        say()
        say(hbox("怎么拿 Cookie", [
            "Cookie = 浏览器的登录凭证（通行证）",
            "脚本带上它，论坛才认成你。",
            "",
            "电脑 Chrome / Edge：",
            " 1. 打开 " + fg("www.minebbs.com", MINT) + " 并登录",
            " 2. F12 → Network → 刷新页面",
            " 3. 点第一个 minebbs.com 请求",
            " 4. 复制 Request Headers 里的 Cookie",
            "手机：用抓包 / 能看请求头的浏览器",
            "（形如 xf_user=...; sl-session=...）",
        ]))
        say()
        say("  贴完整串 Cookie，回车确认（粘贴后会整串显示出来，太长折行是正常的；Ctrl+C 取消）：")
        try:
            raw = input("  ❯ ").strip()
        except (Exception, KeyboardInterrupt):
            return
        if not raw:
            return
        pairs = self.parse_cookie_string(raw)
        if not pairs:
            step_fail("没解析出 cookie", "格式应该像 a=b; c=d")
            self._pause()
            return
        trial = copy.deepcopy(self.cfg)
        tc = dict(self.cfg.get("cookies") or {})
        tc.update(pairs)
        trial["cookies"] = tc
        cli = MineBBS(trial)
        try:
            html, snap = spin("验证新 Cookie …", lambda: fetch_home(cli))
            cli.sync_cookies()
            self.cfg = trial
            self.client = cli
            self.snap = snap
            self.err = None
            step_ok("验证通过", f"已登录：{snap['username']}")
        except WafBlocked:
            self.err = "waf"
            step_fail("还是被 WAF 拦", "需要带上新过验证的 sl_jwt_session / sl-session")
        except NotLoggedIn:
            self.err = "login"
            step_fail("Cookie 无效 / 没带上 xf_user")
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
        self._pause()

    @staticmethod
    def parse_cookie_string(raw):
        """把整串 Cookie（可带「Cookie:」前缀、分号或换行分隔）解析成字典。"""
        pairs = {}
        raw = re.sub(r"^\s*cookie\s*:\s*", "", raw, flags=re.I)
        for part in re.split(r"[;\n]", raw):
            part = part.strip()
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k and len(k) < 64:
                pairs[k] = v
        return pairs

    # ---- 动作：设置 ------------------------------------------------------
    def action_settings(self):
        """菜单 08：常用参数的开关和数值，改完立刻 save_config 落盘。

        只放最常用的 12 项；其余 60 多项参数直接改 config.json，
        或用 `python3 minebbs_auto.py config` 看每项的说明。
        """
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 偏好设置", GOLD, MINT))
            say()
            c = self.cfg
            bk = c.get("bank", {})
            wr = c.get("water_reply", {})
            rp = c.get("red_packet", {})
            dm = c.get("daemon", {})
            on = c.get("online", {})
            rows = [
                f"1) 自动存银行     {onoff(bk.get('auto_deposit', True))}",
                f"2) 存银行留零钱   {fg(fmt_money(float(bk.get('deposit_reserve', 0))), GOLD)} 金粒",
                f"3) 水楼回帖       {onoff(wr.get('enabled', True))}" + dim(f"  每天最多 {wr.get('daily_max', 1)} 帖"),
                f"4) 红包巡检       {onoff(rp.get('enabled', True))}",
                f"5) 每日时间窗     {fg(str(dm.get('window_start', '07:30')) + ' ~ ' + str(dm.get('window_end', '11:30')), GOLD)}",
                f"6) 随机延时上限   {fg(str(c.get('random_delay_max', 0)), GOLD)} 秒",
                f"7) 水楼回帖间隔   {fg(str(wr.get('min_gap_hours', 4)), GOLD)} 小时",
                f"8) 红包巡检间隔   {fg(str(dm.get('scan_min_minutes', 45)) + '~' + str(dm.get('scan_max_minutes', 110)), GOLD)} 分钟",
                f"9) 每轮最多查帖   {fg(str(rp.get('max_threads_per_scan', 16)), GOLD)} 个",
                f"10) 静默时段      {fg(str(dm.get('quiet_start', '00:30')) + ' ~ ' + str(dm.get('quiet_end', '07:00')), GOLD)}",
                f"11) 在线挂机      {onoff(on.get('enabled', True))}"
                + (dim("  一直在线" if online_mode(c) == "always" else "  按计划")
                   if on.get("enabled", True) else ""),
                f"12) 单轮巡检上限  {fg(str(rp.get('scan_timeout_seconds', 60)), GOLD)} 秒",
            ]
            say(hbox("现在的设置", rows))
            say()
            say("  更多参数直接改 config.json")
            say("  在线挂机的上下线计划在菜单 06 里改")
            say("  说明：python3 minebbs_auto.py config")
            say()
            say("  输入要改的编号（回车返回）")
            try:
                choice = input("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if choice == "1":
                bk["auto_deposit"] = not bk.get("auto_deposit", True)
                save_config(c)
            elif choice == "2":
                try:
                    v = float(input("  留多少零钱（0 = 全存）：").strip() or "0")
                    bk["deposit_reserve"] = max(0.0, v)
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "3":
                wr["enabled"] = not wr.get("enabled", True)
                save_config(c)
            elif choice == "4":
                rp["enabled"] = not rp.get("enabled", True)
                save_config(c)
            elif choice == "5":
                s = input("  例如 07:30 11:30 ：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2 and all(re.match(r"^\d{1,2}:\d{2}$", p) for p in parts):
                    dm["window_start"], dm["window_end"] = parts
                    save_config(c)
            elif choice == "6":
                try:
                    v = int(float(input("  随机延时上限（秒，0~3600）：").strip() or "0"))
                    c["random_delay_max"] = max(0, min(3600, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "7":
                try:
                    v = float(input("  两次水楼回帖至少隔几小时：").strip() or "4")
                    wr["min_gap_hours"] = max(0.0, v)
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "8":
                s = input("  巡检间隔（分钟，如 45 110）：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2 and all(p.isdigit() for p in parts) and int(parts[0]) <= int(parts[1]):
                    dm["scan_min_minutes"], dm["scan_max_minutes"] = int(parts[0]), int(parts[1])
                    save_config(c)
            elif choice == "9":
                try:
                    v = int(float(input("  每轮最多检查几个帖子（1~60）：").strip() or "16"))
                    rp["max_threads_per_scan"] = max(1, min(60, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "10":
                s = input("  静默时段，如 00:30 07:00：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2 and all(re.match(r"^\d{1,2}:\d{2}$", p) for p in parts):
                    dm["quiet_start"], dm["quiet_end"] = parts
                    save_config(c)
            elif choice == "11":
                on["enabled"] = not on.get("enabled", True)
                save_config(c)
            elif choice == "12":
                try:
                    v = int(float(input("  单轮巡检最多多少秒（5~600，0 = 不限）：").strip() or "60"))
                    rp["scan_timeout_seconds"] = 0 if v <= 0 else max(5, min(600, v))
                    save_config(c)
                except ValueError:
                    pass
            else:
                return

    # ---- 暂停 ------------------------------------------------------------
    def _pause(self):
        """「按回车返回」小暂停；Ctrl+C 也当返回处理。"""
        say()
        say("  " + dim("按回车返回 …"))
        try:
            input()
        except (Exception, KeyboardInterrupt):
            pass

    # ---- 主循环 ----------------------------------------------------------
    def loop(self):
        """主循环：整帧绘制；没按键时不重画，只在到点静默刷新后重画一次。"""
        self.bootstrap()
        if self.err == "no_cookie":
            if first_run_wizard(self):
                self.bootstrap()
        idx = 0

        def timing():
            ui_cfg = self.cfg.get("ui") or {}
            return (max(0.2, float(ui_cfg.get("refresh_seconds", 5) or 5)),
                    max(0.0, float(ui_cfg.get("live_refresh_seconds", 60) or 0)))

        refresh, live = timing()
        while True:
            self.draw(idx)
            key = None
            try:
                while True:
                    wait = refresh
                    if live > 0 and self.cfg.get("cookies"):
                        remain = live - (time.time() - (self.last_live or 0))
                        if remain <= 0:
                            self.refresh_quietly()
                            break
                        wait = min(refresh, remain)
                    key = read_key(timeout=wait)
                    if key is not None:
                        break
            except KeyboardInterrupt:
                break
            if key is None:
                continue
            if key in ("q", "esc"):
                break
            if key == "k":
                key = "up"
            elif key == "j":
                key = "down"
            if key.isdigit() and 1 <= int(key) <= len(MENU):
                idx = int(key) - 1
                key = "enter"
            if key == "up":
                idx = (idx - 1) % len(MENU)
            elif key == "down":
                idx = (idx + 1) % len(MENU)
            elif key == "r":
                self.bootstrap()
                self.last_live = time.time()
            elif key == "enter":
                if idx == 0:
                    self.action_run_all()
                elif idx == 1:
                    self.action_scan()
                elif idx == 2:
                    self.action_water()
                elif idx == 3:
                    self.action_overview()
                elif idx == 4:
                    self.action_daemon()
                elif idx == 5:
                    self.action_online()
                elif idx == 6:
                    self.action_cookie()
                    self.last_live = time.time()
                elif idx == 7:
                    self.action_settings()
                elif idx == 8:
                    break
                refresh, live = timing()
        screen_clear()
        say()
        say("  " + fg("👋", GOLD) + " 下次见 —— 金粒会自己长大的。")
        say()


# ---------------------------------------------------------------------------
# 守护进程
# ---------------------------------------------------------------------------

def _read_pid():
    """读 daemon.pid；读不到 / 不是数字返回 None。"""
    try:
        with open(PID_PATH) as f:
            return int(f.read().strip())
    except Exception:
        return None


def _pid_ok(pid):
    """这个 PID 对应的进程还活着吗。"""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        # Windows 的 os.kill(pid, 0) 会调 TerminateProcess 直接把进程杀掉，探活得走 OpenProcess
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            OpenProcess = kernel32.OpenProcess
            OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            OpenProcess.restype = ctypes.c_void_p
            GetExitCodeProcess = kernel32.GetExitCodeProcess
            GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            CloseHandle = kernel32.CloseHandle
            CloseHandle.argtypes = [ctypes.c_void_p]
            h = OpenProcess(0x1000, 0, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                if not GetExitCodeProcess(h, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                CloseHandle(h)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def daemon_status():
    """汇总守护进程状态：是否在跑、PID、下次每日 / 巡检时间、上次错误。"""
    pid = _read_pid()
    running = _pid_ok(pid)
    st = load_state()
    return {
        "running": bool(running),
        "pid": pid if running else None,
        "next_daily": st.get("next_daily"),
        "next_scan": st.get("next_scan"),
        "last_daily": st.get("last_daily"),
        "last_error": st.get("last_error") or "",
    }


def _min_of(hhmm):
    """「07:30」→ 450（从 0 点起的分钟数）；解析失败返回 0。"""
    try:
        h, m = str(hhmm).split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return 0


def _d_get(cfg, key, default):
    """读 daemon 分组里的一项，缺省用 default。"""
    v = (cfg.get("daemon") or {}).get(key)
    return default if v is None else v


def next_daily_ts(cfg, base=None):
    """在时间窗里挑一个像人的时间，返回时间戳。

    默认：正态分布，中心在窗口 40% 处（daily_center），
    标准差 = 窗口长度 × 0.2（daily_sigma_ratio），截断在窗口内。
    """
    d = cfg.get("daemon", {})
    a = _min_of(d.get("window_start", "07:30"))
    b = _min_of(d.get("window_end", "11:30"))
    if b <= a:
        b = a + 240
    dc = d.get("daily_center")
    center = min(max(0.4 if dc is None else float(dc), 0.0), 1.0)
    mid = a + (b - a) * center
    dr = d.get("daily_sigma_ratio")
    ratio = 0.2 if dr is None else float(dr)
    sd = max(10.0, (b - a) * ratio)
    t = mid
    for _ in range(50):
        t = random.gauss(mid, sd)
        if a <= t <= b:
            break
    t = int(min(max(t, a), b - 1))
    now = base or datetime.now()
    target = now.replace(hour=t // 60, minute=t % 60, second=random.randint(0, 59), microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()


def next_scan_ts(cfg, base=None):
    """下一次红包巡检时间：现在 + scan_min~scan_max 分钟随机。

    落在 quiet_start~quiet_end 静默段里就顺延到静默结束后
    quiet_jitter_min~quiet_jitter_max 分钟再开始。
    静默段可以跨午夜（如 23:00–07:00）；起止设成相同时间表示不设静默段。
    """
    d = cfg.get("daemon", {})
    lo = int(d.get("scan_min_minutes", 45) or 45)
    hi = int(d.get("scan_max_minutes", 110) or 110)
    now = base or datetime.now()
    t = now + timedelta(minutes=random.uniform(lo, max(hi, lo + 1)))
    qa = _min_of(d.get("quiet_start", "00:30"))
    qb = _min_of(d.get("quiet_end", "07:00"))
    m = t.hour * 60 + t.minute
    if qa == qb:                       # 起止相同 = 不设静默段
        in_quiet = False
    elif qa < qb:                      # 同一天内，如 00:30–07:00
        in_quiet = qa <= m < qb
    else:                              # 跨午夜，如 23:00–07:00
        in_quiet = m >= qa or m < qb
    if in_quiet:
        jmin = max(0, int(d.get("quiet_jitter_min", 3) or 0))
        jmax = max(jmin, int(d.get("quiet_jitter_max", 25) or 0))
        t = t.replace(hour=qb // 60, minute=qb % 60, second=random.randint(0, 59)) \
            + timedelta(minutes=random.randint(jmin, jmax))
        if t <= now:
            t += timedelta(days=1)
    return t.timestamp()


def daemon_log(msg):
    """往 daemon.log 追加一行；超过 logging.max_bytes 先轮转成 daemon.log.1。"""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        max_bytes = int(_rt("log_max_bytes", 2 * 1024 * 1024) or 0)
        if max_bytes > 0 and os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > max_bytes:
            try:
                os.replace(LOG_PATH, LOG_PATH + ".1")
            except Exception:
                pass
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def daemon_run():
    """守护进程主体（`daemon run` / daemon start 拉起的子进程跑的就是它）。

    循环：每 tick_seconds 秒看一次 state 里的时间戳——
    到 next_daily 就跑每日流程，到 next_scan 就巡检红包。
    遇到 WAF / 登录失效 / 普通异常都不会退出，按配置的退避时间重试。
    """
    pid0 = _read_pid()
    if pid0 and pid0 != os.getpid() and _pid_ok(pid0):
        return 1
    with open(PID_PATH, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass
    cfg = load_config()
    state = load_state()
    now = time.time()
    if not state.get("next_daily") or float(state["next_daily"]) < now - 60:
        state["next_daily"] = next_daily_ts(cfg)
    if not state.get("next_scan") or float(state["next_scan"]) < now - 60:
        fmin = max(0, int(_d_get(cfg, "first_scan_min_sec", 25)))
        fmax = max(fmin, int(_d_get(cfg, "first_scan_max_sec", 90)))
        state["next_scan"] = now + random.randint(fmin, fmax)
    save_state(state)
    daemon_log(f"守护进程启动 pid={os.getpid()} · 下次每日 {fmt_ts(state['next_daily'])}")
    if (cfg.get("online") or {}).get("enabled", True):
        daemon_log("在线挂机已开启 · " + online_window(cfg, now)["reason"])
    try:
        while True:
            if os.path.exists(STOP_PATH):
                daemon_log("收到停止信号，退出")
                break
            now = time.time()
            try:
                cfg = load_config()
                if now >= float(state.get("next_daily") or 0):
                    daemon_log("—— 每日任务开始 ——")
                    try:
                        rep = run_daily(cfg, state, emit=daemon_log)
                        daemon_log(
                            f"每日任务完成：签到{'成功' if rep['signed'] else '已签'} · "
                            f"红包 +{rep['red_earned']:.2f} · 存 {rep['deposited']:.2f} · "
                            f"存款 {fmt_money(rep['deposit_after'])}"
                        )
                        state["next_daily"] = next_daily_ts(cfg)
                        state["next_scan"] = next_scan_ts(cfg)
                        state["last_error"] = ""
                    except Exception:
                        state["next_daily"] = time.time() + 60 * float(_d_get(cfg, "retry_daily_minutes", 60))
                        raise
                elif now >= float(state.get("next_scan") or 0) and cfg.get("red_packet", {}).get("enabled", True):
                    try:
                        client = MineBBS(cfg)
                        rr = scan_red_packets(client, cfg, state, on_msg=daemon_log)
                        client.sync_cookies()
                        tail = " · 到 %gs 上限收工" % float((cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0) if rr.get("timed_out") else ""
                        daemon_log(
                            f"红包巡检：翻 {rr.get('scanned', 0)} 帖 · 领到 "
                            f"{len(rr.get('claimed', []))} 个 · +{rr.get('earned', 0):.2f} 金粒 · 用时 {rr.get('elapsed', 0)}s" + tail
                            + ("" if rr.get("claimed") else ("（本轮没有红包）" if rr.get("timed_out") else ""))
                        )
                        # 巡检后顺手把钱包闲钱存银行（开了 auto_deposit 才会动）
                        if (cfg.get("bank") or {}).get("auto_deposit", True):
                            try:
                                bk = do_deposit(client, cfg)
                                client.sync_cookies()
                                if bk.get("deposited", 0) > 0:
                                    daemon_log(
                                        f"闲钱存银行：+{bk['deposited']:.2f} 金粒 · "
                                        f"存款 {fmt_money(bk.get('deposit_after'))} · 钱包 {fmt_money(bk.get('wallet_after'))}"
                                    )
                            except Exception as e:  # noqa
                                daemon_log("闲钱存银行没成：" + str(e)[:60])
                        state["last_scan"] = time.time()
                        state["next_scan"] = next_scan_ts(cfg)
                        state["last_error"] = ""
                    except Exception:
                        state["next_scan"] = time.time() + 60 * float(_d_get(cfg, "retry_scan_minutes", 30))
                        raise

                # 在线时长挂机：到点就发一次心跳，和每日 / 巡检互不干扰
                if online_due(cfg, state, now):
                    online_cfg = cfg.get("online") or {}
                    try:
                        client = MineBBS(cfg)
                        bt = do_online_beat(client, cfg, state, now=now)
                        client.sync_cookies()
                        if bt.get("ok"):
                            daemon_log(
                                f"在线心跳 ✓ {bt['path']} · 累计 {bt['beats']} 次 · "
                                f"下次 {_fmt_clock(bt['next_beat'])}"
                            )
                        else:
                            daemon_log(f"在线心跳失败：{bt.get('error')}（{bt.get('path')}）")
                    except WafBlocked:
                        # 推后心跳时间再抛给外层统一处理（避免每个 tick 都撞 WAF）
                        mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                        state["online_next"] = time.time() + 60 * mins
                        raise
                    except NotLoggedIn:
                        mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                        state["online_next"] = time.time() + 60 * mins
                        raise
                    except Exception as e:  # noqa
                        mins = float(online_cfg.get("retry_minutes", 10) or 10)
                        state["online_next"] = time.time() + 60 * mins
                        daemon_log(f"✗ 在线心跳出错：{e}")
                save_state(state)
            except WafBlocked:
                mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                daemon_log(f"✗ 被雷池 WAF 拦住，{mins:g} 分钟后再试（更新 Cookie 就能恢复）")
                state["last_error"] = "waf：Cookie 里的 sl_* 过期"
                state["next_daily"] = time.time() + 60 * mins
                state["next_scan"] = time.time() + 60 * mins
                state["online_next"] = time.time() + 60 * mins
                save_state(state)
            except NotLoggedIn:
                mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                daemon_log(f"✗ 登录态失效，{mins:g} 分钟后再试（更新 Cookie 就能恢复）")
                state["last_error"] = "login：Cookie 失效"
                state["next_daily"] = time.time() + 60 * mins
                state["next_scan"] = time.time() + 60 * mins
                state["online_next"] = time.time() + 60 * mins
                save_state(state)
            except Exception as e:  # noqa
                daemon_log(f"✗ 出错：{e}")
                state["last_error"] = str(e)[:120]
                save_state(state)
            time.sleep(max(1.0, float(_d_get(cfg, "tick_seconds", 10) or 10)))
    finally:
        try:
            os.remove(PID_PATH)
        except Exception:
            pass
        daemon_log("守护进程已退出")
    return 0


def daemon_start():
    """后台拉起守护进程（脱离终端），等它写好 PID 后报下次时间。"""
    pid = _read_pid()
    if pid and _pid_ok(pid):
        say(f"守护进程已经在跑了（pid {pid}）")
        return 0
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    logf = open(LOG_PATH, "a", encoding="utf-8")
    cmd = [sys.executable, os.path.abspath(__file__), "daemon", "run"]
    popen_kw = {}
    if os.name == "nt":
        # Windows 下用 pythonw.exe 脱离控制台；关掉安装窗口后守护继续跑
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if os.path.exists(pyw):
            cmd[0] = pyw
        popen_kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        popen_kw["start_new_session"] = True
    p = subprocess.Popen(
        cmd,
        stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        env=env, cwd=APP_DIR, **popen_kw,
    )
    wait = max(1.0, float(_d_get(load_config(), "start_timeout_seconds", 6) or 6))
    for _ in range(max(1, int(wait / 0.3))):
        time.sleep(0.3)
        if _pid_ok(_read_pid()):
            break
    ds = daemon_status()
    if ds["running"]:
        say(f"✓ 守护进程已启动（pid {ds['pid']}）")
        say(f"  下次每日任务  {fmt_ts(ds['next_daily'])}")
        say(f"  下次红包巡检  {fmt_ts(ds['next_scan'])}")
        say(f"  日志  {LOG_PATH}")
        return 0
    say(f"✗ 没起来，看日志：{LOG_PATH}")
    return 1


def daemon_stop():
    """优雅停止守护进程：写 daemon.stop 标志 → 等退出 → 兜底 SIGTERM → 清文件。"""
    pid = _read_pid()
    if not (pid and _pid_ok(pid)):
        say("守护进程没在跑")
        try:
            if os.path.exists(PID_PATH):
                os.remove(PID_PATH)
        except Exception:
            pass
        return 0
    try:
        with open(STOP_PATH, "w") as f:
            f.write("stop")
    except Exception:
        pass
    wait = max(1.0, float(_d_get(load_config(), "stop_timeout_seconds", 12) or 12))
    for _ in range(max(1, int(wait / 0.5))):
        time.sleep(0.5)
        if not _pid_ok(pid):
            break
    if _pid_ok(pid):
        try:
            os.kill(pid, 15)
        except Exception:
            pass
        time.sleep(0.4)
    try:
        os.remove(PID_PATH)
    except Exception:
        pass
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass
    say("✓ 守护进程已停止")
    return 0


# ---------------------------------------------------------------------------
# 更新 / 开机自启 / 历史记录
# ---------------------------------------------------------------------------

REPO = "Caesar1486/minebbs-auto"
UPDATE_ASSET = "https://github.com/Caesar1486/minebbs-auto/releases/latest/download/minebbs_auto.py"
UPDATE_MIRRORS = (
    "https://cdn.jsdelivr.net/gh/Caesar1486/minebbs-auto@2/minebbs_auto.py",
    "https://gcore.jsdelivr.net/gh/Caesar1486/minebbs-auto@2/minebbs_auto.py",
    "https://fastly.jsdelivr.net/gh/Caesar1486/minebbs-auto@2/minebbs_auto.py",
    "https://testingcf.jsdelivr.net/gh/Caesar1486/minebbs-auto@2/minebbs_auto.py",
)
UPDATE_MIRROR = UPDATE_MIRRORS[0]  # 兼容旧引用；实际逐个镜像比较版本


def _http_get_bytes(url, timeout=30, limit=4 * 1024 * 1024):
    """用标准库下载 url（不带 Cookie），超过 limit 抛错。"""
    req = urllib.request.Request(url, headers={"User-Agent": "minebbs-auto/" + VERSION})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("响应过大")
    return data


def _ver_tuple(s):
    """'v2.4.0' → (2, 4, 0)，不够三位补 0。"""
    nums = [int(x) for x in re.findall(r"\d+", str(s or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _check_update_payload(data, tag=None):
    """校验下载到的 minebbs_auto.py：大小、关键标记、版本号和语法；返回版本号。tag 非空时要求版本一致。"""
    if len(data) < 20000:
        raise ValueError("文件太小，不像完整程序")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("不是 UTF-8 文本")
    if "MineBBS" not in text or "minebbs_auto" not in text:
        raise ValueError("内容不像 minebbs_auto.py")
    m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', text, re.M)
    if not m:
        raise ValueError("找不到 VERSION")
    ver = m.group(1)
    want = str(tag or "").lstrip("vV")
    if want and _ver_tuple(ver) != _ver_tuple(want):
        raise ValueError("版本号对不上：文件是 v%s，Release 是 v%s" % (ver, want))
    compile(text, "minebbs_auto.py", "exec")
    return ver


def _apply_update(data, path):
    """原子替换程序文件：先写同目录临时文件，再 os.replace，保留可执行位。"""
    tmp = path + ".update"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)


def _autostart_kind():
    """当前平台的开机自启方式：termux / systemd / launchd / unsupported。"""
    if os.environ.get("TERMUX_VERSION") or os.path.isdir("/data/data/com.termux/files/usr"):
        return "termux"
    if sys.platform.startswith("linux"):
        return "systemd"
    if sys.platform == "darwin":
        return "launchd"
    return "unsupported"


def _termux_boot_script(app_dir, python="python3"):
    """Termux:Boot 启动脚本内容：申请唤醒锁后拉起守护进程。"""
    log_path = os.path.join(os.path.expanduser("~"), ".termux", "boot", "minebbs-auto.log")
    return (
        "#!/data/data/com.termux/files/usr/bin/sh\n"
        "# 由 minebbs_auto.py autostart enable 生成，重新执行会覆盖\n"
        "termux-wake-lock 2>/dev/null\n"
        "cd %s || exit 1\n"
        "%s minebbs_auto.py daemon start >> %s 2>&1\n"
        % (shlex.quote(app_dir), shlex.quote(python), shlex.quote(log_path))
    )


def _systemd_quote(s):
    """systemd 单元里的路径参数：带空格或特殊字符时用双引号包起来。"""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _systemd_unit(app_dir, python, script_path):
    """Linux systemd 用户服务单元内容。"""
    return (
        "[Unit]\n"
        "Description=MineBBS 金粒管家 (minebbs-auto)\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        "WorkingDirectory=%s\n"
        "ExecStart=%s %s daemon run\n"
        "Restart=on-failure\n"
        "RestartSec=30\n"
        "Environment=PYTHONUNBUFFERED=1\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
        % (_systemd_quote(app_dir), _systemd_quote(python), _systemd_quote(script_path))
    )


def _launchd_plist(script_path, python):
    """macOS launchd LaunchAgent plist 内容（bytes）。"""
    import plistlib
    app_dir = os.path.dirname(script_path)
    return plistlib.dumps({
        "Label": "com.minebbs-auto",
        "ProgramArguments": [python, script_path, "daemon", "run"],
        "WorkingDirectory": app_dir,
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": os.path.join(app_dir, "daemon.log"),
        "StandardErrorPath": os.path.join(app_dir, "daemon.log"),
    })


def _autostart_path(kind):
    """各平台开机自启文件落地路径。"""
    if kind == "termux":
        return os.path.join(os.path.expanduser("~"), ".termux", "boot", "minebbs-auto.sh")
    if kind == "systemd":
        return os.path.join(os.path.expanduser("~"), ".config", "systemd", "user", "minebbs-auto.service")
    if kind == "launchd":
        return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "com.minebbs-auto.plist")
    return ""


def cmd_history(args):
    """`history [N]`：查看最近的执行记录（--json 输出原始 JSON）。"""
    n = getattr(args, "limit", None) or 15
    try:
        n = max(1, min(200, int(n)))
    except (TypeError, ValueError):
        n = 15
    recs = load_history(n)
    if getattr(args, "json", False):
        say(json.dumps(recs, ensure_ascii=False, indent=2))
        return 0
    if not recs:
        say("还没有执行记录（跑一轮 run 或等守护执行后就有了）")
        return 0
    say("最近 %d 条执行记录（从旧到新）" % len(recs))
    for r in recs:
        ts0 = r.get("ts")
        when = fmt_ts(ts0) if ts0 else (r.get("date") or "—")
        parts = []
        if r.get("signed"):
            parts.append("签到 ✓")
        red = float(r.get("red_earned") or 0)
        if red > 0:
            parts.append("红包 +%.2f" % red)
        dep = float(r.get("deposited") or 0)
        if dep > 0:
            line = "存银行 %.2f" % dep
            if r.get("deposit_after") is not None:
                line += " → %.2f" % float(r.get("deposit_after"))
            parts.append(line)
        if r.get("water"):
            parts.append("水楼 ✓")
        if not parts:
            parts.append("无新增")
        say("  " + when + "  " + " · ".join(parts))
    return 0


def cmd_update(args):
    """`update`：从 GitHub 最新 Release 取新版 minebbs_auto.py 并替换自身。"""
    say("当前版本  v" + VERSION)
    raw = None
    ver = ""
    last_err = ""
    best = None
    candidates = [("GitHub", UPDATE_ASSET)] + [
        ("镜像%d" % i, u) for i, u in enumerate(UPDATE_MIRRORS, 1)
    ]
    for label, url in candidates:
        try:
            data = _http_get_bytes(url, timeout=20, limit=8 * 1024 * 1024)
            v = _check_update_payload(data)
        except Exception as e:  # noqa
            last_err = "%s：%s" % (label, e)
            continue
        if label != "GitHub" and _ver_tuple(v) < _ver_tuple(VERSION):
            last_err = "%s 还是旧版 v%s" % (label, v)
            continue
        if best is None or _ver_tuple(v) > _ver_tuple(best[0]):
            best = (v, data, label)
        if label == "GitHub":
            break
    if best is not None:
        ver, raw, src = best
    if raw is None:
        say("✗ 查不到最新版本：%s" % last_err)
        say("  可以手动重跑安装脚本：curl -fsSL https://raw.githubusercontent.com/%s/main/install.sh | sh" % REPO)
        return 1
    say("最新版本  v" + ver)
    newer = _ver_tuple(ver) > _ver_tuple(VERSION)
    if not newer and not getattr(args, "force", False):
        say("✓ 已经是最新版")
        return 0
    if getattr(args, "check", False):
        say("有新版本可用：v%s → v%s" % (VERSION, ver))
        say("执行更新：python3 minebbs_auto.py update")
        return 0
    try:
        _apply_update(raw, os.path.abspath(__file__))
    except Exception as e:  # noqa
        say("✗ 更新失败：%s" % e)
        say("  旧版本没有动，可以手动重跑安装脚本")
        return 1
    say("✓ 已更新到 v%s" % ver)
    if daemon_status().get("running"):
        say("  守护进程还在跑旧版，重启后生效：python3 minebbs_auto.py daemon stop && python3 minebbs_auto.py daemon start")
    return 0


def cmd_autostart(args):
    """`autostart enable|disable|status`：配置开机自启（Termux:Boot / systemd / launchd）。"""
    act = args.action or "status"
    kind = _autostart_kind()
    if kind == "unsupported":
        say("当前平台需要手动配置开机自启（Windows 用任务计划程序）：")
        say("  程序填 pythonw.exe，参数填 minebbs_auto.py daemon run，起始位置填 %s" % APP_DIR)
        return 1
    path = _autostart_path(kind)
    exists = os.path.exists(path)
    label = {"termux": "Termux:Boot", "systemd": "systemd 用户服务", "launchd": "launchd"}[kind]
    if act == "status":
        say("开机自启（%s）：%s" % (label, "已配置" if exists else "未配置"))
        say("  文件  " + path)
        if kind == "systemd" and exists:
            say("  启用  systemctl --user enable --now minebbs-auto")
        return 0
    if act == "enable":
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        except OSError as e:
            say("✗ 创建目录失败：%s" % e)
            return 1
        script = os.path.abspath(__file__)
        if kind == "termux":
            with open(path, "w", encoding="utf-8") as f:
                f.write(_termux_boot_script(APP_DIR))
            os.chmod(path, 0o755)
            say("✓ 已写入 Termux:Boot 启动脚本：" + path)
            say("  装好 Termux:Boot 并打开过一次后，下次开机自动启动守护进程")
        elif kind == "systemd":
            with open(path, "w", encoding="utf-8") as f:
                f.write(_systemd_unit(APP_DIR, sys.executable, script))
            ok = False
            if shutil.which("systemctl"):
                try:
                    subprocess.call(["systemctl", "--user", "daemon-reload"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    ok = subprocess.call(["systemctl", "--user", "enable", "--now", "minebbs-auto.service"]) == 0
                except Exception:
                    ok = False
            say("✓ 已写入 systemd 用户服务：" + path)
            if ok:
                say("  已启用并启动")
            else:
                say("  手动启用：systemctl --user daemon-reload && systemctl --user enable --now minebbs-auto")
        elif kind == "launchd":
            with open(path, "wb") as f:
                f.write(_launchd_plist(script, sys.executable))
            if shutil.which("launchctl"):
                try:
                    subprocess.call(["launchctl", "unload", path],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    subprocess.call(["launchctl", "load", "-w", path])
                except Exception:
                    pass
            say("✓ 已写入 launchd 配置：" + path)
        say("  立即启动一次：python3 minebbs_auto.py daemon start")
        return 0
    if act == "disable":
        if kind == "systemd" and shutil.which("systemctl"):
            try:
                subprocess.call(["systemctl", "--user", "disable", "--now", "minebbs-auto.service"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
        elif kind == "launchd" and shutil.which("launchctl"):
            try:
                subprocess.call(["launchctl", "unload", path],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
        if exists:
            try:
                os.remove(path)
            except OSError as e:
                say("✗ 删除失败：%s" % e)
                return 1
        if kind == "systemd" and shutil.which("systemctl"):
            try:
                subprocess.call(["systemctl", "--user", "daemon-reload"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
        say("✓ 已关闭开机自启" + ("" if exists else "（本来就没配置）"))
        return 0
    say("用法：autostart enable | disable | status")
    return 1


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def ts():
    """当前时间字符串，命令行日志前缀用。"""
    return time.strftime("%Y-%m-%d %H:%M:%S")


def cmd_run(args):
    """`run`：无人值守跑一轮每日流程。"""
    cfg = load_config()
    state = load_state()
    if args.jitter:
        mx = int(cfg.get("random_delay_max", 0) or 0)
        if mx > 0:
            d = random.randint(0, mx)
            say(f"[{ts()}] 随机延时 {d} 秒 …")
            time.sleep(d)
    try:
        rep = run_daily(cfg, state, emit=lambda s: say(f"[{ts()}] {s}"),
                        want_scan=not args.no_scan, want_water=not args.no_water)
        save_state(state)
        sign_reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
        say(f"[{ts()}] 完成 ✓ 签到{' +' + f'{sign_reward:g}' if rep['signed'] else ' 已签'} · "
            f"红包 +{rep['red_earned']:.2f} · 存入 {rep['deposited']:.2f} · "
            f"存款 {fmt_money(rep['deposit_after'])}")
        return 0
    except WafBlocked:
        say(f"[{ts()}] ✗ 被雷池 WAF 拦住：cookie 里的 sl_* 过期了，过一次浏览器验证后更新 cookie。")
        return 2
    except NotLoggedIn:
        say(f"[{ts()}] ✗ 登录态失效：需要更新 cookie。")
        return 3
    except Exception as e:  # noqa
        say(f"[{ts()}] ✗ 出错：{e}")
        return 1


def cmd_scan(args):
    """`scan`：只巡检红包。"""
    cfg = load_config()
    state = load_state()
    try:
        client = MineBBS(cfg)
        rr = spin("红包巡检 …", lambda: scan_red_packets(client, cfg, state))
        client.sync_cookies()
        save_state(state)
        say(f"翻帖 {rr.get('scanned', 0)} 个 · 领到 {len(rr.get('claimed', []))} 个 · +{rr.get('earned', 0):.2f} 金粒 · 用时 {rr.get('elapsed', 0)}s")
        if rr.get("timed_out"):
            say("到时间上限，自动收工：本轮没有新的红包" if not rr.get("claimed") else "到时间上限，已自动收工")
        for c in rr.get("claimed", []):
            say(f"  +{c['amount']:.2f}  {c['title'][:40]}")
        if (cfg.get("bank") or {}).get("auto_deposit", True):
            try:
                bk = do_deposit(client, cfg)
                client.sync_cookies()
                if bk.get("deposited", 0) > 0:
                    say(f"闲钱存银行 +{bk['deposited']:.2f} · 钱包 {fmt_money(bk.get('wallet_after'))} · 存款 {fmt_money(bk.get('deposit_after'))}")
            except Exception as e:  # noqa
                say(f"闲钱存银行没成：{e}")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_deposit(args):
    """`deposit`：立刻把钱包闲钱按保留零钱设置存进银行（忽略 auto_deposit 开关）。"""
    cfg = load_config()
    client = MineBBS(cfg)
    try:
        bk = spin("把闲钱存进银行 …", lambda: do_deposit(client, cfg, force=True))
        client.sync_cookies()
        if bk.get("deposited", 0) > 0:
            say(f"已存银行 +{bk['deposited']:.2f} 金粒 · 存款 {fmt_money(bk.get('deposit_after'))} · 钱包 {fmt_money(bk.get('wallet_after'))}")
        elif bk.get("wallet_before") is not None:
            reserve = float((cfg.get("bank") or {}).get("deposit_reserve", 0) or 0)
            say(f"钱包 {fmt_money(bk.get('wallet_before'))} 金粒 · 留零钱 {fmt_money(reserve)}，不到 1 金粒可存")
        else:
            say("没存进去：银行页没解析到钱包余额")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_water(args):
    """`water`：只去水楼回一帖（--force 无视每日上限和间隔）。"""
    cfg = load_config()
    state = load_state()
    try:
        client = MineBBS(cfg)
        wr = do_water_reply(client, cfg, state, force=args.force)
        client.sync_cookies()
        save_state(state)
        if wr.get("skipped"):
            say("跳过：" + str(wr.get("reason")))
            return 0
        if wr.get("ok"):
            say(f"✓ 水楼回帖成功：「{wr.get('message')}」")
            return 0
        say("✗ 没发出去：" + str(wr.get("error") or "未知"))
        return 1
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_online(args):
    """`online`：查看在线挂机状态；加 `--beat` 立刻发一次心跳。"""
    cfg = load_config()
    state = load_state()
    on_cfg = cfg.get("online") or {}

    if args.beat:
        try:
            client = MineBBS(cfg)
            bt = spin("在线心跳 …", lambda: do_online_beat(client, cfg, state))
            client.sync_cookies()
            save_state(state)
            if bt.get("ok"):
                say(f"✓ 在线心跳成功：访问 {bt['path']} · 累计 {bt['beats']} 次"
                    f" · 下次 {_fmt_clock(bt['next_beat'])}")
                return 0
            say(f"✗ 在线心跳失败：{bt.get('error') or bt.get('status')}（{bt.get('path')}）")
            return 1
        except WafBlocked:
            say("✗ 被雷池 WAF 拦住：cookie 里的 sl_* 过期了，更新 cookie 再试")
            return 2
        except NotLoggedIn:
            say("✗ 登录态失效：更新 cookie 再试")
            return 3
        except Exception as e:  # noqa
            say(f"✗ 出错：{e}")
            return 1

    enabled = bool(on_cfg.get("enabled", True))
    say("在线挂机：" + ("已开启" if enabled else "已关闭"))
    say("模式：" + ("一直在线（不下线）" if online_mode(cfg) == "always" else "按计划上下线"))
    if online_mode(cfg) == "schedule":
        on_s = float(on_cfg.get("online_minutes", 120) or 120) * 60
        off_s = float(on_cfg.get("offline_minutes", 30) or 30) * 60
        tail = "" if on_cfg.get("repeat", True) else "，下线后今天不再上"
        say(f"计划：每天 {on_cfg.get('start_time', '07:00')} 上线，挂 {_fmt_span(on_s)}，"
            f"休息 {_fmt_span(off_s)} 后再上线{tail}")
    say("当前：" + online_window(cfg)["reason"])
    say(f"心跳：每 {on_cfg.get('heartbeat_min', 3)}~{on_cfg.get('heartbeat_max', 6)} 分钟一次"
        f" · 轮流访问 {' → '.join(str(p) for p in (on_cfg.get('paths') or ['/']))}")
    say(f"上次心跳：{fmt_ts(state.get('online_last'))} · 累计 {int(state.get('online_beats') or 0)} 次")
    if enabled:
        say("下次心跳：" + _fmt_clock(state.get("online_next")))
    say("现在想立刻挂一次：python3 minebbs_auto.py online --beat")
    return 0


def cmd_status(args):
    """`status`：打印账户概览。"""
    cfg = load_config()
    try:
        client = MineBBS(cfg)
        html, snap = fetch_home(client)
        say(f"账号：{snap['username']}")
        say("签到：" + ("今日已完成" if snap["signed"] else "今日未签")
            + (f"（今日 {snap['signed_count']} 人签到）" if snap.get("signed_count") else ""))
        say(f"钱包：{fmt_money(snap.get('wallet'))} 金粒")
        if snap.get("month_reward") is not None:
            say(f"本月奖励：{fmt_money(snap['month_reward'])} 金粒 · 签到 {snap.get('sign_count')} 次")
        st, bh = client.get(bank_page_path(cfg))
        if st == 200 and not is_waf(st, bh):
            b = parse_bank(bh)
            say(f"银行存款：{fmt_money(b.get('deposit'))} 金粒 · 日息 {b.get('rate')}%")
        prof = fetch_profile(client, cfg)
        if prof.get("online"):
            say(f"在线时长：{prof['online']}")
        if prof.get("joined"):
            say(f"注册时间：{prof['joined']}")
        state = load_state()
        ds = daemon_status()
        say("守护进程：" + (f"运行中（pid {ds['pid']}，下次 {fmt_ts(ds['next_daily'])}）" if ds["running"] else "未运行"))
        on_cfg = cfg.get("online") or {}
        if on_cfg.get("enabled", True):
            win = online_window(cfg)
            say(f"在线挂机：{win['reason']} · 累计心跳 {int(state.get('online_beats') or 0)} 次"
                f" · 上次 {fmt_ts(state.get('online_last'))}")
        else:
            say("在线挂机：未开启")
        client.sync_cookies()
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（cookie 里的 sl_* 过期，需要更新）")
        return 2
    except NotLoggedIn:
        say("✗ 登录态失效（需要更新 cookie）")
        return 3
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_cookie(args):
    """`cookie "..."` 校验并保存新 Cookie；`cookie --check` 只检查当前 Cookie。"""
    cfg = load_config()
    if getattr(args, "check", False) and not args.raw:
        if not cfg.get("cookies"):
            say("✗ 还没配置 Cookie，先用 cookie \"...\" 或面板 [07] 写入")
            return 3
        try:
            client = MineBBS(cfg)
            html, snap = fetch_home(client)
            client.sync_cookies()
            say(f"✓ Cookie 有效，已登录：{snap['username']}")
            return 0
        except WafBlocked:
            say("✗ 被 WAF 拦住：Cookie 里的 sl_* 可能过期，重新导出整串再写入")
            return 2
        except NotLoggedIn:
            say("✗ 登录态失效：xf_user / xf_session 已过期，重新导出整串再写入")
            return 3
        except Exception as e:  # noqa
            say(f"✗ 检查失败：{e}")
            return 1
    pairs = App.parse_cookie_string(" ".join(args.raw))
    if not pairs:
        say("没解析出 cookie，格式：xf_user=...; xf_session=...")
        return 1
    trial = copy.deepcopy(cfg)
    tc = dict(cfg.get("cookies") or {})
    tc.update(pairs)
    trial["cookies"] = tc
    try:
        client = MineBBS(trial)
        html, snap = fetch_home(client)
        client.sync_cookies()
        say(f"✓ Cookie 有效，已登录：{snap['username']}")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住：需要连 sl_jwt_session / sl-session 一起带上")
        return 2
    except NotLoggedIn:
        say("✗ 没登录成功：xf_user / xf_session 可能不对")
        return 3


def cmd_daemon(args):
    """`daemon start|stop|status|run|log`。"""
    act = args.action or "status"
    if act == "start":
        return daemon_start()
    if act == "stop":
        return daemon_stop()
    if act == "run":
        return daemon_run()
    if act == "log":
        n = max(1, int((load_config().get("ui") or {}).get("log_lines", 30) or 30))
        lines = _tail(LOG_PATH, n)
        if not lines:
            say("（还没有日志）")
        for l in lines:
            say(l)
        return 0
    ds = daemon_status()
    say("守护进程：" + (f"运行中 pid {ds['pid']}" if ds["running"] else "未运行"))
    say(f"下次每日任务  {fmt_ts(ds['next_daily'])}")
    say(f"下次红包巡检  {fmt_ts(ds['next_scan'])}")
    say(f"上次每日任务  {fmt_ts(ds['last_daily'])}")
    if (load_config().get("online") or {}).get("enabled", True):
        st = load_state()
        say(f"下次在线心跳  {_fmt_clock(st.get('online_next'))} · 累计 {int(st.get('online_beats') or 0)} 次")
    if ds["last_error"]:
        say("上次出错  " + ds["last_error"])
    return 0


def cmd_doctor(args):
    """`doctor`：环境自检，返回 0 表示可以跑。"""
    ok, lines = env_report()
    say("环境自检")
    for l in lines:
        say("  " + l)
    say("  ✓ 可以跑了" if ok else "  ✗ 按上面的提示处理后再试")
    return 0 if ok else 1


def _walk_config(node, prefix=""):
    """把配置字典按顺序摊平成 [(点号路径, 值)]，嵌套字典继续展开（cookies 当叶子）。"""
    rows = []
    for k, v in node.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and path != "cookies":
            rows.extend(_walk_config(v, path))
        else:
            rows.append((path, v))
    return rows


def _mask_config(cfg):
    """给 `config` 命令输出用：把 Cookie 值换成个数，别把密钥打到屏幕上。"""
    out = copy.deepcopy(cfg)
    ck = out.get("cookies")
    if isinstance(ck, dict) and ck:
        out["cookies"] = f"<已配置 {len(ck)} 项>"
    return out


def cmd_config(args):
    """`config`：查看当前生效配置和每项的说明（--json 输出 JSON）。"""
    cfg = load_config()
    if args.json:
        say(json.dumps(_mask_config(cfg), ensure_ascii=False, indent=2))
        return 0
    masked = _mask_config(cfg)
    rows = _walk_config(masked)
    say("✦ 当前生效配置（config.json + 默认值合并后的结果）")
    say(f"  配置文件  {CONFIG_PATH}")
    say("  改法：直接编辑 config.json，或在面板 [08] 偏好设置里改")
    say()
    for path, value in rows:
        if isinstance(value, list):
            val_str = "[" + ", ".join(str(x) for x in value) + "]"
        elif isinstance(value, bool):
            val_str = "true" if value else "false"
        elif value is None:
            val_str = "null"
        else:
            val_str = str(value)
        say("  " + fg(path, MINT) + " = " + clip(val_str, 200))
        note = CONFIG_NOTES.get(path)
        if note:
            say("      " + dim(note))
    say()
    say("  上面没列出的键 = 配置文件里多写的未知键，会被原样保留")
    return 0


def main():
    """命令行入口：解析子命令并分发；无子命令时进交互面板。"""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    elif os.name == "nt":
        # Python 3.6 没有 reconfigure，重定向输出时包一层 UTF-8，免得中文和画框字符报编码错误
        try:
            import io
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                          errors="replace", line_buffering=True)
        except Exception:
            pass

    parser = argparse.ArgumentParser(
        prog="minebbs_auto.py",
        description="MineBBS 金粒管家 —— 签到 · 红包 · 水楼 · 银行 · 在线 · 守护进程",
    )
    parser.add_argument("--version", action="version", version=f"minebbs_auto {VERSION}")
    sub = parser.add_subparsers(dest="cmd")

    p_run = sub.add_parser("run", help="无人值守跑一轮每日流程")
    p_run.add_argument("--jitter", action="store_true", help="先随机等 0~N 秒（模拟人）")
    p_run.add_argument("--no-scan", action="store_true", help="这轮不巡检红包")
    p_run.add_argument("--no-water", action="store_true", help="这轮不去水楼")
    p_run.set_defaults(func=cmd_run)

    p_scan = sub.add_parser("scan", help="只巡检红包")
    p_scan.set_defaults(func=cmd_scan)

    p_dep = sub.add_parser("deposit", help="立刻把钱包闲钱存进银行（按留零钱设置）")
    p_dep.set_defaults(func=cmd_deposit)

    p_water = sub.add_parser("water", help="只去水楼回一帖")
    p_water.add_argument("--force", action="store_true", help="无视每日上限和间隔")
    p_water.set_defaults(func=cmd_water)

    p_on = sub.add_parser("online", help="在线挂机：看状态 / 立刻发一次心跳")
    p_on.add_argument("--beat", action="store_true", help="立刻发一次在线心跳")
    p_on.set_defaults(func=cmd_online)

    p_st = sub.add_parser("status", help="打印账户概览")
    p_st.set_defaults(func=cmd_status)

    p_hist = sub.add_parser("history", help="查看最近执行记录")
    p_hist.add_argument("limit", nargs="?", type=int, default=15, help="显示最近多少条（默认 15，最多 200）")
    p_hist.add_argument("--json", action="store_true", help="输出原始 JSON")
    p_hist.set_defaults(func=cmd_history)

    p_ck = sub.add_parser("cookie", help="更新或检查登录 Cookie")
    p_ck.add_argument("--check", action="store_true", help="检查当前 config.json 里的 Cookie 是否有效")
    p_ck.add_argument("raw", nargs="*", help='例如 "xf_user=...; xf_session=...; sl-session=..."')
    p_ck.set_defaults(func=cmd_cookie)

    p_up = sub.add_parser("update", help="更新到 GitHub 最新 Release")
    p_up.add_argument("--check", action="store_true", help="只检查有没有新版本，不下载")
    p_up.add_argument("--force", action="store_true", help="即使版本号相同也重新下载")
    p_up.set_defaults(func=cmd_update)

    p_as = sub.add_parser("autostart", help="配置开机自启（Termux:Boot / systemd / launchd）")
    p_as.add_argument("action", nargs="?", default="status", choices=["enable", "disable", "status"])
    p_as.set_defaults(func=cmd_autostart)

    p_dm = sub.add_parser("daemon", help="全自动守护进程")
    p_dm.add_argument("action", nargs="?", default="status",
                      choices=["start", "stop", "status", "run", "log"])
    p_dm.set_defaults(func=cmd_daemon)

    p_doc = sub.add_parser("doctor", help="环境自检")
    p_doc.set_defaults(func=cmd_doctor)

    p_cfg = sub.add_parser("config", help="查看当前生效配置与每项说明")
    p_cfg.add_argument("--json", action="store_true", help="输出 JSON（Cookie 已脱敏）")
    p_cfg.set_defaults(func=cmd_config)

    args = parser.parse_args()

    if args.cmd is None:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            say("交互面板要在真正的终端里跑（Termux / 电脑终端）。")
            say("当前没有交互终端（如 Pydroid 3、管道、计划任务），可以改用一次性命令：")
            say("  python3 minebbs_auto.py doctor   环境自检")
            say("  python3 minebbs_auto.py run      跑一轮每日流程")
            say("  python3 minebbs_auto.py status   账户概览")
            say("  python3 minebbs_auto.py cookie --check   检查 Cookie 是否有效")
            say("  python3 minebbs_auto.py update   更新到最新版")
            return 1
        try:
            App().loop()
        except KeyboardInterrupt:
            say("\n  已退出")
        return 0

    return args.func(args) or 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)