#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MineBBS 金粒管家 · minebbs_auto.py
===================================

用于管理 MineBBS 账号的日常金粒与社区事务。

功能：
    每日签到 / 自动存银行 / 红包巡检 / 官方水楼回帖 / 在线时长心跳
    后台守护进程（按随机时段执行每日任务、定时巡检红包、日志轮转）
    六分页账户中心（总览 / 账本 / VIP / 社区 / 排行 / 工具商店）
    VIP 查询与续费、银行存取款、工具商店购物车、站内转账
    积分账本、资源销售统计与周报
    Cookie 更新与检查、环境自检、开机自启、版本更新

用法：
    python3 minebbs_auto.py                # 交互面板（推荐）
    python3 minebbs_auto.py run            # 无人值守跑一轮每日流程
    python3 minebbs_auto.py scan           # 只巡检红包
    python3 minebbs_auto.py deposit        # 立刻把钱包闲钱存进银行
    python3 minebbs_auto.py water          # 只去水楼回一帖
    python3 minebbs_auto.py online         # 看在线挂机状态
    python3 minebbs_auto.py online --beat  # 立刻发一次在线心跳
    python3 minebbs_auto.py status         # 账户概览
    python3 minebbs_auto.py ledger         # 积分账本 / 导出 CSV
    python3 minebbs_auto.py rank           # 排行榜与我的排名
    python3 minebbs_auto.py vip            # VIP 状态 / 自动续费 / 续费
    python3 minebbs_auto.py shop list      # 工具商店 / 背包 / 购物车 / 购买
    python3 minebbs_auto.py community      # 提醒 / 私信 / 我的资源
    python3 minebbs_auto.py transfer 用户 金额   # 站内转账（--yes 提交）
    python3 minebbs_auto.py withdraw 金额  # 从银行取款（--yes 提交）
    python3 minebbs_auto.py report         # 最近 N 天周报
    python3 minebbs_auto.py daemon start   # 启动后台守护
    python3 minebbs_auto.py daemon stop    # 停止
    python3 minebbs_auto.py daemon status  # 看状态
    python3 minebbs_auto.py cookie "xf_user=...; xf_session=..."
    python3 minebbs_auto.py cookie --check # 检查当前 Cookie 是否还有效
    python3 minebbs_auto.py history        # 查看最近执行与手动操作记录
    python3 minebbs_auto.py autostart enable   # 配置开机自启
    python3 minebbs_auto.py update         # 更新到 GitHub 最新 Release
    python3 minebbs_auto.py doctor         # 环境自检
    python3 minebbs_auto.py config         # 查看当前生效配置和每项说明

所有参数都在 config.json 里（结构见 config.schema.json / docs/配置说明.md），
改完存盘即生效；config.json 没写的键自动用 DEFAULT_CONFIG 里的默认值。

主要分区（按文件顺序）：
    终端渲染 / 配置与状态 → HTTP 后端与页面解析 → 签到 / 红包 / 水楼 /
    银行 / VIP / 商店 / 转账 → 在线心跳与守护进程 → 交互面板 → 命令行入口。

数据文件（均在脚本同目录，除 exports/ 外都写入 .gitignore）：
    config.json     配置与 Cookie，权限 0600
    state.json      调度时间戳、翻页游标、每日额度与上次错误
    history.jsonl   每日流程与手动写操作记录
    daemon.log      守护进程日志，超过 logging.max_bytes 轮转
    exports/        ledger --csv / report --save 的导出目录

运行约定：
    - 站内请求遇到雷池 WAF 抛 WafBlocked，登录态失效抛 NotLoggedIn；
    - CLI 退出码：0 成功，1 参数或执行失败，2 WAF 拦截，3 登录态失效；
    - 写操作需要显式确认（CLI 用 --yes，面板内二次确认）或受开关、预算、
      最低余额保留线限制；
    - 配置文件、状态文件、历史文件均使用临时文件 + 0600 + 原子替换写入。

环境：Python 3.6+，装了 requests 会自动用，没装走标准库 urllib。
"""

import argparse
import copy
import http.cookiejar
import json
import math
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

VERSION = "2.6.18"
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


def dim(text):
    """变暗（次要信息用）；终端不支持颜色时原样返回。"""
    return f"\033[2m{text}\033[0m" if COLOR else str(text)


_ANSI_RE = re.compile(r"\033\[[0-9;?]*[ -/]*[@-~]")
_OSC_RE = re.compile(r"\033\][^\007]*(?:\007|\033\\)")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean_text(text):
    """清掉抓取内容里的终端控制字符（ANSI 转义、\r、
、制表符等）。

    帖子标题、用户名、事件名都是别人能控制的文本。不清理的话，一个带
    「\x1b[2J」的标题就能清屏或伪装界面；所有从网页解析出来、准备显示的
    字符串都应先过这里（纯色输出函数也会在 clip/dw 里再兜一层）。
    """
    s = _OSC_RE.sub("", str(text))
    s = _ANSI_RE.sub("", s)
    s = _CTRL_RE.sub("", s)
    return s.replace("\r", " ").replace("\n", " ").replace("\t", " ")


def _char_w(ch):
    """单个字符在终端占几列：组合字符 / 零宽字符 0，中日韩全角 2，其余 1。"""
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def dw(text):
    """终端显示宽度（中文 / 全角算 2 列，组合字符 / 零宽字符算 0）。"""
    text = clean_text(text)
    return sum(_char_w(ch) for ch in text)


def pad(text, width):
    """右侧补空格，把文本撑到显示宽度 width（只补不截）。"""
    return text + " " * max(0, width - dw(text))


def clip(text, width):
    """按显示宽度截断（超长就砍掉尾巴，加个省略号）。

    宽度规则与 dw() 共用 _char_w：组合字符和零宽字符不占列，也不会像旧版
    那样在截断边界算出和 dw() 不一致的宽度。
    """
    text = clean_text(text)
    width = max(0, int(width))
    out, n, cut = [], 0, False
    for ch in text:
        w = _char_w(ch)
        if n + w > width:
            cut = True
            break
        out.append(ch)
        n += w
    if cut and out:
        # 给省略号腾 1 列；宽字符放不下就整个退掉，避免半角残片
        while out and n + 1 > width:
            n -= _char_w(out.pop())
        while out and out[-1] == " ":
            out.pop()
        return "".join(out) + "…"
    return "".join(out)


def clip_keep_ansi(text, width):
    """按显示宽度截断，但保留里面的 ANSI 颜色码（hbox 兜底用，避免颜色泄露/超宽折行）。"""
    text = str(text)
    width = max(0, int(width))
    if dw(text) <= width:
        return text
    esc_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
    out, n = [], 0
    had_ansi = False
    for tok in re.split(r"(\x1b\[[0-9;?]*[A-Za-z])", text):
        if not tok:
            continue
        if esc_re.fullmatch(tok):
            out.append(tok)
            had_ansi = True
            continue
        for ch in tok:
            w = _char_w(ch)
            if n + w > width - 1:
                # 给省略号留 1 列（宽字符塞不下就整个退掉）
                while out and n + 1 > width:
                    last = out.pop()
                    if not esc_re.fullmatch(last):
                        n -= _char_w(last)
                out.append("…")
                if had_ansi:
                    out.append("\033[0m")
                return "".join(out)
            out.append(ch)
            n += w
    if had_ansi:
        out.append("\033[0m")
    return "".join(out)


def short_time(s):
    """把 '2026/12/26， 11:44' 这类时间压成 '12/26 11:44'。"""
    s = str(s or "—")
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})[^0-9]*(\d{1,2}:\d{2})", s)
    if m:
        return f"{int(m.group(2))}/{int(m.group(3))} {m.group(4)}"
    return clip(s, 14)


def draw_frame(lines):
    """整帧一次写出：清屏（含回滚）→ 回家 → 整段文本，避免半帧残影。"""
    sys.stdout.write("\033[3J\033[2J\033[H" + "\n".join(lines) + "\n")
    sys.stdout.flush()


def term_cols():
    """返回当前终端列数；标准输出不是终端或查询失败时返回 46。"""
    try:
        return shutil.get_terminal_size((46, 40)).columns
    except Exception:
        return 46


def term_rows():
    """返回当前终端行数；标准输出不是终端或查询失败时返回 40。"""
    try:
        return shutil.get_terminal_size((46, 40)).lines
    except Exception:
        return 40


def ui_width():
    """盒子宽度：终端列数扣掉左边 2 格缩进。手机 40 列左右也能装下。"""
    return max(38, min(56, term_cols() - 2))


def hbox(title, lines, width=None):
    """按显示宽度绘制带标题的盒框。

    lines 中可含 ANSI 颜色，逐行经 clip_keep_ansi() 裁剪到框内宽度；
    标题过长会截断，保证上下边框与内容行等宽。返回多行字符串。
    """
    width = width or ui_width()
    inner = width - 2
    if title:
        head = "─ " + clip(title, max(4, inner - 4)) + " "
        k = inner - dw(head)
        top = "╭" + head + "─" * max(k, 0) + "╮"
    else:
        top = "╭" + "─" * inner + "╮"
    out = ["  " + fg(top, DIMC)]
    inner_w = inner - 2
    for ln in lines:
        ln = clip_keep_ansi(ln, inner_w)
        out.append("  " + fg("│", DIMC) + " " + pad(ln, inner_w) + " " + fg("│", DIMC))
    out.append("  " + fg("╰" + "─" * inner + "╯", DIMC))
    return "\n".join(out)


def gradient(text, c1, c2):
    """生成从 c1 到 c2 的逐字符 24 位色渐变 ANSI 文本；无颜色时原样返回。"""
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
    """把配置里的节奏、打字与日志参数写入 _RUNTIME 缓存。

    读取 human.pause_scale / typing_min / typing_max / typing_cap 与
    logging.max_bytes / history_max_lines，对越界值做下限钳制；
    解析失败时保留原值，不抛出异常。
    """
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
    # v2.6.17 起把红包搜索词扩到 24 个、标题过滤词扩到 21 个；只迁移仍保持
    # 旧默认值（v2.6.15 的 4/2 词或 v2.6.16 的 9/6 词）的配置，用户自己改过
    # 的关键词原样保留。
    rp = data.get("red_packet")
    if isinstance(rp, dict):
        kws = rp.get("keywords")
        if kws in (["红包", "发红包", "抢红包", "金粒红包"],
                   ["红包", "发红包", "抢红包", "金粒红包", "发金粒", "送金粒", "领金粒", "金粒", "福利"]):
            rp["keywords"] = list(DEFAULT_CONFIG["red_packet"]["keywords"])
        tkws = rp.get("title_keywords")
        if tkws in (["红包", "福利"],
                    ["红包", "福利", "金粒", "发金粒", "送金粒", "领金粒"]):
            rp["title_keywords"] = list(DEFAULT_CONFIG["red_packet"]["title_keywords"])
        if rp.get("forum_total_pages") == 40:
            rp["forum_total_pages"] = 125
    return data

DEFAULT_STATE = {
    "next_daily": 0,
    "next_scan": 0,
    "last_daily": 0,
    "last_daily_date": "",
    "last_signin_date": "",
    "last_signin_ts": 0,
    "next_signin_check": 0,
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
    "red_queue": [],
    "search_cursor": 0,
    "forum_cursor": 1,
    "vip_auto_last_date": "",
    "vip_last_renew": 0,
    "shop_attempts": {},
    "transfer_today": {"date": "", "count": 0, "cursor": 0},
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


def _file_mode(path):
    """返回文件权限的三位八进制字符串（如 `600`）；文件不存在或读不到返回空串。"""
    try:
        return "%03o" % (os.stat(path).st_mode & 0o777)
    except OSError:
        return ""


def _mode_too_open(mode):
    """POSIX 下判断权限是否对组 / 其他用户开放；Windows 不做权限位判断。"""
    if os.name == "nt" or not mode:
        return False
    try:
        return bool(int(mode, 8) & 0o077)
    except ValueError:
        return False


def _json_file_state(path):
    """检查一个 JSON 对象文件的状态，供 doctor 自检使用。

    返回字典：`exists` 是否存在、`valid` 顶层是否为可解析的 JSON 对象、
    `error` 解析错误文本、`mode` 三位八进制权限字符串。
    """
    info = {"exists": os.path.exists(path), "valid": True, "error": "", "mode": ""}
    if not info["exists"]:
        return info
    info["mode"] = _file_mode(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            info["valid"] = False
            info["error"] = "顶层不是 JSON 对象"
    except Exception as e:  # noqa
        info["valid"] = False
        info["error"] = str(e)
    return info


def _backup_broken_config():
    """config.json 解析失败时复制到 `config.json.bak`（权限 600），返回备份路径。"""
    if not os.path.exists(CONFIG_PATH):
        return ""
    bak = CONFIG_PATH + ".bak"
    try:
        shutil.copyfile(CONFIG_PATH, bak)
        if os.name != "nt":
            try:
                os.chmod(bak, 0o600)
            except OSError:
                pass
        return bak
    except OSError:
        return ""


def load_config(quiet=False):
    """读取 config.json，与 DEFAULT_CONFIG 深合并并刷新运行时参数。

    参数：
        quiet: 为 True 时不打印解析失败提示，由 doctor 等调用方统一汇总。
    返回：
        dict：完整配置。文件不存在时返回默认配置；字段缺失时用默认值补齐；
        旧版顶层键先经过 migrate_config() 迁移到 bank 分组。
    异常与副作用：
        文件损坏或不是 JSON 对象时，将原文件备份为 config.json.bak 后回退
        默认配置；读取成功时若 POSIX 权限宽于 0600 会自动收紧。
    """
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
            cfg = _deep_merge(cfg, migrate_config(data))
            # 旧版本可能把 config.json 写成 644；文件包含 Cookie，读取时收紧为 600
            try:
                if os.name != "nt" and (os.stat(CONFIG_PATH).st_mode & 0o077):
                    os.chmod(CONFIG_PATH, 0o600)
            except OSError:
                pass
        except Exception as e:  # noqa
            bak = _backup_broken_config()
            if not quiet:
                extra = ("（已备份到 %s）" % os.path.basename(bak)) if bak else ""
                say(f"config.json 读不出来，用默认配置：{e}{extra}")
    apply_runtime_config(cfg)
    return cfg


def _private_write(tmp, path):
    """将临时文件设为 0600 后原子替换到目标路径。

    config.json 含 Cookie，state.json 含账号运行数据，两者都通过这里落盘。
    替换由 os.replace 完成，同目录内原子生效；Windows 上 chmod 失败不影响替换。
    """
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, path)


def save_config(cfg):
    """保存配置并刷新运行时参数。

    先写入同目录的 config.json.tmp，再经 _private_write() 设为 0600 并原子替换
    config.json；最后调用 apply_runtime_config()，让人工、打字体、日志等全局
    参数立即生效。写入失败会抛出 OSError，由调用方决定是否提示。
    """
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    _private_write(tmp, CONFIG_PATH)
    apply_runtime_config(cfg)


def _claim_ts(item):
    """读取红包领取记录的时间戳：新版写 ts，旧记录写 time，两种字段均兼容。"""
    if not isinstance(item, dict):
        return 0.0
    for key in ("ts", "time"):
        try:
            v = float(item.get(key) or 0)
            if v:
                return v
        except (TypeError, ValueError):
            pass
    return 0.0


def red_claim_summary(state, now=None):
    """统计 state.red_claimed 的今日、近 7 天与累计红包记录。

    返回 {today_count, today_amount, week_count, week_amount, total_count, total_amount}；
    金额按记录 amount 累加，时间兼容 ts 与旧字段 time。
    """
    now = time.time() if now is None else float(now)
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    week_cut = now - 7 * 86400
    out = {"today_count": 0, "today_amount": 0.0, "week_count": 0,
           "week_amount": 0.0, "total_count": 0, "total_amount": 0.0}
    for item in state.get("red_claimed") or []:
        if not isinstance(item, dict):
            continue
        try:
            amt = float(item.get("amount") or 0)
        except (TypeError, ValueError):
            amt = 0.0
        ts = _claim_ts(item)
        out["total_count"] += 1
        out["total_amount"] = round(out["total_amount"] + amt, 2)
        if ts and time.strftime("%Y-%m-%d", time.localtime(ts)) == today:
            out["today_count"] += 1
            out["today_amount"] = round(out["today_amount"] + amt, 2)
        if ts and ts >= week_cut:
            out["week_count"] += 1
            out["week_amount"] = round(out["week_amount"] + amt, 2)
    return out


def load_state():
    """读 state.json；文件不存在或损坏时用 DEFAULT_STATE。

    与默认状态递归合并：旧文件缺少的顶层字段和嵌套字段补上默认值，
    已有字段（包括旧版留下的额外字段）原样保留；red_claimed 里只有
    time 没有 ts 的旧记录会补上 ts，供统计和界面读取。
    """
    st = copy.deepcopy(DEFAULT_STATE)
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                st = _deep_merge(DEFAULT_STATE, data)
        except Exception:
            pass
    for item in st.get("red_claimed") or []:
        if isinstance(item, dict) and not item.get("ts"):
            ts = _claim_ts(item)
            if ts:
                item["ts"] = ts
    return st


def save_state(state):
    """保存运行状态。

    将 state 写入同目录的 state.json.tmp，经 _private_write() 设为 0600 后原子
    替换 state.json。状态文件用于跨进程恢复调度，写盘失败不会中断当前流程，
    因此这里捕获全部异常并忽略。
    """
    tmp = STATE_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        _private_write(tmp, STATE_PATH)
    except Exception:
        pass


def append_history(rec):
    """向 history.jsonl 追加一条 JSON 记录。

    追加完成后按 logging.history_max_lines 截断，只保留最新的 N 行（0 表示
    不限）。历史记录属于辅助信息，写盘或截断失败均静默忽略，不影响已完成的
    论坛操作。
    """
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


def record_manual_event(action, ok, summary, **fields):
    """把一次手动写操作追加到 history.jsonl。

    action 是 shop_buy / vip_renew / transfer / withdraw 之一；ok 记录操作
    是否成功；summary 是 history 命令显示的一行摘要；其余字段原样写入，
    例如商品 ID、数量、金额、币种、错误原因。写历史失败由 append_history
    静默处理，不影响已经完成的论坛操作。
    """
    now = time.time()
    rec = {
        "ts": now,
        "date": time.strftime("%Y-%m-%d", time.localtime(now)),
        "kind": "manual",
        "action": action,
        "ok": bool(ok),
        "summary": str(summary or ""),
    }
    rec.update(fields)
    append_history(rec)


def record_shop_buy(r, item_id, qty):
    """记录一次手动商店购买（成功或失败）及其金额、币种和结果消息。"""
    name = r.get("item") or ("商品 %s" % item_id)
    cost = r.get("cost")
    if cost is None:
        cost = r.get("price")
    if cost is not None:
        try:
            cost = float(cost)
        except (TypeError, ValueError):
            cost = None
    cur = str(r.get("currency") or "")
    if cost is not None:
        summary = "%s × %d，%s %s" % (name, qty, fmt_money(cost), cur)
    else:
        summary = "%s × %d" % (name, qty)
    record_manual_event("shop_buy", bool(r.get("ok")), summary,
                        item_id=item_id, item=name, quantity=qty,
                        cost=cost, currency=cur,
                        message=str(r.get("message") or ""))


def record_vip_renew(r, plan="", cost=None):
    """记录一次手动 VIP 续费（成功或失败）；dry-run 不应调用本函数。"""
    plan = str(r.get("plan") or plan or "VIP")
    if cost is None:
        cost = r.get("cost")
    if cost is not None:
        try:
            cost = float(cost)
        except (TypeError, ValueError):
            cost = None
    if cost is not None:
        summary = "续费 %s，%s 金粒" % (plan, fmt_money(cost))
    else:
        summary = "续费 %s" % plan
    record_manual_event("vip_renew", bool(r.get("renewed")), summary,
                        plan=plan, cost=cost, currency="金粒",
                        message=str(r.get("reason") or ""))


def record_transfer(to_user, amount, r):
    """记录一次手动转账（成功或失败）。

    参数：
        to_user: 收款用户名。
        amount: 转账金额；无法转成 float 时原样保存。
        r: do_transfer() 的结果字典，读取 ok 和 message 字段。
    写入字段：action=transfer、to、amount、currency=金粒、message、summary。
    """
    try:
        amt = float(amount)
        summary = "给 %s 转账 %s 金粒" % (to_user, fmt_money(amt))
    except (TypeError, ValueError):
        amt = amount
        summary = "给 %s 转账 %s 金粒" % (to_user, amount)
    record_manual_event("transfer", bool(r.get("ok")), summary,
                        to=str(to_user), amount=amt, currency="金粒",
                        message=str(r.get("message") or ""))


def record_withdraw(amount, r):
    """记录一次手动取款（成功或失败）；dry-run 不应调用本函数。"""
    try:
        amt = float(amount)
        summary = "取款 %s 金粒" % fmt_money(amt)
    except (TypeError, ValueError):
        amt = amount
        summary = "取款 %s 金粒" % amount
    ok = (not r.get("skipped")) and float(r.get("withdrawn") or 0) > 0
    record_manual_event("withdraw", ok, summary,
                        amount=amt, withdrawn=float(r.get("withdrawn") or 0),
                        currency="金粒", wallet_after=r.get("wallet_after"),
                        deposit_after=r.get("deposit_after"),
                        message=str(r.get("reason") or ""))


def _manual_spend_text(recs):
    """按币种汇总手动记录金额，返回「金额 币种」文本；没有金额返回 0。"""
    totals = {}
    for r in recs:
        cur = str(r.get("currency") or "金粒")
        val = r.get("cost")
        if val is None:
            val = r.get("amount")
        try:
            val = float(val or 0)
        except (TypeError, ValueError):
            val = 0.0
        if val:
            totals[cur] = totals.get(cur, 0.0) + val
    if not totals:
        return "0"
    return " · ".join("%s %s" % (fmt_money(v), k) for k, v in totals.items())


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
    """标准库 HTTP 后端使用的 Cookie 容器。

    对外提供与 requests.Session.cookies 相同的常用接口：set(name, value,
    domain, path) 写入或覆盖一条 Cookie，迭代时依次产出 Cookie 对象（含
    name / value 属性）。底层直接操作 http.cookiejar.CookieJar，服务端返回的
    Set-Cookie 与手工写入的 Cookie 共用同一个 jar。
    """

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
    """未安装 requests 时使用的标准库 HTTP 会话。

    对外接口对齐 requests.Session 中用到的部分：
        headers        默认请求头字典，可在实例上直接更新；
        cookies        _UrllibCookies，支持 set() 与迭代；
        request(...)   发请求并返回 _UrllibResponse。
    基于 urllib.request.OpenerDirector + HTTPCookieProcessor 实现，自动处理
    Cookie 回传、302 重定向与 POST 表单编码；HTTP 4xx/5xx（包括 WAF 常用的
    468）不抛异常，而是与正常响应一样返回状态码和正文。
    """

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


def env_report(quiet=False):
    """基础环境自检，返回 (ok, lines)；quiet 透传给 load_config()。"""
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
    cfg = load_config(quiet=quiet)
    lines.append("Cookie   " + ("已配置" if cfg.get("cookies") else "未配置（面板里选「更新 Cookie」）"))
    return ok, lines


# ---------------------------------------------------------------------------
# 网络层
# ---------------------------------------------------------------------------

class WafBlocked(Exception):
    """被雷池 WAF 的 JS 安全验证拦了（cookie 里的 sl_* 失效 / 没有）。"""


class NotLoggedIn(Exception):
    """登录态缺失或已失效：页面 data-logged-in="false" 或跳转到登录 / 两步验证页。"""


def _num(s):
    """把带千分位逗号的金额文本（如「1,234.50」）转成 float，空串会抛 ValueError。"""
    return float(str(s).replace(",", "").strip())


class MineBBS:
    """MineBBS 站内 HTTP 会话与安全边界。

    根据环境自动选择 requests.Session（已安装且未设置 MINEBBS_HTTP=urllib）
    或内置 _UrllibSession。所有请求经 _safe_url() 限定到 www.minebbs.com，
    经 _req() 统一应用超时、随机停顿和请求计数；Cookie 从 cfg["cookies"] 注入，
    服务端续期后的 Cookie 由 sync_cookies() 合并回配置。
    http.timeout / http.pace_min / http.pace_max 每次读取当前配置，修改后对
    后续请求生效。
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
        self.pace = True          # True = 每次请求后随机等待 pace_min~pace_max 秒，控制请求节奏
        self.request_count = 0

    def cookie_dict(self):
        """返回当前会话中的 Cookie 字典（name → value），供同步与脱敏展示使用。"""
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

    @staticmethod
    def _safe_url(path):
        """把请求路径收敛到本站：只接受 / 开头的站内路径或 www.minebbs.com 的 HTTPS URL。

        页面里解析出的 form action / 红包链接 / 跳转地址都不可信。如果直接
        把「https://别的站/...」交给会话，Cookie 虽然按域隔离，但请求本身
        会被带到站外（SSRF / 探测内网）。这里统一拦住，非本站一律报错。
        """
        raw = str(path or "").strip()
        if raw.startswith("/") and not raw.startswith("//"):
            return BASE + raw
        try:
            u = urllib.parse.urlsplit(raw)
        except Exception:
            raise ValueError("非法请求地址：%r" % (raw[:60],))
        if u.scheme == "https" and u.netloc == "www.minebbs.com":
            return raw
        raise ValueError("拒绝请求站外地址：%r" % (raw[:60],))

    def _req(self, method, path, **kw):
        """发送一次站内请求并返回原始响应对象。

        参数：
            method: "GET" / "POST" 等 HTTP 方法。
            path: 站内路径或 www.minebbs.com 的 HTTPS URL，先经 _safe_url() 校验；
                站外地址抛 ValueError。
            **kw: 透传给底层会话的 timeout / data / headers 等参数。
        异常：
            底层网络异常统一包装为 RuntimeError("网络错误：...")。
        副作用：
            request_count 加 1；pace 为真且 pace_max > 0 时，按配置区间随机等待。
        """
        url = self._safe_url(path)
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
        """发送 GET 请求，返回 (status_code, text)。路径校验与限速见 _req()。"""
        r = self._req("GET", path, **kw)
        return r.status_code, r.text

    def post(self, path, data=None, headers=None, **kw):
        """发送 POST 请求，返回 (status_code, text)。

        默认附带 Referer=https://www.minebbs.com/ 与 Origin=https://www.minebbs.com，
        调用方可通过 headers 覆盖；data 由底层会话按表单编码。
        """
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

def _nav_badge(html, marker):
    """读导航栏某个入口的未读角标（data-badge）。

    marker 是入口链接 href（如 /account/alerts）。首页里同一个 href 会出现
    两次（带角标的图标按钮 + 下拉菜单第一项），只认带 data-badge 的那个。
    """
    pat = r'<a\b[^>]*href="' + re.escape(marker) + r'"[^>]*>'
    for m in re.finditer(pat, html):
        tag = m.group(0)
        bm = re.search(r'data-badge="(\d+)"', tag)
        if bm:
            return int(bm.group(1))
    return None


def _unescape_text(fragment):
    """把 HTML 片段去标签、反转义、清控制字符、压空白，得到可显示的纯文本。"""
    import html as _h
    txt = re.sub(r"<br\s*/?>", " ", str(fragment), flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = _h.unescape(txt)
    return re.sub(r"\s+", " ", clean_text(txt)).strip()


def parse_home(html):
    """解析首页 HTML：登录态、昵称、签到状态与次数、钱包余额、钻石 / 紫水晶和未读角标。

    返回 parse_home 快照字典；未出现的字段保留 None 或空串，不抛出解析异常。
    """
    d = {
        "logged_in": 'data-logged-in="true"' in html,
        "username": "",
        "signed": "今日签到已完成" in html,
        "signed_count": None,
        "sign_count": None,
        "month_reward": None,
        "wallet": None,
        "diamonds": None,       # 钻石余额（货币菜单里的 <dt>钻石</dt><dd>0 钻石</dd>）
        "crystals": None,       # 紫水晶余额
        "alerts_unread": None,  # 未读提醒数（data-badge）
        "pm_unread": None,      # 未读私信数
    }
    m = re.search(r'<span class="p-navgroup-linkText">(.*?)</span>', html, re.S)
    if m:
        d["username"] = _unescape_text(m.group(1))
    m = re.search(r"今日已有\s*<strong>\s*(\d+)\s*</strong>\s*人签到", html)
    if m:
        d["signed_count"] = int(m.group(1))
    m = re.search(r"签到次数</span>\s*<span class=\"mjc-stat-value\">\s*([\d,]+)", html)
    if m:
        d["sign_count"] = int(m.group(1).replace(",", ""))
    m = re.search(r"本月奖励</span>\s*<span class=\"mjc-stat-value\">\s*([\d,.]+)\s*金粒", html)
    if m:
        d["month_reward"] = _num(m.group(1))
    for label, key in (("金粒", "wallet"), ("钻石", "diamonds"), ("紫水晶", "crystals")):
        m = re.search(r"<dt>\s*" + label + r"\s*</dt>\s*<dd>\s*([\d,.]+)\s*" + label, html)
        if m:
            d[key] = _num(m.group(1))
    d["alerts_unread"] = _nav_badge(html, "/account/alerts")
    d["pm_unread"] = _nav_badge(html, "/direct-messages/")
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
    """解析银行页 HTML：当前存款、日利率、上次结息时间与钱包金粒余额。

    返回 {deposit, rate, last_interest, wallet}；未识别字段为 None。
    """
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


def _parse_tx_time(text):
    """把流水里的时间（2026/12/26， 12:14 或 2026-12-26 12:14）转成本地时间戳；失败返回 None。"""
    t = clean_text(text)
    m = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})[，,\s]+(\d{1,2}):(\d{2})", t)
    if not m:
        return None
    try:
        return time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)),
                            int(m.group(4)), int(m.group(5)), 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None


def parse_tx(html, limit=10):
    """从金粒流水页读最近 limit 条记录。

    返回的每条记录尽量带全下面这些字段（页面结构缺失时对应值留空/None，
    老调用方只读 event / amount / time 也不受影响）：
      event      事件名（页面上的中文，如「红包」「存入银行」「出售资源」）
      amount     金额，带正负（收入 +，支出 -）
      currency   货币名（金粒 / 钻石 / 紫水晶）
      time       原始时间文本
      ts         本地时间戳（解析不了为 None）
      key        事件接口 key（href 里 bonus.4034485 的 bonus）
      id         交易流水号（#4034485 里的数字）
      url        详情链接（站内相对路径）
      trigger    触发用户
      desc       描述（例如「出售了 VeinMiner｜连锁采集」）
    """
    import html as _h
    out = []
    for m in re.finditer(r'<tr class="dataList-row[^"]*">(.*?)</tr>', html, re.S):
        row = m.group(1)
        if "dataList-row--header" in row:
            continue
        tm = re.search(r'<a\b[^>]*href="(/credits/transactions/[^"]+)"[^>]*>(.*?)</a>', row, re.S)
        am = re.search(r"([+-])\s*([\d,]+(?:\.\d+)?)\s*(金粒|钻石|紫水晶)", row)
        if not (tm and am):
            continue
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        tim = re.search(r'<span class="dataList-secondRow">\s*([^<]+?)\s*</span>', row)
        time_text = _unescape_text(tim.group(1)) if tim else ""
        if not time_text:
            # 有的模板把时间放在 <time title="..."> 里
            tt = re.search(r'<time\b[^>]*title="([^"]+)"', row)
            if tt:
                time_text = _h.unescape(tt.group(1))
        href = _h.unescape(tm.group(1))
        km = re.match(r"/credits/transactions/([^/]+?)(?:\.(\d+))?/?$", href)
        key = km.group(1) if km else ""
        tid = None
        if km and km.group(2):
            tid = km.group(2)
        else:
            idm = re.search(r"#(\d+)", row)
            if idm:
                tid = idm.group(1)
        trigger = ""
        if len(cells) >= 4:
            trigger = _unescape_text(cells[3])
        desc = ""
        if len(cells) >= 6:
            desc = _unescape_text(cells[5])
        elif len(cells) >= 5:
            # 老模板 / 测试夹具只有 5 列：最后一列就是描述或空
            last = _unescape_text(cells[-1])
            if last and am.group(0).replace(" ", "") not in last.replace(" ", ""):
                desc = last
        amount = _num(am.group(1) + am.group(2))
        out.append({
            "event": _unescape_text(tm.group(2)),
            "amount": amount,
            "currency": am.group(3),
            "time": time_text,
            "ts": _parse_tx_time(time_text),
            "key": key,
            "id": tid,
            "url": href,
            "trigger": trigger,
            "desc": desc,
        })
        if len(out) >= limit:
            break
    return out


_ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")


def _tag_attrs(tag):
    """把 HTML 标签里的属性解析成小写 key 的字典（支持双引号、单引号、无引号）。"""
    d = {}
    for m in _ATTR_RE.finditer(tag):
        val = m.group(2) if m.group(2) is not None else (
            m.group(3) if m.group(3) is not None else (m.group(4) or ""))
        d[m.group(1).lower()] = val
    return d


def _form_fields(form_html):
    """从一段表单 HTML 里抽出所有带 name 的字段。

    支持 input / button / textarea / select，单双引号和无引号属性都能读；
    跳过 disabled 字段（浏览器不会提交它们）。返回 [(name, value)] 列表，
    顺序和页面一致。调用方一般转成 dict 再覆盖要填的值。
    """
    import html as _h
    fields = []
    tag_re = re.compile(r"<input\b[^>]*>|<button\b[^>]*>|<textarea\b[^>]*>|<select\b[^>]*>", re.I)
    for im in tag_re.finditer(form_html):
        raw = im.group(0)
        low = raw.lower()
        attrs = _tag_attrs(raw)
        name = attrs.get("name")
        if not name or "disabled" in attrs:
            continue
        if low.startswith("<input"):
            typ = (attrs.get("type") or "text").lower()
            if typ in ("submit", "button", "reset", "image", "file"):
                continue
            if typ in ("checkbox", "radio") and "checked" not in attrs:
                continue
            val = attrs.get("value", "")
            if typ in ("checkbox", "radio") and "value" not in attrs:
                val = "1"
            fields.append((name, _h.unescape(val)))
        elif low.startswith("<button"):
            typ = (attrs.get("type") or "submit").lower()
            if typ != "submit":
                continue
            fields.append((name, _h.unescape(attrs.get("value", ""))))
        elif low.startswith("<textarea"):
            end = re.search(r"</textarea\s*>", form_html[im.end():], re.I)
            body = form_html[im.end():im.end() + end.start()] if end else ""
            fields.append((name, _h.unescape(body).strip()))
        else:  # select：取 selected 的 option，没有就取第一个
            end = re.search(r"</select\s*>", form_html[im.end():], re.I)
            inner = form_html[im.end():im.end() + end.start()] if end else ""
            opts = re.findall(r"<option\b([^>]*)>(.*?)</option>", inner, re.S | re.I)
            chosen = ""
            for oattrs, otext in opts:
                oa = _tag_attrs(oattrs)
                if "selected" in oattrs.lower() or "selected" in oa:
                    chosen = oa.get("value", _unescape_text(otext))
                    break
            if not chosen and opts:
                oa = _tag_attrs(opts[0][0])
                chosen = oa.get("value", _unescape_text(opts[0][1]))
            fields.append((name, _h.unescape(chosen)))
    return fields


def find_form(html, class_keyword=None, action_keyword=None):
    """返回第一个匹配的表单 (action, fields) 或 None。

    同时支持双引号、单引号、无引号的 action 属性；缺 _xfToken 时退回用
    页面里的 data-csrf 补上（XenForo 两种写法都有）。
    """
    for fm in re.finditer(r"<form\b[^>]*>", html, re.I):
        tag = fm.group(0)
        if class_keyword and class_keyword not in tag:
            continue
        start = fm.end()
        end = html.lower().find("</form>", start)
        if end < 0:
            continue
        inner = html[start:end]
        if action_keyword and action_keyword not in (tag + inner[:400]):
            continue
        attrs = _tag_attrs(tag)
        action = attrs.get("action", "")
        fields = _form_fields(inner)
        if not any(k == "_xfToken" for k, _ in fields):
            cm = re.search(r'data-csrf="([^"]+)"', html)
            if cm:
                fields.append(("_xfToken", cm.group(1)))
        return action, fields
    return None


def iter_forms(html):
    """遍历页面里的所有表单，返回 [(action, method, fields, tag)]。"""
    out = []
    low = html.lower()
    for fm in re.finditer(r"<form\b[^>]*>", html, re.I):
        tag = fm.group(0)
        end = low.find("</form>", fm.end())
        if end < 0:
            continue
        attrs = _tag_attrs(tag)
        action = attrs.get("action", "")
        method = (attrs.get("method") or "get").lower()
        fields = _form_fields(html[fm.end():end])
        if not any(k == "_xfToken" for k, _ in fields):
            cm = re.search(r'data-csrf="([^"]+)"', html)
            if cm:
                fields.append(("_xfToken", cm.group(1)))
        out.append((action, method, fields, tag))
    return out


def resolve_site_url(path):
    """把页面里的相对路径或本站 URL 统一成以 / 开头的站内路径；站外地址返回 None。"""
    import html as _h
    raw = _h.unescape(str(path or "")).strip()
    if not raw:
        return None
    if raw.startswith("/") and not raw.startswith("//"):
        return raw
    try:
        u = urllib.parse.urlsplit(raw)
    except Exception:
        return None
    if u.scheme == "https" and u.netloc == "www.minebbs.com":
        return u.path + (("?" + u.query) if u.query else "")
    return None


# ---------------------------------------------------------------------------
# 业务动作（不带动画，CLI / 面板 / 守护进程共用）
# ---------------------------------------------------------------------------

def fetch_home(client):
    """请求首页并解析为快照，返回 (html, snap)。

    参数 client 为 MineBBS 会话。WAF 拦截抛 WafBlocked；页面未登录抛
    NotLoggedIn；HTTP >= 400 抛 RuntimeError。
    """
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
    """请求一次首页并返回当前钱包金粒数；页面未给出余额时返回 None。"""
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
    url = resolve_site_url(action) or "/"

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
# v2.6.0 新能力：VIP / 取款 / 账本 / 社区 / 商店 / 转账
# ---------------------------------------------------------------------------
# 这一大段函数都不依赖交互界面：CLI 子命令、面板、守护进程共用。
# 涉及花钱或写操作的函数都只负责「真的去做」，要不要做、要不要确认由上层
# （CLI 参数 / 面板开关 / 守护配置）决定，方便单测里完全离线验证。

def _page_error(html):
    """从 XenForo 响应里提取红色错误提示（blockMessage--error），没有返回空串。"""
    m = re.search(r'blockMessage--error[^>]*>(.*?)</div>', html, re.S)
    if not m:
        return ""
    return _unescape_text(m.group(1))


# ---- VIP 会员 -------------------------------------------------------------

_VIP_PRICE_RE = re.compile(r"([\d,]+(?:\.\d+)?)\s*(金粒|钻石|紫水晶)\s*(?:/\s*([^\s<，,;；)）]+))?")
_VIP_PURCHASE_RE = re.compile(r'(?:href|action)=["\'](/account/upgrades/(\d+)/purchase[^"\']*)["\']')

# 官方公告里的 VIP 套餐档位。
# 来源：
#   - 2020-04-22《MineBBSのVIP会员正式推出》 https://www.minebbs.com/threads/minebbs-vip.3703/
#     月度会员 1000 金粒/月。
#   - 2021-02-18《增加半年、年度VIP套餐》 https://www.minebbs.com/threads/vip.6170/
#     公告截图列出：兑换月度会员 1000金粒/月、兑换半年会员 5000金粒/半年、
#     兑换年度会员 10000金粒/年；并注明「需等现有套餐过期后才能兑换新套餐」。
# 实测当前账号在会员有效期内打开 /account/upgrades 时，XenForo 只渲染
# 「已购买升级资格」区块，其他档位不出现在 HTML 里。因此当页面只解析出一个
# 有效中的已购套餐、没有任何购买入口时，用这份官方公告目录补齐展示；补出的
# 条目只显示参考价，不设置购买入口。等会员过期、页面重新列出可购套餐后，解析结果会按
# 套餐名合并并采用页面上的最新价格与真实入口。
KNOWN_VIP_PLANS = (
    {"name": "兑换月度会员", "cost": 1000.0, "currency": "金粒", "period": "月"},
    {"name": "兑换半年会员", "cost": 5000.0, "currency": "金粒", "period": "半年"},
    {"name": "兑换年度会员", "cost": 10000.0, "currency": "金粒", "period": "年"},
)


def _vip_option_price_text(opt):
    """把套餐字典的 cost / currency / period 拼成「1,000.00 金粒 / 月」文本；无价格返回「价格未知」。"""
    if not opt or opt.get("cost") is None:
        return "价格未知"
    txt = "%s %s" % (fmt_money(opt.get("cost")), opt.get("currency") or "金粒")
    if opt.get("period"):
        txt += " / " + str(opt["period"])
    return txt


def _vip_headings(html):
    """返回所有 block-header 的位置和文本，用来判断某个升级项属于已购还是可购区。"""
    out = []
    for m in re.finditer(r'<h[1-6]\b[^>]*class="[^"]*block-header[^"]*"[^>]*>(.*?)</h[1-6]>', html, re.S):
        out.append((m.start(), _unescape_text(m.group(1))))
    return out


def _vip_heading_at(heads, pos):
    """返回 pos 位置之前最近的一个分区标题。

    参数：
        heads: _vip_headings() 的结果，元素为 (起始偏移, 标题文本)。
        pos: 当前套餐块或表单在 HTML 中的起始偏移。
    返回：
        str：该位置所属的最近标题（如「已购买升级资格」）；pos 在第一个标题
        之前时返回空串。用于判断套餐属于已购区还是可购区。
    """
    text = ""
    for hpos, htxt in heads:
        if hpos > pos:
            break
        text = htxt
    return text


def _iter_vip_li_blocks(html):
    """按 li 深度切出每个升级项的外层 <li> 块。

    页面里套餐说明还嵌着 <ul><li>特权…</li></ul>，不能用非贪婪正则切 li，
    这里做一次简单的标签深度扫描，拿到完整的外层块。
    """
    depth = 0
    start = None
    for m in re.finditer(r'<li\b[^>]*>|</li>', html, re.I):
        tok = m.group(0).lower()
        if tok.startswith("</"):
            if depth > 0:
                depth -= 1
            if depth == 0 and start is not None:
                yield start, html[start:m.end()]
                start = None
        else:
            if depth == 0:
                start = m.start()
            depth += 1


def _parse_vip_option_block(block, heading=""):
    """解析单个 VIP 升级项 HTML，返回套餐字典；不是升级项时返回 None。

    参数：
        block: 单个外层 <li> 或 formRow <dl> 的 HTML 片段。
        heading: 该片段所属分区标题，用来判断是否为已购区。
    解析顺序：
        1. formRow-label 取套餐名；不是升级项则返回 None；
        2. formRow-hint 或「价格 / 续费价」行匹配「金额 + 币种 + 周期」；
        3. 购买链接或 name=upgrade_id 取升级 ID 与购买入口；
        4. <time data-timestamp> 取到期时间。
    返回字段：
        name / cost / currency / period / upgrade_id / purchase_url /
        expires_ts / expires_text / purchased / available。没有价格、没有
        购买入口且没有到期时间的片段视为非套餐块并返回 None。
    """
    nm = re.search(r'<label[^>]*class="[^"]*formRow-label[^"]*"[^>]*>(.*?)</label>', block, re.S)
    if not nm:
        return None
    name = _unescape_text(nm.group(1)).strip(" ：:")
    hint = re.search(r'<dfn[^>]*class="[^"]*formRow-hint[^"]*"[^>]*>(.*?)</dfn>', block, re.S)
    hint_txt = _unescape_text(hint.group(1)) if hint else ""
    cost = currency = period = None
    pm = _VIP_PRICE_RE.search(hint_txt)
    if not pm:
        pm = re.search(r'<dt>\s*(?:价格|续费价)\s*</dt>\s*<dd[^>]*>(.*?)</dd>', block, re.S)
        if pm:
            pm = _VIP_PRICE_RE.search(_unescape_text(pm.group(1)))
    if pm:
        cost, currency = _num(pm.group(1)), pm.group(2)
        period = (pm.group(3) or "").strip() or None
    purchase_url = upgrade_id = None
    ur = _VIP_PURCHASE_RE.search(block)
    if ur:
        purchase_url = ur.group(1)
        upgrade_id = int(ur.group(2))
    if upgrade_id is None:
        im = re.search(r'name="upgrade_id"[^>]*value="(\d+)"', block)
        if im:
            upgrade_id = int(im.group(1))
    tm = re.search(r'<time\b[^>]*data-timestamp="(\d+)"[^>]*>(.*?)</time>', block, re.S)
    expires_ts = int(tm.group(1)) if tm else None
    expires_text = _unescape_text(tm.group(2)) if tm else ""
    purchased = ("已购买" in heading) or ("已购" in heading) or (expires_ts is not None)
    if cost is None and not purchase_url and expires_ts is None:
        return None
    return {
        "name": name, "cost": cost, "currency": currency or "", "period": period,
        "upgrade_id": upgrade_id, "purchase_url": purchase_url,
        "expires_ts": expires_ts, "expires_text": expires_text,
        "purchased": bool(purchased), "available": bool(purchase_url),
    }


def _vip_plan_core_name(name):
    """把套餐名压成核心词，用于匹配公告目录与页面上的同名档位。

    「兑换月度会员」「月度会员」「月度VIP」都归一成「月度」；只做名称匹配，
    价格和购买入口始终以页面解析结果为准。
    """
    s = re.sub(r"\s+", "", str(name or ""))
    for token in ("兑换", "VIP", "vip", "会员"):
        s = s.replace(token, "")
    return s


def _fill_active_vip_catalog(options, now):
    """会员有效期内页面只显示已购套餐时，补齐官方公告里的其他档位。

    仅在「页面只解析出一个已购且未到期、没有购买入口的套餐」时补齐，避免在
    已经能列出可购套餐的页面上多塞条目；补出来的项带 catalog=True，
    不设置 purchase_url，续费流程只使用页面上的真实购买入口。
    """
    if len(options) != 1:
        return options
    only = options[0]
    if only.get("purchase_url"):
        return options
    ts = only.get("expires_ts")
    if ts is None or ts <= now:
        return options
    out = list(options)
    for plan in KNOWN_VIP_PLANS:
        core = _vip_plan_core_name(plan["name"])
        exists = False
        for o in out:
            oc = _vip_plan_core_name(o.get("name"))
            if oc and (oc == core or (plan["period"] and oc == plan["period"])):
                exists = True
                break
            if (o.get("period") == plan["period"] and o.get("currency") == plan["currency"]
                    and o.get("cost") == plan["cost"]):
                exists = True
                break
        if not exists:
            out.append({
                "name": plan["name"], "cost": plan["cost"],
                "currency": plan["currency"], "period": plan["period"],
                "upgrade_id": None, "purchase_url": None,
                "expires_ts": None, "expires_text": "",
                "purchased": False, "available": False,
                "catalog": True, "source": "official_announcement",
            })
    return out


def _dedupe_vip_options(options):
    """同名或同升级 ID 的项合并。

    已购区通常不写升级 ID、可购区带 ID，同一套餐在已到期页面会同时出现
    两块；这里按「ID 对得上或名字相同」合并成一项，保留到期时间并补上
    购买入口，避免界面重复列出同一个套餐。
    """
    out = []
    for o in options:
        o = dict(o)
        base = None
        for cand in out:
            same_id = (o.get("upgrade_id") is not None
                       and cand.get("upgrade_id") is not None
                       and o["upgrade_id"] == cand["upgrade_id"])
            same_name = (o.get("name") and cand.get("name")
                         and o["name"] == cand["name"])
            if same_id or same_name:
                base = cand
                break
        if base is None:
            o["available"] = bool(o.get("purchase_url"))
            out.append(o)
            continue
        purchase_src = base if base.get("purchase_url") else (
            o if o.get("purchase_url") else None)
        expiry_src = base if base.get("expires_ts") is not None else (
            o if o.get("expires_ts") is not None else None)
        for k, v in o.items():
            if base.get(k) in (None, "", False) and v not in (None, "", False):
                base[k] = v
        if purchase_src is not None:
            # 价格/入口以带购买链接的区块为准（可能是站点刚调过价）
            for k in ("purchase_url", "upgrade_id", "cost", "currency", "period"):
                if purchase_src.get(k) not in (None, ""):
                    base[k] = purchase_src[k]
            # 页面给出真实入口后，这一项不再是公告参考价
            base["catalog"] = False
            base["source"] = "page"
        if expiry_src is not None:
            base["expires_ts"] = expiry_src.get("expires_ts")
            base["expires_text"] = expiry_src.get("expires_text") or ""
        base["purchased"] = bool(base.get("purchased") or o.get("purchased"))
        base["available"] = bool(base.get("purchase_url"))
    return out

def _current_vip_option(options, vip=None):
    """在套餐列表中按升级 ID、套餐名、到期或已购标记依次匹配当前套餐；找不到返回 None。"""
    vip = vip or {}
    opts = options or []
    vid = vip.get("upgrade_id")
    vname = vip.get("name") or ""
    for o in opts:
        if vid is not None and o.get("upgrade_id") is not None and o.get("upgrade_id") == vid:
            return o
    for o in opts:
        if vname and o.get("name") == vname:
            return o
    for o in opts:
        if o.get("purchased") or o.get("expires_ts") is not None:
            return o
    return None


def pick_vip_option(vip, preferred=None, require_purchase=False):
    """从解析出的套餐里挑一个。

    - preferred 可以填套餐名或升级 ID；填了就按它选，找不到返回 None。
    - require_purchase=True 时只考虑有购买入口的套餐：优先当前套餐；当前套餐
      在有效期内且没有入口时保持当前套餐；已到期或没有当前套餐时，选最便宜的
      可购买套餐。
    - require_purchase=False 用于界面展示：优先当前套餐，其次最便宜的套餐。
    """
    vip = vip or {}
    opts = list(vip.get("options") or [])
    if not opts and vip.get("purchase_url"):
        opts = [{
            "name": vip.get("name") or "", "cost": vip.get("cost"),
            "currency": vip.get("currency") or "金粒", "period": vip.get("period"),
            "upgrade_id": vip.get("upgrade_id"), "purchase_url": vip.get("purchase_url"),
            "expires_ts": vip.get("expires_ts"), "expires_text": vip.get("expires_text"),
            "purchased": bool(vip.get("expires_ts") is not None), "available": True,
        }]
    if not opts:
        return None
    pref = "" if preferred is None else str(preferred).strip()
    if pref:
        for o in opts:
            if pref == str(o.get("name") or "") or pref == str(o.get("upgrade_id") or ""):
                if require_purchase and not o.get("purchase_url"):
                    return None
                return o
        return None
    if require_purchase:
        cands = [o for o in opts if o.get("purchase_url")]
        if not cands:
            return None
        cur = _current_vip_option(opts, vip)
        if cur and cur.get("purchase_url"):
            return cur
        if cur and vip.get("active"):
            # 当前套餐有效且没有续费入口，不擅自换成其他档位
            return None
        return min(cands, key=lambda o: (o.get("cost") is None, o.get("cost") or 0))
    cur = _current_vip_option(opts, vip)
    if cur:
        return cur
    return min(opts, key=lambda o: (o.get("cost") is None, o.get("cost") or 0))


def parse_vip(html, now=None):
    """解析 /account/upgrades 页面里的 VIP 状态与所有可识别套餐。

    页面结构：每个套餐是 listPlain 里的一个 <li>，里面用 formRow-label 放
    套餐名、formRow-hint 放价格（如「1000金粒 / 月」），已购套餐带到期时间，
    可购买套餐带 /account/upgrades/<id>/purchase 链接。解析时把所有套餐都
    收进 options，解析页面上的全部套餐档位；顶部字段保持旧版兼容，指向当前
    套餐（没有当前套餐时指向最便宜的可购买套餐）。

    返回 dict 字段：
      active / expired / days_left / expires_ts / expires_text / name / cost /
      upgrade_id / purchase_url / renewable  兼容旧字段
      currency / period                       当前套餐的币种与周期
      options   所有套餐：[{name, cost, currency, period, upgrade_id,
                 purchase_url, expires_ts, expires_text, purchased, available}]
    """
    now = time.time() if now is None else float(now)
    options = []
    heads = _vip_headings(html)
    for st, block in _iter_vip_li_blocks(html):
        opt = _parse_vip_option_block(block, _vip_heading_at(heads, st))
        if opt:
            options.append(opt)
    if not options:
        # 兼容没有外层 li 的旧模板 / 测试夹具：按 formRow 的 dl 块再找一遍
        for m in re.finditer(r'<dl\b[^>]*class="[^"]*formRow[^"]*"[^>]*>(.*?)</dl>', html, re.S):
            opt = _parse_vip_option_block(m.group(0), _vip_heading_at(heads, m.start()))
            if opt:
                options.append(opt)
    if not options:
        # 更老的纯 div 模板：直接从「已购买升级资格」往后截一段找标签/价格/到期时间
        idx = html.find("已购买升级资格")
        if idx >= 0:
            opt = _parse_vip_option_block(html[idx:idx + 6000], "已购买升级资格")
            if opt:
                options.append(opt)
    options = _dedupe_vip_options(options)

    # 全局购买入口：部分模板把购买按钮放在 formRow 外面，旧版也是整页搜一次
    gurl = gid = None
    gm = _VIP_PURCHASE_RE.search(html)
    if gm:
        gurl, gid = gm.group(1), int(gm.group(2))
    if gurl:
        # 页面只有一个套餐或能按 ID 对上时补到对应套餐上
        attached = [o for o in options if o.get("purchase_url") == gurl or o.get("upgrade_id") == gid]
        if attached:
            for o in attached:
                if not o.get("purchase_url"):
                    o["purchase_url"] = gurl
                if o.get("upgrade_id") is None:
                    o["upgrade_id"] = gid
                o["available"] = True
        elif len(options) == 1 and not options[0].get("purchase_url"):
            options[0]["purchase_url"] = gurl
            options[0]["upgrade_id"] = gid
            options[0]["available"] = True

    # 没有 formRow-label 的老页面：用整页价格/购买链接兜底
    fallback_cost = fallback_cur = fallback_period = None
    fm = re.search(r'([\d,]+)\s*(金粒|钻石|紫水晶)\s*/\s*月', html)
    if fm:
        fallback_cost, fallback_cur, fallback_period = _num(fm.group(1)), fm.group(2), "月"
    if not options and (fallback_cost is not None or gurl):
        opt = {
            "name": "", "cost": fallback_cost, "currency": fallback_cur or "",
            "period": fallback_period, "upgrade_id": gid, "purchase_url": gurl,
            "expires_ts": None, "expires_text": "", "purchased": False,
            "available": bool(gurl),
        }
        options.append(opt)
    options = _dedupe_vip_options(options)
    options = _fill_active_vip_catalog(options, now)

    d = {
        "active": False, "name": "", "expires_ts": None, "expires_text": "",
        "days_left": None, "expired": False, "cost": None, "currency": "",
        "period": None, "upgrade_id": None, "purchase_url": None,
        "renewable": False, "options": options,
    }
    cur = _current_vip_option(options, {})
    if cur is None and options:
        buys = [o for o in options if o.get("purchase_url")]
        cur = min(buys, key=lambda o: (o.get("cost") is None, o.get("cost") or 0)) if buys else options[0]
    if cur:
        d["name"] = cur.get("name") or ""
        d["expires_ts"] = cur.get("expires_ts")
        d["expires_text"] = cur.get("expires_text") or ""
        d["cost"] = cur.get("cost")
        d["currency"] = cur.get("currency") or ""
        d["period"] = cur.get("period")
        d["upgrade_id"] = cur.get("upgrade_id")
        d["purchase_url"] = cur.get("purchase_url")
    if d["cost"] is None:
        d["cost"] = fallback_cost
        d["currency"] = fallback_cur or ""
        d["period"] = fallback_period
    if d["expires_ts"] is not None:
        d["expired"] = d["expires_ts"] <= now
        d["active"] = not d["expired"]
        d["days_left"] = max(0, int((d["expires_ts"] - now) // 86400))
    if d["purchase_url"] is None and options:
        # 当前套餐没有入口时，仅已到期或无当前套餐才用可购买套餐兜底；
        # 有效期内不把其他档位的入口当作当前套餐的续费入口。
        if d["expires_ts"] is None or d["expired"]:
            buys = [o for o in options if o.get("purchase_url")]
            if buys:
                cand = None
                for o in buys:
                    if (d["name"] and o.get("name") == d["name"]) or \
                            (d["upgrade_id"] is not None and o.get("upgrade_id") == d["upgrade_id"]):
                        cand = o
                        break
                if cand is None:
                    cand = min(buys, key=lambda o: (o.get("cost") is None, o.get("cost") or 0))
                d["purchase_url"] = cand.get("purchase_url")
                d["upgrade_id"] = cand.get("upgrade_id")
                if cand.get("cost") is not None:
                    d["cost"] = cand.get("cost")
                    d["currency"] = cand.get("currency") or d.get("currency") or ""
                    d["period"] = cand.get("period")
    if d["purchase_url"] is None and gurl:
        # 没有任何套餐块的老模板里页面唯一入口仍可当作续费入口
        if not options and d["expires_ts"] is None:
            d["purchase_url"] = gurl
            if d["upgrade_id"] is None:
                d["upgrade_id"] = gid
    d["renewable"] = bool(d["purchase_url"])
    return d


def vip_reminder(vip, cfg, now=None):
    """根据 VIP 到期天数与 vip.remind_days 生成一次性提醒文本；无需提醒返回空串。"""
    if not vip:
        return ""
    vc = cfg.get("vip") or {}
    now = time.time() if now is None else float(now)
    if not vip.get("active"):
        if vip.get("expires_ts"):
            return "VIP 已到期（%s）" % (vip.get("expires_text") or "")
        return ""
    days = vip.get("days_left")
    if days is None:
        return ""
    remind = vc.get("remind_days") or [3, 1]
    try:
        remind = [int(x) for x in remind]
    except Exception:
        remind = [3, 1]
    if days <= 0:
        return "VIP 今天到期（%s）" % (vip.get("expires_text") or "")
    if days in remind or days <= 1:
        return "VIP 还有 %d 天到期（%s）" % (days, vip.get("expires_text") or "")
    return ""


def do_vip_renew(client, cfg, force=False, dry_run=False, option=None):
    """尝试续费 VIP，返回操作结果字典。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置，读取 vip.upgrades_path / renew_days_before /
            preferred_plan / cost_gold。
        force: 为 True 时跳过剩余天数阈值判断，但仍要求页面存在购买入口。
        dry_run: 为 True 时只解析页面并检查入口，不读取购买页也不提交表单。
        option: 指定套餐名或升级 ID，优先于 vip.preferred_plan。
    套餐选择：
        先看 option / preferred_plan；未指定时优先当前套餐。当前套餐有效但
        没有续费入口时保持当前档位并返回跳过原因；已到期或没有当前套餐时
        选择最便宜的可购买套餐。
    返回字段：
        attempted（是否提交过 POST）、renewed（有效期是否延长）、skipped、
        reason、plan、cost、vip_before、vip_after、purchase_url、
        would_renew（dry-run 且找到入口时）。
    异常：
        页面被 WAF 拦截抛 WafBlocked；HTTP 状态码 >= 400 抛 RuntimeError。
    """
    vc = cfg.get("vip") or {}
    path = str(vc.get("upgrades_path") or "/account/upgrades")
    res = {"attempted": False, "renewed": False, "skipped": False, "reason": "",
           "plan": None, "cost": None, "vip_before": None, "vip_after": None,
           "purchase_url": None}
    status, html = client.get(path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("兑换 VIP 页面返回 HTTP %s" % status)
    vip = parse_vip(html)
    res["vip_before"] = vip
    res["vip_after"] = vip
    days_before = float(vc.get("renew_days_before", 2) or 0)
    if vip.get("active") and vip.get("days_left") is not None \
            and vip["days_left"] > days_before and not force:
        res["skipped"] = True
        res["reason"] = "VIP 还有 %d 天到期，未到续费阈值（剩 %g 天以内才续）" % (
            vip["days_left"], days_before)
        return res
    pref = option if option not in (None, "") else vc.get("preferred_plan")
    chosen = pick_vip_option(vip, preferred=pref, require_purchase=True)
    if chosen:
        plan_name = chosen.get("name") or vip.get("name") or "VIP"
        cost = chosen.get("cost")
        purchase_path = chosen.get("purchase_url") or ""
    else:
        plan_name = vip.get("name") or "VIP"
        cost = vip.get("cost")
        purchase_path = ""
    if pref and chosen is None:
        res["skipped"] = True
        opts = vip.get("options") or []
        matched = None
        for o in opts:
            if str(pref) in (str(o.get("name") or ""), str(o.get("upgrade_id") or "")):
                matched = o
                break
        if matched is None:
            res["reason"] = "没有找到可购买套餐「%s」" % pref
        else:
            res["reason"] = "选定的套餐「%s」在当前页面没有购买入口" % pref
            res["plan"] = matched.get("name") or str(pref)
            if matched.get("cost") is not None:
                res["cost"] = float(matched["cost"])
        return res
    if cost is None:
        cost = vc.get("cost_gold", 1000) or 1000
    res["cost"] = float(cost)
    res["plan"] = plan_name
    purchase = resolve_site_url(purchase_path)
    if not purchase:
        res["skipped"] = True
        if vip.get("active"):
            res["reason"] = "VIP 仍在有效期内，当前套餐没有续费入口（到期后才会出现购买按钮）"
        else:
            res["reason"] = "兑换页没找到%s的购买入口（可能已下架或改成别的升级 ID）" % (
                ("「%s」" % plan_name) if plan_name else "VIP")
        return res
    res["purchase_url"] = purchase
    if dry_run:
        res["would_renew"] = True
        return res
    status, ph = client.get(purchase)
    if is_waf(status, ph):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("VIP 购买页返回 HTTP %s" % status)
    form = find_form(ph, action_keyword=purchase) or find_form(ph, action_keyword="/account/upgrades/")
    if not form:
        res["reason"] = "VIP 购买页没找到提交表单（可能页面改了）"
        return res
    action, fields = form
    data = dict(fields)
    submit_to = resolve_site_url(action) or purchase
    res["attempted"] = True
    human_pause(0.8, 2.0)
    status, rh = client.post(submit_to, data, headers={
        "Referer": BASE + path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    status2, html2 = client.get(path)
    if is_waf(status2, html2):
        raise WafBlocked()
    vip2 = parse_vip(html2)
    res["vip_after"] = vip2
    before_ts = vip.get("expires_ts") or 0
    after_ts = vip2.get("expires_ts") or 0
    renewed = bool(after_ts and (after_ts > before_ts or not vip.get("active")))
    if renewed:
        res["renewed"] = True
        res["reason"] = "续费成功，新到期时间 %s" % (vip2.get("expires_text") or "")
    elif err:
        res["reason"] = "提交失败：" + err
    else:
        res["reason"] = "提交后有效期没有变化（可能金粒不足或站点限制了续费）"
    return res

def maybe_auto_renew_vip(client, cfg, state=None, wallet=None, on_msg=None):
    """自动续费入口：在配置开启、进入续费窗口且余额充足时提交续费。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 vip.auto_renew / preferred_plan /
            renew_days_before / min_gold_reserve / cost_gold。
        state: 可选的运行状态字典；成功后写 vip_last_renew，完成检查后写
            vip_auto_last_date，WAF 或异常时不写当天标记以便重试。
        wallet: 当前钱包金粒数；为 None 时在需要时请求首页读取。
        on_msg: 可选字符串回调，用于面板或日志输出跳过、成功、失败原因。
    返回：
        dict：skipped、renewed、reason，以及续费流程补充的 plan / cost 等字段。
    调用时机：
        面板启动 bootstrap、一键执行与守护进程每日流程开头；同一天只检查
        一次，避免每次刷新重复请求兑换页。
    """
    vc = cfg.get("vip") or {}
    res = {"skipped": True, "renewed": False, "reason": ""}
    if not vc.get("auto_renew", False):
        res["reason"] = "未开启自动续费"
        return res
    today = time.strftime("%Y-%m-%d")
    if state is not None and state.get("vip_auto_last_date") == today:
        res["reason"] = "今天已经检查过自动续费"
        return res
    failed = False
    try:
        status, html = client.get(str(vc.get("upgrades_path") or "/account/upgrades"))
        if is_waf(status, html):
            raise WafBlocked()
        if status >= 400:
            raise RuntimeError("兑换 VIP 页面返回 HTTP %s" % status)
        vip = parse_vip(html)
        days_before = float(vc.get("renew_days_before", 2) or 0)
        if vip.get("active") and vip.get("days_left") is not None \
                and vip["days_left"] > days_before:
            res["reason"] = "VIP 还有 %d 天到期，未到自动续费窗口" % vip["days_left"]
            if state is not None:
                state["vip_auto_last_date"] = today
            return res
        pref = vc.get("preferred_plan")
        chosen = pick_vip_option(vip, preferred=pref, require_purchase=True)
        if vip.get("active") and chosen is None:
            res["reason"] = "VIP 仍在有效期内，当前套餐没有续费入口（到期后再检查）"
            if state is not None:
                state["vip_auto_last_date"] = today
            return res
        if chosen is not None:
            plan_name = chosen.get("name") or vip.get("name") or "VIP"
            cost = chosen.get("cost")
        else:
            plan_name = vip.get("name") or "VIP"
            cost = vip.get("cost")
        if cost is None:
            cost = vc.get("cost_gold", 1000) or 1000
        cost = float(cost)
        res["plan"] = plan_name
        res["cost"] = cost
        if wallet is None:
            _, snap = fetch_home(client)
            wallet = snap.get("wallet")
        reserve = float(vc.get("min_gold_reserve", 100) or 0)
        if wallet is not None and float(wallet) < cost + reserve:
            res["reason"] = "钱包 %.2f 金粒，不够续费「%s」%.0f 且保留 %.0f" % (
                float(wallet), plan_name, cost, reserve)
            if state is not None:
                state["vip_auto_last_date"] = today
            if on_msg:
                on_msg("自动续费跳过：" + res["reason"])
            return res
        r = do_vip_renew(client, cfg, force=False, option=(pref or None))
        res.update(r)
        if r.get("renewed"):
            res["skipped"] = False
            if state is not None:
                state["vip_last_renew"] = int(time.time())
            if on_msg:
                on_msg("VIP 自动续费成功：" + str(r.get("reason") or ""))
        else:
            if on_msg and not r.get("skipped"):
                on_msg("VIP 自动续费没成：" + str(r.get("reason") or ""))
    except WafBlocked:
        failed = True
        raise
    except Exception as e:  # noqa
        failed = True
        res["reason"] = str(e)[:80]
        if on_msg:
            on_msg("VIP 自动续费出错：" + res["reason"])
    finally:
        # 只有真检查过（含跳过）才记“今天已检查”；WAF/网络异常留到下次还能重试
        if state is not None and not failed:
            state["vip_auto_last_date"] = today
    return res


# ---- 银行取款 / 存取历史 ----------------------------------------------------

def _pick_bank_amount_field(fields):
    """在银行表单里挑出填写金额的字段名（页面模板不同，字段名可能是 points/amount）。"""
    names = [k for k, _ in fields]
    for cand in ("points", "amount", "value", "money", "withdraw", "deposit"):
        if cand in names:
            return cand
    for k in names:
        if not k.startswith("_") and k not in ("last_date", "last_known_date", "redirect"):
            return k
    return None


def do_withdraw(client, cfg, amount, check_only=False):
    """从银行取款 amount 金粒。返回 dict（withdrawn / deposit_before/after / wallet_after）。

    表单字段名从取款页自动识别，优先 points（和存款同一套 DBShop 模板）。
    check_only=True 只读取银行页并校验金额，不提交。
    """
    bk = cfg.get("bank") or {}
    page_path = bank_page_path(cfg)
    wd_path = str(bk.get("withdraw_path") or "/tool-shop/bank/1/withdraw")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise ValueError("取款金额要是数字")
    if amount <= 0:
        raise ValueError("取款金额要大于 0")
    if abs(amount - round(amount)) > 1e-6:
        raise ValueError("取款表单只收整数，请填整数金粒")
    amount = float(int(round(amount)))
    res = {"withdrawn": 0.0, "deposit_before": None, "deposit_after": None,
           "wallet_before": None, "wallet_after": None, "amount": amount, "skipped": False}
    status, bank_html = client.get(page_path)
    if is_waf(status, bank_html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("银行页返回 HTTP %s" % status)
    bank = parse_bank(bank_html)
    res["deposit_before"] = bank.get("deposit")
    res["wallet_before"] = bank.get("wallet")
    if bank.get("deposit") is None:
        raise RuntimeError("银行页没解析到当前存款")
    if amount > float(bank["deposit"]) + 1e-6:
        res["skipped"] = True
        res["reason"] = "存款只有 %s，取不出 %s" % (fmt_money(bank["deposit"]), fmt_money(amount))
        return res
    if check_only:
        res["reason"] = "检查通过，可以取 %s 金粒" % fmt_money(amount)
        return res
    status, wd_html = client.get(wd_path)
    if is_waf(status, wd_html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("取款页返回 HTTP %s" % status)
    form = find_form(wd_html, action_keyword=wd_path) or find_form(wd_html, action_keyword="withdraw")
    if not form:
        raise RuntimeError("取款页没找到取款表单（可能需要浏览器验证或页面改版）")
    action, fields = form
    fname = _pick_bank_amount_field(fields)
    if not fname:
        raise RuntimeError("取款表单里没认出金额字段")
    data = dict(fields)
    data[fname] = "%d" % int(amount)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(action) or wd_path, data, headers={
        "Referer": BASE + page_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    if err:
        raise RuntimeError("取款失败：" + err)
    status, bank_html2 = client.get(page_path)
    if is_waf(status, bank_html2):
        raise WafBlocked()
    bank2 = parse_bank(bank_html2)
    res["deposit_after"] = bank2.get("deposit")
    res["wallet_after"] = bank2.get("wallet")
    if bank.get("deposit") is not None and bank2.get("deposit") is not None:
        moved = round(float(bank["deposit"]) - float(bank2["deposit"]), 2)
        res["withdrawn"] = moved if moved > 0 else 0.0
    if res["withdrawn"] <= 0:
        raise RuntimeError("提交后存款没有减少（可能表单字段不对或站点规则限制）")
    return res


# ---- 积分账本 / 资源销售统计 ----------------------------------------------

def fetch_transactions(client, cfg, max_pages=None, stop_after=None):
    """翻若干页金粒流水并合并返回（去重、按页面顺序从新到旧）。

    path 取 bank.tx_path；第 2 页起用 XenForo 的 /page-N/ 形式。
    某页条数不足 15 条或已经和上一页重复时认为翻到底了。
    """
    bk = cfg.get("bank") or {}
    lk = cfg.get("ledger") or {}
    base = str(bk.get("tx_path") or "/credits/transactions/")
    if not base.endswith("/"):
        base += "/"
    pages = int(max_pages if max_pages is not None else (lk.get("max_pages", 3) or 3))
    pages = max(1, min(30, pages))
    out, seen = [], set()
    for page in range(1, pages + 1):
        path = base if page == 1 else base + "page-%d/" % page
        status, html = client.get(path)
        if is_waf(status, html):
            raise WafBlocked()
        if status >= 400:
            if page == 1:
                raise RuntimeError("流水页返回 HTTP %s" % status)
            break
        rows = parse_tx(html, limit=200)
        fresh = 0
        for r in rows:
            key = (r.get("id"), r.get("time"), r.get("amount"), r.get("event"))
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
            fresh += 1
        if len(rows) < 15 or fresh == 0:
            break
        if stop_after is not None and len(out) >= int(stop_after):
            break
    return out


def summarize_ledger(rows, cfg=None, now=None):
    """把流水列表汇总成账本统计。

    返回：total_in/out/net（当前页范围内所有金粒流水）、today_in/out、
    month_in/out、by_event（按事件汇总，按金额绝对值排序）、sales（资源销售
    按资源名汇总）、recent7（最近 7 天每日净收入）。
    """
    now = time.time() if now is None else float(now)
    today_s = time.strftime("%Y-%m-%d", time.localtime(now))
    month_s = time.strftime("%Y-%m", time.localtime(now))
    rk = ((cfg or {}).get("ledger") or {}).get("resource_event") or "出售资源"
    res = {
        "count": 0, "total_in": 0.0, "total_out": 0.0, "net": 0.0,
        "today_in": 0.0, "today_out": 0.0, "month_in": 0.0, "month_out": 0.0,
        "by_event": [], "sales": [], "recent7": [],
    }
    events, sales = {}, {}
    day_net = {}
    for r in rows:
        cur = r.get("currency") or "金粒"
        if cur != "金粒":
            continue
        amt = float(r.get("amount") or 0)
        ev = str(r.get("event") or "其他")
        ts = r.get("ts")
        res["count"] += 1
        if amt >= 0:
            res["total_in"] += amt
        else:
            res["total_out"] += -amt
        e = events.setdefault(ev, {"event": ev, "count": 0, "total": 0.0, "income": 0.0, "expense": 0.0})
        e["count"] += 1
        e["total"] += amt
        if amt >= 0:
            e["income"] += amt
        else:
            e["expense"] += -amt
        if ts:
            ds = time.strftime("%Y-%m-%d", time.localtime(float(ts)))
            ms = ds[:7]
            if ds == today_s:
                if amt >= 0:
                    res["today_in"] += amt
                else:
                    res["today_out"] += -amt
            if ms == month_s:
                if amt >= 0:
                    res["month_in"] += amt
                else:
                    res["month_out"] += -amt
            day_net[ds] = day_net.get(ds, 0.0) + amt
        is_sale = (ev == rk) or str(r.get("key") or "").startswith("mjrcp-sell-resource") \
            or str(r.get("desc") or "").startswith("出售了")
        if is_sale and amt > 0:
            name = str(r.get("desc") or "").replace("出售了", "", 1).strip() or ev
            s = sales.setdefault(name, {"name": name, "count": 0, "revenue": 0.0, "last": ""})
            s["count"] += 1
            s["revenue"] += amt
            s["last"] = r.get("time") or s["last"]
    res["net"] = round(res["total_in"] - res["total_out"], 2)
    res["total_in"] = round(res["total_in"], 2)
    res["total_out"] = round(res["total_out"], 2)
    res["by_event"] = sorted(events.values(), key=lambda x: abs(x["total"]), reverse=True)
    res["sales"] = sorted(sales.values(), key=lambda x: x["revenue"], reverse=True)
    recent = []
    for i in range(6, -1, -1):
        ds = time.strftime("%Y-%m-%d", time.localtime(now - i * 86400))
        recent.append({"date": ds, "net": round(day_net.get(ds, 0.0), 2)})
    res["recent7"] = recent
    return res


def export_ledger_csv(rows, cfg, path=None):
    """把流水明细导出成 CSV（utf-8-sig，Excel 打开不乱码），返回实际写入路径。"""
    import csv
    if path is None:
        d = str(((cfg or {}).get("ledger") or {}).get("export_dir") or "exports")
        if not os.path.isabs(d):
            d = os.path.join(APP_DIR, d)
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
        path = os.path.join(d, "minebbs_ledger_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["时间", "事件", "金额", "货币", "触发用户", "描述", "链接"])
        for r in rows:
            w.writerow([
                clean_text(r.get("time") or ""), clean_text(r.get("event") or ""),
                "%.2f" % float(r.get("amount") or 0), clean_text(r.get("currency") or "金粒"),
                clean_text(r.get("trigger") or ""), clean_text(r.get("desc") or ""),
                BASE + (r.get("url") or "") if r.get("url") else "",
            ])
    os.replace(tmp, path)
    return path


# ---- 社区：提醒 / 私信 / 排行榜 / 我的资源 ---------------------------------

def parse_alerts(html, limit=5):
    """尽力解析 /account/alerts 的最近提醒。

    XenForo 的提醒页会在每个 <li class="...alert..."> / <div class="contentRow ...
    is-unread"> 里放一条提醒。不同主题模板的 class 名不完全一样，这里按
    「容器里第一条有效链接 + 时间 + 未读标记」来抽；结构不匹配时返回空列表。
    """
    out, seen = [], set()
    pat = r'<li\b[^>]*class="[^"]*(?:alert|block-row)[^"]*"[^>]*>(.*?)</li>'
    blocks = [(m.group(1), m.group(0)) for m in re.finditer(pat, html, re.S)]
    if not blocks:
        pat = r'<div\b[^>]*class="[^"]*contentRow[^"]*"[^>]*>(.*?)</div>\s*</div>'
        blocks = [(m.group(1), m.group(0)) for m in re.finditer(pat, html, re.S)]
    for b, full in blocks:
        am = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not am:
            continue
        href = resolve_site_url(am.group(1))
        text = _unescape_text(am.group(2))
        if not href or len(text) < 2 or href in ("/account/alerts", "/account/alerts/"):
            continue
        if href in seen:
            continue
        seen.add(href)
        tm = re.search(r'<time\b[^>]*title="([^"]+)"[^>]*>(.*?)</time>', b, re.S)
        when = ""
        if tm:
            when = _unescape_text(tm.group(1)) or _unescape_text(tm.group(2))
        else:
            tm = re.search(r'<span class="dataList-secondRow">\s*([^<]+?)\s*</span>', b)
            if tm:
                when = _unescape_text(tm.group(1))
        out.append({"title": text, "href": href, "time": when,
                    "unread": ("is-unread" in full) or ("alert--unread" in full)})
        if len(out) >= limit:
            break
    return out


def parse_dms(html, limit=5):
    """尽力解析 /direct-messages/ 的最近私信会话。

    会话链接形如 /direct-messages/xxx.123/；只取带数字 ID 的链接，跳过导航
    里的 /direct-messages/ 本身。结构读不到返回空列表。
    """
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="(/direct-messages/[^"#]+)"[^>]*>(.*?)</a>', html, re.S):
        href = resolve_site_url(m.group(1))
        if not href or not re.search(r"\.\d+/?$", href):
            continue
        title = _unescape_text(m.group(2))
        if len(title) < 1 or href in seen:
            continue
        seen.add(href)
        start = max(0, m.start() - 500)
        ctx = html[start:m.start()]
        tm = re.search(r'<time\b[^>]*title="([^"]+)"[^>]*>', ctx)
        when = _clean_attr(tm.group(1)) if tm else ""
        unread = ("is-unread" in ctx[-180:]) or ("unread" in ctx[-180:].lower())
        out.append({"title": title, "href": href, "time": when, "unread": unread})
        if len(out) >= limit:
            break
    return out


def _clean_attr(s):
    """把 HTML 属性片段反转义并合并连续空白，返回可用于比较或展示的纯文本。"""
    import html as _h
    return _unescape_text(_h.unescape(str(s or "")))


def parse_leaderboard(html, limit=5):
    """解析 /members/ 首页的各个排行榜前 limit 名。

    返回 {key: {"key","title","href","top":[{"rank","uid","name","value"}]}}；
    key 是榜单链接里的 ?key= 参数（如 brcb = 金粒榜）。
    """
    out = {}
    starts = [m.start() for m in re.finditer(r'<li\b[^>]*class="memberOverviewBlock"', html)]
    for i, st in enumerate(starts):
        block = html[st:starts[i + 1] if i + 1 < len(starts) else len(html)]
        hm = re.search(r'<a\b[^>]*href="/members/\?key=([^"&]+)"[^>]*>(.*?)</a>', block, re.S)
        if not hm:
            continue
        key = hm.group(1)
        title = _unescape_text(hm.group(2))
        href = "/members/?key=" + key
        ol = re.search(r'<ol[^>]*class="[^"]*memberOverviewBlock-list[^"]*"[^>]*>(.*?)</ol>', block, re.S)
        if not ol:
            continue
        items = []
        for li in re.findall(r"<li\b[^>]*>(.*?)</li>", ol.group(1), re.S):
            um = re.search(r'href="/members/(?:[^"/]+\.)?(\d+)/"', li)
            nm = re.search(r'<a\b[^>]*class="username[^"]*"[^>]*>(.*?)</a>', li, re.S)
            vm = re.search(r'contentRow-extra[^>]*>(.*?)</div>', li, re.S)
            if not um or not nm:
                continue
            items.append({
                "rank": len(items) + 1,
                "uid": int(um.group(1)),
                "name": _unescape_text(nm.group(1)),
                "value": _unescape_text(vm.group(1)) if vm else "",
            })
            if len(items) >= limit:
                break
        out[key] = {"key": key, "title": title, "href": href, "top": items}
    return out


def parse_member_list(html, limit=50):
    """解析榜单成员列表页的成员行，返回 (rows, has_next)。

    兼容两种结构：
    - 首页榜单块 / 旧夹具：`<ol class="memberOverviewBlock-list"><li>...`；
    - `/members/?key=xxx` 的真实榜单页：`<ol class="block-body">` 下的
      `<li class="block-row block-row--separated">`，用户名链接带 slug
      （如 `/members/yyt.1/`），值在 `contentRow-extra` 中。
    每行返回 {"uid","name","value"}，不猜测名次；名次由调用方按顺序补。
    """
    ol = re.search(r'<ol[^>]*class="[^"]*memberOverviewBlock-list[^"]*"[^>]*>(.*?)</ol>', html, re.S)
    if not ol:
        ol = re.search(r'<ol[^>]*class="[^"]*block-body[^"]*"[^>]*>(.*?)</ol>', html, re.S)
    area = ol.group(1) if ol else ""
    rows = []
    # 真实列表的每个 <li class="block-row"> 内还有嵌套 <li>（用户资料项），
    # 不能直接用非贪婪 <li>...</li> 切分，按 block-row 起点切片。
    starts = [m.start() for m in re.finditer(r'<li\b[^>]*class="[^"]*block-row[^"]*"', area)]
    if starts:
        items = [area[starts[i]:starts[i + 1] if i + 1 < len(starts) else len(area)]
                 for i in range(len(starts))]
    else:
        items = re.findall(r"<li\b[^>]*>(.*?)</li>", area, re.S)
    for li in items:
        um = re.search(r'href="/members/(?:[^"/]+\.)?(\d+)/"', li)
        nm = re.search(r'<a\b[^>]*class="username[^"]*"[^>]*>(.*?)</a>', li, re.S)
        vm = re.search(r'contentRow-extra[^>]*>(.*?)</div>', li, re.S)
        if not um or not nm:
            continue
        rows.append({"uid": int(um.group(1)), "name": _unescape_text(nm.group(1)),
                     "value": _unescape_text(vm.group(1)) if vm else ""})
        if len(rows) >= limit:
            break
    has_next = bool(re.search(r'class="[^"]*pageNav-jump--next[^"]*"', html)) or ("page-" in html and "pageNav" in html)
    return rows, has_next


def format_rank_value(value):
    """格式化排行榜数值文本。

    纯数字（含很长的浮点数，如 1186826.64439290）按千位分隔并最多保留两位
    小数；时间（2379:48）与带单位文本（12,000 金粒）原样返回。这样列表里
    不会因为 8 位小数被宽度截成「…」。
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    if ":" in raw or any(ch in raw for ch in ("万", "亿", "千", "金粒", "钻石", "紫水晶")):
        return raw
    try:
        num = float(raw.replace(",", ""))
    except (TypeError, ValueError):
        return raw
    if abs(num) >= 1e15:
        return raw
    txt = "{:,.2f}".format(num).rstrip("0").rstrip(".")
    return txt or "0"


def fetch_rank_rows(client, cfg, rank_key):
    """拉取指定榜单的完整成员列表（首屏），返回带名次的 rows。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 community.members_path。
        rank_key: 榜单键（如 brcb）。
    返回：
        dict：rows=[{"rank","uid","name","value"}]、pages_checked、has_next。
    异常：
        WAF 拦截抛 WafBlocked；HTTP >= 400 抛 RuntimeError。
    """
    cm = cfg.get("community") or {}
    path = str(cm.get("members_path") or "/members/")
    lp = path + "?key=%s" % urllib.parse.quote(str(rank_key))
    st, html = client.get(lp)
    if is_waf(st, html):
        raise WafBlocked()
    if st >= 400:
        raise RuntimeError("榜单成员页返回 HTTP %s" % st)
    rows, has_next = parse_member_list(html)
    out = []
    for i, row in enumerate(rows):
        item = dict(row)
        item["rank"] = i + 1
        out.append(item)
    return {"rows": out, "pages_checked": 1, "has_next": has_next}


def fetch_leaderboard(client, cfg, rank_key=None, uid=None, boards=None, search_rank=True):
    """拉取排行榜，按需查询当前账号在指定榜单里的排名。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 community.members_path / rank_max_pages。
        rank_key: 要查询的榜单键（如 brcb、brcd、most_messages）；为空时只
            拉首页榜单数据，不查排名。
        uid: 当前账号 UID；为空时不查排名。
        boards: 已解析的榜单字典。传入时跳过首页请求，只用缓存榜单判断
            前 5 名；UI 加载排行（首次、换榜、刷新后）都传入它跳过首页请求。
        search_rank: 为 True 且前 5 名没找到当前 UID 时，顺序翻成员列表页
            继续找；为 False 时只检查前 5 名，找不到直接返回原因，供 UI
            在用户按 m 时再触发完整查询。

    返回：
        dict：boards（榜单字典）、rank_key、my_rank（找到时为
        {"rank","name","value","key","title"}，否则 None）、pages_checked
        （翻过的成员列表页数）、reason（未找到时的说明）。
    异常：
        首页或成员列表遇到 WAF 抛 WafBlocked；首页 HTTP >= 400 抛
        RuntimeError；成员列表页 HTTP >= 400 时停止翻页并返回已有结果。
    """
    cm = cfg.get("community") or {}
    path = str(cm.get("members_path") or "/members/")
    if boards is None:
        status, html = client.get(path)
        if is_waf(status, html):
            raise WafBlocked()
        if status >= 400:
            raise RuntimeError("排行榜页返回 HTTP %s" % status)
        boards = parse_leaderboard(html)
    else:
        boards = boards or {}
    res = {"boards": boards, "rank_key": rank_key, "my_rank": None, "pages_checked": 0, "reason": ""}
    if not rank_key or not uid:
        return res
    key = str(rank_key)
    for b in boards.values():
        for it in b.get("top", []):
            if int(it.get("uid") or 0) == int(uid):
                res["my_rank"] = {"rank": it["rank"], "name": it["name"], "value": it.get("value", ""),
                                  "key": key, "title": b.get("title", key)}
                return res
    if not search_rank:
        res["reason"] = "未进前 5（按 m 查我的排名）"
        return res
    max_pages = max(1, int(cm.get("rank_max_pages", 6) or 6))
    offset = 0
    for page in range(1, max_pages + 1):
        lp = path + "?key=%s" % urllib.parse.quote(key)
        if page > 1:
            lp += "&page=%d" % page
        status, lhtml = client.get(lp)
        if is_waf(status, lhtml):
            raise WafBlocked()
        if status >= 400:
            break
        rows, has_next = parse_member_list(lhtml)
        res["pages_checked"] = page
        if not rows:
            break
        for i, row in enumerate(rows):
            if int(row.get("uid") or 0) == int(uid):
                res["my_rank"] = {"rank": offset + i + 1, "name": row["name"],
                                  "value": row.get("value", ""), "key": key,
                                  "title": (boards.get(key) or {}).get("title", key)}
                return res
        offset += len(rows)
        if not has_next:
            break
    res["reason"] = "翻了 %d 页没找到，可能未进前 %d 名" % (res["pages_checked"], offset)
    return res


def parse_my_resources(html, limit=20):
    """尽力解析「我的资源」页面：返回 [{title, href}]（去重）。

    没有存到真实页面样本，所以这里只抽稳定的资源链接（/resources/<slug>.<id>/）
    和链接文字；下载/购买等统计字段等拿到真实页面后再补。
    """
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="(/resources/[^"/]+\.\d+/?)"[^>]*>(.*?)</a>', html, re.S):
        href = resolve_site_url(m.group(1))
        title = _unescape_text(m.group(2))
        if not href or len(title) < 2 or href in seen:
            continue
        seen.add(href)
        out.append({"title": title, "href": href})
        if len(out) >= limit:
            break
    return out


def fetch_community(client, cfg):
    """拉取社区动态：未读提醒、最近私信与我的资源。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 community.alerts_path / dm_path /
            resources_path / alerts_limit / dm_limit，以及 Cookie 中的 UID。
    返回：
        dict：alerts（parse_alerts 结果）、dms（parse_dms 结果）、
        resources（parse_my_resources 结果）、errors（分区名 → 错误摘要）。
    异常：
        任一请求遇到 WAF 抛 WafBlocked；其他分区级异常只记入 errors，
        不影响其余分区返回。
    """
    cm = cfg.get("community") or {}
    res = {"alerts": [], "dms": [], "resources": [], "errors": {}}
    try:
        st, html = client.get(str(cm.get("alerts_path") or "/account/alerts"))
        if is_waf(st, html):
            raise WafBlocked()
        if st == 200:
            res["alerts"] = parse_alerts(html, int(cm.get("alerts_limit", 5) or 5))
        else:
            res["errors"]["alerts"] = "HTTP %s" % st
    except WafBlocked:
        raise
    except Exception as e:  # noqa
        res["errors"]["alerts"] = str(e)[:40]
    try:
        st, html = client.get(str(cm.get("dm_path") or "/direct-messages/"))
        if is_waf(st, html):
            raise WafBlocked()
        if st == 200:
            res["dms"] = parse_dms(html, int(cm.get("dm_limit", 5) or 5))
        else:
            res["errors"]["dms"] = "HTTP %s" % st
    except WafBlocked:
        raise
    except Exception as e:  # noqa
        res["errors"]["dms"] = str(e)[:40]
    uid = cookie_uid(cfg)
    if uid:
        try:
            rpath = str(cm.get("resources_path") or "/resources/authors/{uid}/").replace("{uid}", str(uid))
            st, html = client.get(rpath)
            if is_waf(st, html):
                raise WafBlocked()
            if st == 200:
                res["resources"] = parse_my_resources(html)
            else:
                res["errors"]["resources"] = "HTTP %s" % st
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            res["errors"]["resources"] = str(e)[:40]
    return res


# ---- 工具商店 / 背包 -------------------------------------------------------

def parse_shop_items(html):
    """解析 /tool-shop/ 商品列表。

    返回 [{id, title, price, currency, purchase_url, stock, sold,
           available, status}]。
    页面每个商品是 <div class="itemList-item structItem ...">。标题要跳过
    前面的头像链接（<a><img></a>），优先取 structItem-title 里带
    data-tp-primary 的标题链接；售罄/下架商品没有购买价链接，用 label 里的
    「已售罄」作为状态，available=False。
    """
    out = []
    starts = [m.start() for m in re.finditer(r'<div\b[^>]*class="itemList-item\b', html)]
    for i, st in enumerate(starts):
        block = html[st:starts[i + 1] if i + 1 < len(starts) else len(html)]
        idm = re.search(r'href="/tool-shop/(\d+)/"', block)
        if not idm:
            continue
        sid = idm.group(1)
        # 标题区域优先；有些旧模板没有 structItem-title，就回退到整个商品块
        tr = re.search(r'<div\b[^>]*class="[^"]*structItem-title[^"]*"[^>]*>(.*?)</div>', block, re.S)
        title_region = tr.group(1) if tr else block
        title = ""
        # 第一优先：data-tp-primary="on" 的标题链接（属性顺序不确定，整段匹配）
        for am in re.finditer(r'<a\b[^>]*href="/tool-shop/%s/"[^>]*>(.*?)</a>' % sid, title_region, re.S):
            full = am.group(0)
            tag = full[:full.find(">") + 1] if ">" in full else full
            inner = am.group(1)
            if "<img" in inner.lower():
                continue
            txt = _unescape_text(inner)
            if not txt:
                continue
            if "data-tp-primary" in tag:
                title = txt
                break
            if not title:
                title = txt
        # 再兜底：整个块里找任意标题链接（非图片）或 img alt
        if not title:
            for am in re.finditer(r'<a\b[^>]*href="/tool-shop/%s/"[^>]*>(.*?)</a>' % sid, block, re.S):
                if "<img" in am.group(1).lower():
                    continue
                txt = _unescape_text(am.group(1))
                if txt:
                    title = txt
                    break
        if not title:
            alt = re.search(r'<img\b[^>]*alt="([^"]+)"', title_region)
            if alt:
                title = _clean_attr(alt.group(1))
        price_m = re.search(r'href="/tool-shop/%s/purchase"[^>]*>(.*?)</a>' % sid, block, re.S)
        price_txt = _unescape_text(price_m.group(1)) if price_m else ""
        pm = re.search(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', price_txt)
        status = ""
        # 标题区的 label 也可能是价格（如「1 紫水晶」），只认售罄/下架类状态词
        for sm in re.finditer(r'<span\b[^>]*class="[^"]*label[^"]*"[^>]*>(.*?)</span>',
                              title_region or block, re.S):
            st_txt = _unescape_text(sm.group(1)).strip()
            if any(k in st_txt for k in ("售罄", "下架", "停售", "暂停", "不可")):
                status = st_txt
                break
        available = bool(pm)
        if not available and not status:
            status = "暂不可购买"
        stock = sold = ""
        sm = re.search(r"<dt>\s*库存\s*</dt>\s*<dd>\s*(.*?)\s*</dd>", block, re.S)
        if sm:
            stock = _unescape_text(sm.group(1))
        dm = re.search(r"<dt>\s*销量\s*</dt>\s*<dd>\s*(.*?)\s*</dd>", block, re.S)
        if dm:
            sold = _unescape_text(dm.group(1))
        out.append({
            "id": int(sid),
            "title": title or ("商品 %s" % sid),
            "price": _num(pm.group(1)) if pm else None,
            "currency": pm.group(2) if pm else "",
            "purchase_url": "/tool-shop/%s/purchase" % sid,
            "stock": stock, "sold": sold,
            "available": available, "status": status,
        })
    return out

def parse_inventory(html):
    """解析 /tool-shop/inventory/ 背包页：返回 [{id, title, count, expiry}]。

    返回值每一项对应背包里的一行道具：
      - id：整数商品 ID，来自 `/tool-shop/<id>/` 标题链接；
      - title：标题文字（跳过头像 `<img>` 链接，避免把图标当成标题）；
      - count：字符串形式的数量，读不到时为空串 `""`（不是 0，调用方用
        `_inv_count()` / `_inventory_quantity()` 判断是否已知）；
      - expiry：到期时间文字，读不到为空串。

    解析顺序：
      1. 只截取 `p-body-pageContent` 到 `<footer>` 之间的正文，减少导航栏噪声；
      2. 优先按 `<tr>`、`dataList-row`、`<li>` 行逐个解析，把「数量 / 剩余 /
         次数」「xN」「过期 / 到期 / 有效期」的匹配限制在当前行内；
      3. 有行结构但它没解析出道具时，若页面含「没有要显示的项目」就返回 []；
      4. 页面没有行结构时，退回全页链接扫描，用链接前后 200 / 600 字符作为
         上下文，兼容旧版页面结构。
    """
    html = html or ""
    main = html
    pm = re.search(r'<div\b[^>]*class="[^"]*p-body-pageContent[^"]*"[^>]*>', html, re.I)
    if pm:
        start = pm.end()
        end = html.find("<footer", start)
        main = html[start:end if end > 0 else len(html)]
    link_re = re.compile(r'<a\b[^>]*href="/tool-shop/(?:inventory/)?(\d+)/?"[^>]*>(.*?)</a>', re.S | re.I)

    def _row_item(am, context):
        """把一条商品链接和所在行上下文解析成背包条目。

        跳过含 <img> 的头像链接与过短标题；数量依次匹配「数量/剩余/次数」
        与「xN / ×N」，到期时间匹配「过期/到期/有效期」后的日期片段。
        返回 {id, title, count, expiry}，不是有效商品返回 None。
        """
        inner = am.group(2)
        if "<img" in inner.lower():
            return None
        title = _unescape_text(inner)
        if len(title) < 2:
            return None
        ctx_txt = _unescape_text(context)
        count = ""
        cm = re.search(r'(?:数量|剩余|次数)\s*[:：]?\s*(\d+)', ctx_txt)
        if not cm:
            cm = re.search(r'[x×]\s*(\d+)', ctx_txt, re.I)
        if cm:
            count = cm.group(1)
        expiry = ""
        em = re.search(r'(?:过期|到期|有效期)\s*[:：]?\s*([0-9][0-9/:\-. ]{3,24})', ctx_txt)
        if em:
            expiry = em.group(1).strip()
        return {"id": int(am.group(1)), "title": title, "count": count, "expiry": expiry}

    out = []
    # 优先按表格行 / 列表项 / dataList 行解析，把字段匹配限制在当前行内。
    containers = re.findall(r'<tr\b[^>]*>.*?</tr>', main, re.S | re.I)
    if not containers:
        containers = re.findall(r'<div\b[^>]*class="[^"]*dataList-row[^"]*"[^>]*>.*?(?=<div\b[^>]*class="[^"]*dataList-row|$)', main, re.S | re.I)
    if not containers:
        containers = re.findall(r'<li\b[^>]*>.*?</li>', main, re.S | re.I)
    for row in containers:
        if "/tool-shop/" not in row:
            continue
        for am in link_re.finditer(row):
            item = _row_item(am, row)
            if item:
                out.append(item)
    if out:
        return out
    # 只有空提示、没有任何道具链接：就是空背包。
    if "没有要显示的项目" in main:
        return []
    # 没有行结构的旧页面 / 测试样本：全页扫描，上下文取链接附近一段。
    for am in link_re.finditer(main):
        ctx = main[max(0, am.start() - 200):am.end() + 600]
        item = _row_item(am, ctx)
        if item:
            out.append(item)
    return out


def parse_shop_item_detail(html):
    """解析道具详情页的购买条件与钱包余额。

    返回 {group, limit, stock, wallet: {金粒/钻石/紫水晶: float}, notice}。
    详情页把可购买用户组、限购、库存放在 pairs 行里；钱包在 block wallet 的
    dt/dd 中。买之前先读这些，能在提交表单前拦住余额不足，并把权限限制说清楚。
    """
    def _pair(label):
        """从详情页的 dt/dd 行读取 label 对应的文本；找不到返回空串。"""
        m = re.search(r'<dt>\s*' + re.escape(label) + r'\s*</dt>\s*<dd[^>]*>(.*?)</dd>',
                      html, re.S)
        return _unescape_text(m.group(1)) if m else ""

    wallet = {}
    for cur in ("金粒", "钻石", "紫水晶"):
        m = re.search(r'<dt>\s*' + cur + r'\s*</dt>\s*<dd[^>]*>\s*([\d,.]+)\s*</dd>',
                      html, re.S)
        if m:
            wallet[cur] = _num(m.group(1))
    notice = ""
    nm = re.search(r'<div[^>]*class="[^"]*\bbbWrapper\b[^"]*"[^>]*>(.*?)</div>', html, re.S)
    if nm:
        notice = _unescape_text(nm.group(1))
    return {
        "group": _pair("可购买用户组"),
        "limit": _pair("限购"),
        "stock": _pair("库存"),
        "wallet": wallet,
        "notice": notice,
    }


def _form_block_html(html, action_keyword=None, class_keyword=None):
    """找到第一个匹配的 `<form>` 并返回 `(action, 表单内部 HTML, form 开标签)`。

    参数：
      - html：整页 HTML；
      - action_keyword：可选过滤词。同时检查 `action` 属性和表单内部前 400
        个字符（有些 XenForo 表单把提交地址放在隐藏字段或按钮上，action 本身
        可能为空），任一命中就接受；
      - class_keyword：可选过滤词，要求出现在 `<form ...>` 开标签里。

    用途：付款台 / 购买页可能还有搜索框、删除按钮等其它表单，`find_form()`
    只负责抽字段，这里额外拿到表单内部 HTML，供按钮文字识别和分行解析使用。
    找不到返回 None；未闭合的 `<form>` 会跳过，防止把后续整页内容算进表单。
    """
    low = html.lower()
    for fm in re.finditer(r"<form\b[^>]*>", html, re.I):
        tag = fm.group(0)
        if class_keyword and class_keyword not in tag:
            continue
        end = low.find("</form>", fm.end())
        if end < 0:
            continue
        inner = html[fm.end():end]
        attrs = _tag_attrs(tag)
        action = attrs.get("action", "")
        if action_keyword and action_keyword not in (action + " " + inner[:400]):
            continue
        return action, inner, tag
    return None


def _shop_parse_amount(text):
    """从「500 金粒」这种文字里取 `(金额, 币种)`，读不到返回 `(None, "")`。

    支持带千分位逗号的数字（`1,000 金粒`），金额统一转 float；只认商店的三种
    货币（金粒 / 钻石 / 紫水晶），避免把库存、次数等普通数字误当成价格。
    """
    m = re.search(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', str(text or ""))
    if not m:
        return None, ""
    try:
        return _num(m.group(1)), m.group(2)
    except Exception:
        return None, ""


def _shop_wallet(html):
    """从详情页 / 付款台的「钱包」块读余额，返回 `{币种: 数值}`（float）。

    站点有两种钱包块标记：`data-widget-definition="dbtech_shop_wallet"` 或
    `class="block wallet..."`。找到后截取后续 5000 个字符匹配
    `<dt>币种</dt><dd>数字</dd>`，限定在钱包块范围内，避免误读页面其它金额；
    找不到标记时扫描整页，兼容旧页面结构。只写入页面实际出现的币种，
    未出现的币种由调用方按“未知”处理。
    """
    html = html or ""
    pos = -1
    for kw in ('data-widget-definition="dbtech_shop_wallet"',
               'class="block wallet', "class='block wallet"):
        pos = html.find(kw)
        if pos >= 0:
            break
    seg = html[pos:pos + 5000] if pos >= 0 else html
    wallet = {}
    for cur in ("金粒", "钻石", "紫水晶"):
        m = re.search(r'<dt>\s*' + cur + r'\s*</dt>\s*<dd[^>]*>\s*([\d,.]+)\s*</dd>', seg, re.S)
        if m:
            wallet[cur] = _num(m.group(1))
    return wallet


def parse_shop_checkout(html):
    """解析 `/tool-shop/checkout` 付款台页面。

    返回字典：
      - items：购物车条目列表，每项 `{key, id, title, variant, quantity,
        amount, currency}`；
      - count：条目数；
      - total：`{币种: 总金额}`，只统计「总金额」后面的 `<ul><li>`；
      - wallet：钱包余额 `{币种: 数值}`；
      - token：结算表单的 `_xfToken`；
      - action：结算表单 action，默认 `/tool-shop/checkout/update`；
      - empty：购物车是否为空；
      - has_form：页面是否找到结算表单。

    关键字段 `key` 是结算表单里 `cart_keys[]` 的值（真实站点形如
    `136214-9-0`，依次为用户 ID、商品 ID、规格序号），提交购买或删除时
    必须原样带回。每条商品的解析方式：
      1. 以表单内的 `input[name="cart_keys[]"]` 为定位点，向上找最近的 `<tr>`；
         表格结构不存在时用输入框前后 600 / 1200 字符作为行范围；
      2. 标题取行内 `/tool-shop/<id>/` 链接文字，跳过图片链接；链接缺失时
         从 key 的第二段取商品 ID；
      3. 规格取 `dataList-hint` 的文字；
      4. 数量取行内 `input[name="quantity[<key>]"]` 的 value，缺失或非法按 1；
      5. 金额先倒序找行内最后一个带货币的 `<td>`，找不到再扫描整行最后一个
         「数字 + 币种」组合。
    """
    html = html or ""
    form = find_form(html, action_keyword="/tool-shop/checkout/update")
    block = _form_block_html(html, action_keyword="/tool-shop/checkout/update")
    # 只在结算表单内部找商品行，避免页面其它表单里的同名输入框干扰。
    scope = block[1] if block else html
    token = ""
    action = "/tool-shop/checkout/update"
    if form:
        action = form[0] or action
        for k, v in form[1]:
            if k == "_xfToken":
                token = v
                break
    items = []
    for cm in re.finditer(r'<input\b[^>]*>', scope, re.I):
        attrs = _tag_attrs(cm.group(0))
        if attrs.get("name") != "cart_keys[]":
            continue
        key = str(attrs.get("value") or "").strip()
        if not key:
            continue
        # 定位当前输入框所在的商品行；优先使用表格行，非表格页面按字符窗口兜底。
        row_start = scope.rfind("<tr", 0, cm.start())
        row_end = scope.find("</tr>", cm.end())
        if row_start < 0 or row_end < 0:
            row_start = max(0, cm.start() - 600)
            row_end = min(len(scope), cm.end() + 1200)
        row = scope[row_start:row_end]
        sid = 0
        title = ""
        for am in re.finditer(r'<a\b[^>]*href="/tool-shop/(\d+)/"[^>]*>(.*?)</a>', row, re.S | re.I):
            inner = am.group(2)
            if "<img" in inner.lower():
                continue
            txt = _unescape_text(inner)
            if txt:
                sid = int(am.group(1))
                title = txt
                break
        if not sid:
            parts = key.split("-")
            if len(parts) >= 2 and parts[1].isdigit():
                sid = int(parts[1])
        variant = ""
        vm = re.search(r'<span\b[^>]*class="[^"]*dataList-hint[^"]*"[^>]*>(.*?)</span>', row, re.S)
        if vm:
            variant = _unescape_text(vm.group(1))
        qty = 1
        for im in re.finditer(r'<input\b[^>]*>', row, re.I):
            ia = _tag_attrs(im.group(0))
            if ia.get("name") == "quantity[%s]" % key:
                try:
                    qty = max(1, int(float(ia.get("value") or 1)))
                except Exception:
                    qty = 1
                break
        amount = None
        currency = ""
        tds = re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S | re.I)
        for td in reversed(tds):
            amount, currency = _shop_parse_amount(_unescape_text(td))
            if amount is not None:
                break
        if amount is None:
            found = re.findall(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', _unescape_text(row))
            if found:
                amount = _num(found[-1][0])
                currency = found[-1][1]
        items.append({
            "key": key,
            "id": sid,
            "title": title or (("商品 %d" % sid) if sid else "道具"),
            "variant": variant,
            "quantity": qty,
            "amount": amount,
            "currency": currency,
        })
    total = {}
    idx = html.find("总金额")
    if idx >= 0:
        seg = html[idx:idx + 1200]
        # 总金额在 `</b><ul><li>金额</li></ul>` 中；限定在 <ul> 内，防止把
        # 后面的钱包余额行计入总金额。
        um = re.search(r'</b>\s*<ul[^>]*>(.*?)</ul>', seg, re.S)
        if um:
            for li in re.findall(r'<li\b[^>]*>(.*?)</li>', um.group(1), re.S | re.I):
                amount, cur = _shop_parse_amount(_unescape_text(li))
                if amount is not None and cur:
                    total[cur] = total.get(cur, 0.0) + amount
    return {
        "items": items,
        "count": len(items),
        "total": total,
        "wallet": _shop_wallet(html),
        "token": token,
        "action": action,
        "empty": not items,
        "has_form": bool(form),
    }


def _purchase_form_info(html, purchase_path=None):
    """解析 `/tool-shop/<id>/purchase` 页面：表单、按钮文字与拦截原因。

    DBTech Shop 2.x 的按钮是「加入购物车」，POST 只把道具放进购物车，实际
    扣款和发货在 `/tool-shop/checkout/update`（按钮 `name="purchase"`）；
    旧模板或直接购买页的按钮是「购买 / 确认」，POST 即完成购买。`uses_cart`
    用来区分两种流程。

    返回字典：
      - form_found：是否找到购买 / 加购表单；
      - uses_cart：按钮文字里是否含「购物车」，True 走购物车结算；
      - action：表单 action；
      - fields：表单字段 `[(name, value), ...]`；
      - buttons：表单内按钮文字列表；
      - blocked_reason：页面上的限额 / 售罄 / 下架 / 库存不足提示或错误块，
        没有则为空串。
    """
    form = find_form(html, action_keyword=purchase_path or "/purchase")
    block = _form_block_html(html, action_keyword=purchase_path or "/purchase")
    buttons = []
    if block:
        for bm in re.finditer(r'<button\b[^>]*>(.*?)</button>', block[1], re.S | re.I):
            txt = _unescape_text(bm.group(1))
            if txt:
                buttons.append(txt)
    scope = html or ""
    # 拦截提示通常在正文靠前位置；限制扫描范围，避免把页脚等处的同名文字算进来。
    pm = re.search(r'<div\b[^>]*class="[^"]*p-body-pageContent[^"]*"[^>]*>', scope, re.I)
    if pm:
        scope = scope[pm.start():pm.start() + 15000]
    blocked = ""
    for pat in (r'已达限额[^<\n]{0,80}', r'已售罄', r'已下架', r'暂停购买', r'库存不足'):
        mm = re.search(pat, scope)
        if mm:
            blocked = _unescape_text(mm.group(0)).strip()
            break
    if not blocked:
        err = _page_error(scope) or _page_error(html)
        if err:
            blocked = err
    return {
        "form_found": bool(form),
        "uses_cart": any("购物车" in b for b in buttons),
        "action": form[0] if form else "",
        "fields": list(form[1]) if form else [],
        "buttons": buttons,
        "blocked_reason": blocked,
    }


def _xf_response_success(text):
    """判断 XenForo 响应是否带成功信号（JSON `status=ok`、成功提示块或文案）。

    这是结算后的辅助信号之一，不能单独证明到货：真正是否到背包还要看
    背包数量变化和钱包扣款。识别三种形式：
      - JSON 对象且 `status` 为 `ok`；
      - HTML 里出现 `blockMessage--success`；
      - 页面文字含「购买成功 / 兑换成功 / 成功购买」。
    """
    s = str(text or "")
    t = s.strip()
    if not t:
        return False
    if t.startswith("{"):
        try:
            d = json.loads(t)
            if isinstance(d, dict) and str(d.get("status") or "").lower() == "ok":
                return True
        except Exception:
            pass
    if "blockMessage--success" in s:
        return True
    return any(k in s for k in ("购买成功", "兑换成功", "成功购买"))


def remove_cart_items(client, keys=None):
    """从付款台删除指定 `cart_keys`；`keys=None` 删除购物车全部商品。

    流程：GET `/tool-shop/checkout` 读取当前购物车和 `_xfToken` → 只挑命中
    `keys` 的条目 → POST `/tool-shop/checkout/update`，字段
    `_xfToken`、`cart_keys[]`、`delete=1`（不带 `purchase`）→ 再读付款台确认
    这些 key 已不存在。

    返回 `{ok, removed, message}`：`ok=True` 表示请求的全部 key 都已删除；
    `removed` 是确认删掉的条数。WAF 拦截继续抛 `WafBlocked`。
    """
    st, ch = client.get("/tool-shop/checkout")
    if is_waf(st, ch):
        raise WafBlocked()
    if st >= 400:
        return {"ok": False, "removed": 0, "message": "付款台返回 HTTP %s" % st}
    cart = parse_shop_checkout(ch)
    want = None if keys is None else set(str(k) for k in keys)
    targets = [it["key"] for it in cart["items"] if want is None or it["key"] in want]
    if not targets:
        return {"ok": True, "removed": 0, "message": "购物车是空的"}
    form = find_form(ch, action_keyword="/tool-shop/checkout/update")
    token = ""
    if form:
        for k, v in form[1]:
            if k == "_xfToken":
                token = v
                break
    if not token:
        return {"ok": False, "removed": 0, "message": "付款台没找到结算表单或校验 token"}
    body = [("_xfToken", token)]
    body.extend(("cart_keys[]", k) for k in targets)
    body.append(("delete", "1"))
    human_pause(0.5, 1.2)
    st2, rh = client.post("/tool-shop/checkout/update", body, headers={
        "Referer": BASE + "/tool-shop/checkout",
    })
    if is_waf(st2, rh):
        raise WafBlocked()
    err = _xf_response_error(rh)
    if err:
        return {"ok": False, "removed": 0, "message": "删除购物车商品失败：" + err}
    # 删除接口的响应格式不稳定，以重新读取的付款台状态为准。
    st3, ch3 = client.get("/tool-shop/checkout")
    if is_waf(st3, ch3):
        raise WafBlocked()
    if st3 >= 400:
        return {"ok": False, "removed": 0, "message": "删除后付款台返回 HTTP %s" % st3}
    left = set(it["key"] for it in parse_shop_checkout(ch3)["items"])
    removed = sum(1 for k in targets if k not in left)
    ok = removed == len(targets)
    return {
        "ok": ok,
        "removed": removed,
        "message": ("已移出购物车 %d 件" % removed) if ok
                   else "购物车里有 %d 件没删掉" % (len(targets) - removed),
    }


def _cleanup_cart_items(client, keys):
    """失败后把本次新加进购物车的道具移出；清理失败不抛异常，返回是否成功。

    只传本次 `added_keys`，只清理本次新加入的条目。清理过程中的异常单独捕获，
    调用方继续返回原购买操作的结果。
    """
    try:
        r = remove_cart_items(client, keys)
        return bool(r.get("ok"))
    except Exception:
        return False


def _fetch_inventory(client):
    """拉取背包并解析；返回条目列表，无法读取时返回 None。

    None 表示“状态未知”（网络错误或非 200），与空背包 `[]` 区分开：
    到货核验时两者都不能当作“数量增加”的依据。WAF 拦截继续抛 `WafBlocked`。
    """
    try:
        st, ih = client.get("/tool-shop/inventory/")
        if is_waf(st, ih):
            raise WafBlocked()
        if st != 200:
            return None
        return parse_inventory(ih)
    except WafBlocked:
        raise
    except Exception:
        return None


def _inv_count(item):
    """取背包条目里的数量数字；字段为空或没有数字时返回 None。"""
    if not item:
        return None
    m = re.search(r'\d+', str(item.get("count") or ""))
    return float(m.group(0)) if m else None


def _norm_title(text):
    """去掉标题里的全部空白字符，用于背包道具的宽松标题比对。"""
    return re.sub(r'\s+', '', str(text or ""))


def _inventory_quantity(items, sid, title):
    """在背包条目里找指定道具，返回 `(是否存在, 数量合计)`。

    优先按商品 ID 精确匹配；只有 ID 完全匹配不到且提供了 title 时，才用
    去掉空白后的标题做包含匹配（`a in b` 或 `b in a`），兼容背包页不显示
    商品 ID、或标题带规格后缀的情况。

    数量合计只累加能读出数字的条目；没有任何条目带数字时按命中的条目数
    计算（每个条目视为 1 件）。`items is None` 表示背包未知，返回
    `(False, 0.0)`，调用方不能据此判断“没到货”。
    """
    if items is None:
        return False, 0.0
    sid = int(sid)
    matches = [x for x in items if int(x.get("id") or 0) == sid]
    if not matches and title:
        key = _norm_title(title)
        if key:
            for x in items:
                t = _norm_title(x.get("title") or "")
                if t and (t in key or key in t):
                    matches.append(x)
    if not matches:
        return False, 0.0
    total = 0.0
    any_num = False
    for x in matches:
        c = _inv_count(x)
        if c is not None:
            total += c
            any_num = True
    if not any_num:
        total = float(len(matches))
    return True, total


def _xf_response_error(text):
    """从 XenForo 响应（HTML 片段或 JSON）里取错误说明，没有则返回空串。

    依次检查：
      1. HTML 错误块 `_page_error()`（`blockMessage--error` 等）；
      2. JSON 对象的 `error` 字段；
      3. JSON 对象的 `errors` 数组，取第一项的 `message` / `error` 或字符串；
      4. JSON 的 `message` 字段（`status` 为 `ok` 或空时不当作错误）。
    """
    err = _page_error(text)
    if err:
        return err
    s = str(text or "").strip()
    if not s.startswith("{"):
        return ""
    try:
        d = json.loads(s)
    except Exception:
        return ""
    if not isinstance(d, dict):
        return ""
    if d.get("error"):
        return _unescape_text(str(d["error"]))
    errs = d.get("errors")
    if isinstance(errs, list) and errs:
        first = errs[0]
        if isinstance(first, dict):
            return _unescape_text(str(first.get("message") or first.get("error") or ""))
        return _unescape_text(str(first))
    if d.get("message") and str(d.get("status") or "").lower() not in ("ok", ""):
        return _unescape_text(str(d["message"]))
    return ""


def _shop_stock_limit(text):
    """从详情页库存文本取可购买上限，返回非负整数；「不限」或读不到返回 None。

    常见格式：`10 / 10`（取第一个数字为当前可买数量）、`库存 9 / 10`、`5`、
    `0 / 10`；含「不限」「无限」「充足」「∞」时视为不限制数量。
    """
    s = _unescape_text(str(text or "")).strip()
    if not s or any(k in s for k in ("不限", "无限", "充足", "∞")):
        return None
    m = re.search(r'(\d[\d,]*)', s)
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", "")))
    except Exception:
        return None


def parse_shop_buy_input(raw):
    """解析商店页购买输入，返回 `(商品 ID, 数量)`；格式不合法返回 None。

    支持 `17`（数量 1）以及 `17x2`、`17*2`、`17×2`、`17 2`（数量 2）。
    商品 ID 和数量都必须是正整数；数量为 0、负数或带其它文字都视为不合法。
    """
    s = str(raw or "").strip()
    m = re.match(r'^(\d+)(?:(?:\s*[xX*×]\s*|\s+)(\d+))?$', s)
    if not m:
        return None
    sid = int(m.group(1))
    qty = int(m.group(2)) if m.group(2) else 1
    if sid <= 0 or qty <= 0:
        return None
    return sid, qty


def do_buy_item(client, cfg, item_id, confirm=False, quantity=1):
    """购买一个工具商店商品，走真实流程：详情预检 → 加购 → 付款台结算 → 核验。

    真实站点（DBTech Shop 2.x）的 `/tool-shop/<id>/purchase` 页面按钮是
    「加入购物车」，POST 只把道具放进购物车，不会扣款；实际结算在付款台
    `/tool-shop/checkout`，POST `/tool-shop/checkout/update`，提交
    `_xfToken`、`cart_keys[]`、`quantity[<key>]` 和 `purchase=""`。旧模板
    按钮为「购买 / 确认」时仍按直接购买提交（兼容旧页面）。

    参数：
      - confirm=False：只做只读预检（详情页 + 库存 + 余额 + 在售状态），
        不请求购买页、不 POST，用于面板 / 命令行的预览和确认提示；
      - confirm=True：执行真实购买，会扣款，调用方必须已获得用户确认；
      - quantity：购买数量，默认 1；必须是大于等于 1 的整数（接受数字或
        纯数字字符串），0、负数、小数、布尔值和其它文本直接返回错误，
        不发出任何请求；按「单价 × 数量」检查余额与详情页库存。

    返回字典包含旧字段（ok / item / price / currency / message / group /
    limit / wallet / balance_ok）以及 v2.6.6 新增字段：quantity、cost、
    cart_added、delivered、charged、wallet_after、inventory_item、flow，
    以及 v2.6.9 新增的 stock、stock_limit、stock_ok。
    数量非法、库存不足、余额不足或商品不可售时，在打开购买页 / 提交表单前
    直接返回原因。
    """
    sid = str(int(item_id))
    raw_qty = 1 if quantity is None else quantity
    qty = None
    if not isinstance(raw_qty, bool):
        try:
            if isinstance(raw_qty, float):
                if not raw_qty.is_integer():
                    raise ValueError
                qty = int(raw_qty)
            elif isinstance(raw_qty, str):
                if not re.match(r'^[+-]?\d+$', raw_qty.strip()):
                    raise ValueError
                qty = int(raw_qty.strip())
            else:
                qty = int(raw_qty)
        except Exception:
            qty = None
    res = {"ok": False, "item": None, "price": None, "currency": "", "message": "",
           "group": "", "limit": "", "stock": "", "stock_limit": None,
           "stock_ok": True, "wallet": {}, "balance_ok": True,
           "quantity": qty, "cost": None, "cart_added": False,
           "delivered": False, "charged": False, "wallet_after": None,
           "inventory_item": None}
    if qty is None or qty < 1:
        res["quantity"] = None
        res["message"] = "购买数量要是大于等于 1 的整数（收到：%r）" % (raw_qty,)
        return res
    shop_path = "/tool-shop/%s/" % sid
    purchase_path = "/tool-shop/%s/purchase" % sid
    # 第 1 步：读取商品详情页，取得名称、单价、用户组、限购与钱包余额。
    status, html = client.get(shop_path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("商品页返回 HTTP %s" % status)
    tm = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    res["item"] = _clean_attr(tm.group(1)) if tm else ("商品 %s" % sid)
    # 详情页价格在「价格信息」的 pairs--price 行（如「1 紫水晶」）；
    # 旧模板把价格放在购买按钮文字里，作为兜底。
    ptxt = ""
    pm = re.search(r'<dl\b[^>]*class="[^"]*pairs--price[^"]*"[^>]*>.*?'
                   r'<dt>\s*价格\s*</dt>\s*<dd[^>]*>(.*?)</dd>', html, re.S)
    if pm:
        ptxt = _unescape_text(pm.group(1))
    if not ptxt:
        pm2 = re.search(r'class="[^"]*\bbutton--purchase[^"]*"[^>]*>.*?</i>\s*(.*?)</a>', html, re.S)
        if pm2:
            ptxt = _unescape_text(pm2.group(1))
    p = re.search(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', ptxt) if ptxt else None
    if p:
        res["price"] = _num(p.group(1))
        res["currency"] = p.group(2)
    if res["price"] is not None:
        res["cost"] = res["price"] * qty
    detail = parse_shop_item_detail(html)
    res["group"] = detail.get("group") or ""
    res["limit"] = detail.get("limit") or ""
    res["stock"] = detail.get("stock") or ""
    res["stock_limit"] = _shop_stock_limit(res["stock"])
    res["wallet"] = detail.get("wallet") or {}
    on_sale = bool(re.search(r'href="/tool-shop/%s/purchase"' % sid, html))
    res["available"] = on_sale
    # 在售商品的库存上限明确且小于购买数量时直接拦下，不进入购买页。
    if on_sale and res["stock_limit"] is not None and qty > res["stock_limit"]:
        res["stock_ok"] = False
        res["message"] = "库存不足：当前可买 %d 件，想买 %d 件" % (res["stock_limit"], qty)
        return res
    # 第 2 步：余额前置检查。金额明确且页面读到了对应币种余额时，不足就直接
    # 返回，不进入购买页，也不产生任何 POST。
    if res["price"] is not None and res["currency"] and res["currency"] in res["wallet"]:
        have = res["wallet"][res["currency"]]
        need = res["price"] * qty
        if have + 1e-9 < need:
            res["balance_ok"] = False
            price_part = "%s %s" % (fmt_money(need), res["currency"])
            if qty > 1:
                price_part += "（%s × %d）" % (fmt_money(res["price"]), qty)
            res["message"] = "余额不足：需要 %s，当前只有 %s %s（差 %s）" % (
                price_part, fmt_money(have), res["currency"], fmt_money(need - have))
            return res
    # 第 3 步：未确认时只返回预览信息，不访问购买页。
    if not confirm:
        if not on_sale:
            res["message"] = "未确认，没有提交购买（该商品当前已售罄或已下架）"
        elif res["group"] and res["group"] not in ("无限制", "不限"):
            res["message"] = "未确认，没有提交购买（该道具仅限「%s」购买）" % res["group"]
        else:
            res["message"] = "未确认，没有提交购买"
        return res
    if not on_sale:
        res["message"] = "商品已售罄或已下架，没有提交购买"
        return res
    # 第 4 步：读取购买页，根据按钮文字选择「购物车结算」或「直接购买」。
    status, ph = client.get(purchase_path)
    if is_waf(status, ph):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("购买页返回 HTTP %s" % status)
    info = _purchase_form_info(ph, purchase_path)
    if info.get("uses_cart"):
        return _buy_via_cart(client, res, sid, qty, info, shop_path, purchase_path)
    # 旧模板 / 直接购买页：按钮本身就是「购买 / 确认」，POST 后即完成购买。
    if not info.get("form_found"):
        if info.get("blocked_reason"):
            res["message"] = "暂时不能购买：" + info["blocked_reason"]
        else:
            res["message"] = "购买页没找到提交表单（可能需要浏览器验证或页面改版）"
        return res
    if info.get("blocked_reason"):
        res["message"] = "暂时不能购买：" + info["blocked_reason"]
        return res
    action = info.get("action") or purchase_path
    data = dict(info.get("fields") or [])
    # 表单里的数量字段名可能是 quantity / amount / count / quantity[...]，
    # 命中哪个就改哪个；都没有时补一个 quantity 字段。
    qset = False
    for k in list(data.keys()):
        kl = k.lower()
        if kl in ("quantity", "amount", "count") or kl.startswith("quantity["):
            data[k] = str(qty)
            qset = True
    if not qset:
        data["quantity"] = str(qty)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(action) or purchase_path, data, headers={
        "Referer": BASE + shop_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _xf_response_error(rh)
    if err:
        res["message"] = "购买失败：" + err
        return res
    resp_ok = _xf_response_success(rh)
    if not resp_ok and any(k in rh for k in ("已购买", "成功购买")):
        resp_ok = True
    # 第 5 步：查背包页确认到货。直接购买模板没有付款台可对照，背包命中商品名
    # 或响应带成功信号都算成功；两者都没有时给出可能的限制提示。
    inv_ok = False
    try:
        st2, ih = client.get("/tool-shop/inventory/")
        if is_waf(st2, ih):
            raise WafBlocked()
        if st2 == 200 and res["item"] and res["item"][:6] in ih:
            inv_ok = True
    except WafBlocked:
        raise
    except Exception:  # noqa
        pass
    ok = inv_ok or resp_ok
    res["ok"] = ok
    res["delivered"] = bool(inv_ok or ok)
    if ok:
        res["message"] = ("购买成功" if inv_ok or not resp_ok
                          else "购买成功（背包页暂时没刷新出来，可稍后手动查看）")
    else:
        hint = ""
        if res["group"] and res["group"] not in ("无限制", "不限"):
            hint = "；该道具仅限「%s」购买" % res["group"]
        res["message"] = "提交了购买表单，但页面没有返回成功提示（可能余额不足、限购或权限不足%s）" % hint
    return res


def _buy_via_cart(client, res, sid, qty, info, shop_path, purchase_path):
    """购物车购买流程：加购 → 付款台提交 `purchase` → 核验到货与扣款。

    流程与字段：
      1. 先 GET `/tool-shop/checkout`，记录购物车内容、钱包和背包基线；
         目标商品已在购物车时不重复加购，直接进入结算。
      2. 需要加购时，按购买页表单字段提交 `/tool-shop/<id>/purchase`，
         数量字段名沿用页面原有的 `quantity`（或 `quantity[...]` 等）。
         加购后重新读取付款台，确认目标商品出现；没出现时从响应和页面
         提取限额 / 权限等原因返回。
      3. 用付款台表单的 `_xfToken` 提交 `/tool-shop/checkout/update`：
         只勾选目标商品的 `cart_keys[]`，但带上购物车每一行的
         `quantity[<key>]`（目标行用请求数量，其它行保留原数量），并附加
         `purchase=""`。只结算目标商品，不结算购物车里的其它商品。
      4. 提交后重新读取付款台、背包和商品详情页钱包：优先以背包数量增加
         判定到货；其次用钱包扣款金额、成功响应、目标商品已从购物车移除
         作为辅助成功信号。明确失败时，只清理本次新加购的目标商品，
         用户原本就在购物车里的商品不动。

    返回更新后的 `res`，新增 / 更新 `flow="cart"`、`cart_added`、
    `delivered`、`charged`、`wallet_after`、`inventory_item` 等字段。
    """
    sid_int = int(sid)
    res["flow"] = "cart"
    # 1. 读取付款台与背包基线。目标商品已在购物车时跳过加购；背包基线用于
    # 结算后按数量差判断是否真的到货。
    st_c, ch = client.get("/tool-shop/checkout")
    if is_waf(st_c, ch):
        raise WafBlocked()
    if st_c >= 400:
        res["message"] = "付款台返回 HTTP %s，没有提交购买" % st_c
        return res
    cart = parse_shop_checkout(ch)
    inv_before = _fetch_inventory(client)
    target_items = [it for it in cart["items"] if int(it.get("id") or 0) == sid_int]
    # 只记录本次新加购的 key；失败清理只删除这些条目。
    added_keys = []
    if not target_items:
        # 2. 加购前先检查购买页是否已提示限额 / 售罄 / 下架。
        if info.get("blocked_reason"):
            res["message"] = "暂时不能购买：" + info["blocked_reason"]
            return res
        # 沿用购买页原有表单字段与数量字段名；没有数量字段时使用 quantity。
        data = {}
        qname = ""
        for k, v in info.get("fields") or []:
            data[k] = v
            kl = k.lower()
            if kl in ("quantity", "amount", "count") or kl.startswith("quantity["):
                qname = k
        if not qname:
            qname = "quantity"
        data[qname] = str(qty)
        human_pause(0.8, 2.0)
        action = resolve_site_url(info.get("action") or purchase_path) or purchase_path
        st_a, rh = client.post(action, data, headers={
            "Referer": BASE + purchase_path,
        })
        if is_waf(st_a, rh):
            raise WafBlocked()
        err = _xf_response_error(rh)
        if err:
            res["message"] = "加入购物车失败：" + err
            return res
        st_c2, ch = client.get("/tool-shop/checkout")
        if is_waf(st_c2, ch):
            raise WafBlocked()
        if st_c2 >= 400:
            res["message"] = "加购后付款台返回 HTTP %s" % st_c2
            return res
        cart = parse_shop_checkout(ch)
        target_items = [it for it in cart["items"] if int(it.get("id") or 0) == sid_int]
        if not target_items:
            # 加购没生效时依次从响应 HTML、JSON 错误、限额文案中提取原因。
            reason = ""
            try:
                reason = _purchase_form_info(rh, purchase_path).get("blocked_reason") or ""
            except Exception:
                reason = ""
            if not reason:
                reason = _xf_response_error(rh)
            if not reason:
                mm = re.search(r'已达限额[^<\n]{0,80}', rh or "")
                if mm:
                    reason = _unescape_text(mm.group(0)).strip()
            res["message"] = "没有加入购物车：" + (
                reason if reason else
                "提交后购物车里没有出现「%s」（可能限购、权限不足或页面改版）" % (
                    res.get("item") or ("商品 #%s" % sid)))
            return res
        added_keys = [it["key"] for it in target_items]
        res["cart_added"] = True

    target_items = [it for it in cart["items"] if int(it.get("id") or 0) == sid_int]
    if not target_items:
        res["message"] = "付款台里找不到该商品，没有提交购买"
        return res
    target_keys = [it["key"] for it in target_items]
    # 详情页没读到价格时，用付款台条目的金额 / 数量反推单价。
    if res.get("price") is None and target_items and target_items[0].get("amount") is not None:
        res["price"] = float(target_items[0]["amount"]) / max(1, int(target_items[0].get("quantity") or 1))
        res["currency"] = res.get("currency") or target_items[0].get("currency") or ""
        res["cost"] = res["price"] * qty
    # 加购后按付款台钱包再核一次余额：详情页已查过，这里处理中途变价或
    # 详情页钱包数据过期的情况；余额不足时只清理本次新加购的商品。
    cur = res.get("currency") or ""
    need = (res["price"] * qty) if res.get("price") is not None else None
    wallet_now = cart.get("wallet") or {}
    if cur and need is not None and cur in wallet_now and wallet_now[cur] + 1e-9 < need:
        cleaned = _cleanup_cart_items(client, added_keys) if added_keys else False
        res["balance_ok"] = False
        price_part = "%s %s" % (fmt_money(need), cur)
        if qty > 1:
            price_part += "（%s × %d）" % (fmt_money(res["price"]), qty)
        res["message"] = "余额不足：需要 %s，当前只有 %s %s（差 %s）%s" % (
            price_part, fmt_money(wallet_now[cur]), cur,
            fmt_money(need - wallet_now[cur]),
            "（已将该商品移出购物车）" if cleaned else "")
        return res
    # 3. 读取付款台表单 token，构造结算提交。只勾选 target_keys；其它行
    # 仍带上原数量，保持表单字段完整，但不会被结算。
    form = find_form(ch, action_keyword="/tool-shop/checkout/update")
    token = ""
    if form:
        for k, v in form[1]:
            if k == "_xfToken":
                token = v
                break
    if not form or not token:
        # 缺少 token 无法提交结算；清理本次加购，避免商品留在购物车。
        cleaned = _cleanup_cart_items(client, added_keys) if added_keys else False
        res["message"] = "付款台没找到结算表单或校验 token，没有提交购买" + (
            "（已将该商品移出购物车）" if cleaned else "")
        return res
    body = [("_xfToken", token)]
    for k in target_keys:
        body.append(("cart_keys[]", k))
    for it in cart["items"]:
        q = str(qty) if it["key"] in target_keys else str(it.get("quantity") or 1)
        body.append(("quantity[%s]" % it["key"], q))
    body.append(("purchase", ""))
    human_pause(0.8, 2.0)
    st_p, rh = client.post("/tool-shop/checkout/update", body, headers={
        "Referer": BASE + "/tool-shop/checkout",
    })
    if is_waf(st_p, rh):
        raise WafBlocked()
    err = _xf_response_error(rh)
    if err:
        # 站点明确返回错误：展示原始错误信息，并清理本次加购的商品。
        cleaned = _cleanup_cart_items(client, added_keys) if added_keys else False
        res["message"] = "购买失败：" + err + ("（已将该商品移出购物车）" if cleaned else "")
        return res
    # 4. 核验结果。读取三个独立来源：付款台目标商品是否消失、背包是否多出
    # 道具、详情页钱包是否扣款；任一步读取失败都按“未知”处理，不抛异常。
    cart_after = None
    try:
        st_ca, ch_after = client.get("/tool-shop/checkout")
        if is_waf(st_ca, ch_after):
            raise WafBlocked()
        if st_ca == 200:
            cart_after = parse_shop_checkout(ch_after)
    except WafBlocked:
        raise
    except Exception:
        cart_after = None
    still_in_cart = False
    if cart_after is not None:
        still_in_cart = any(int(it.get("id") or 0) == sid_int for it in cart_after["items"])
    inv_after = _fetch_inventory(client)
    wallet_after = None
    try:
        st3, dh = client.get(shop_path)
        if is_waf(st3, dh):
            raise WafBlocked()
        if st3 == 200:
            wallet_after = parse_shop_item_detail(dh).get("wallet") or {}
    except WafBlocked:
        raise
    except Exception:
        wallet_after = None
    res["wallet_after"] = wallet_after or {}
    # 扣款判定：同一币种余额减少量不少于「单价 × 数量」。
    charged = False
    if wallet_after and res.get("currency") and res.get("price") is not None:
        cur2 = res["currency"]
        before = (res.get("wallet") or {}).get(cur2)
        after = wallet_after.get(cur2)
        if before is not None and after is not None:
            need2 = res["price"] * qty
            if float(before) - float(after) >= need2 - 1e-6:
                charged = True
    # 到货判定：背包基线里没有该道具、结算后出现；或结算后数量比基线多。
    # 两次都读不到背包（None）时 delivered 为 False，交给下面的辅助信号判断。
    found_b, have_b = _inventory_quantity(inv_before, sid_int, res.get("item"))
    found_a, have_a = _inventory_quantity(inv_after, sid_int, res.get("item"))
    delivered = bool(found_a and ((not found_b) or have_a > have_b))
    inv_match = None
    if delivered and inv_after:
        for x in inv_after:
            if int(x.get("id") or 0) == sid_int:
                inv_match = x
                break
        if inv_match is None:
            inv_match = {"id": sid_int, "title": res.get("item") or "道具", "count": ""}
    resp_ok = _xf_response_success(rh)
    # 站点结算成功后会清空已购条目；背包 / 钱包读取失败或延迟刷新时，
    # 购物车已移除目标商品可作为辅助成功信号，提示用户稍后核对背包。
    cart_cleared = (cart_after is not None and not still_in_cart)
    res["delivered"] = delivered
    res["charged"] = charged
    res["inventory_item"] = inv_match
    # 结果优先级：背包已到货 > 钱包已扣款 > 响应成功 > 购物车已清空目标。
    if delivered:
        res["ok"] = True
        unit_title = (inv_match or {}).get("title") or res.get("item") or "道具"
        if have_a and float(have_a).is_integer():
            cnt_txt = " ×%d" % int(have_a)
        elif have_a:
            cnt_txt = " ×%s" % fmt_money(have_a)
        else:
            cnt_txt = ""
        res["message"] = "购买成功，已到背包：%s%s" % (unit_title, cnt_txt)
    elif charged or resp_ok or cart_cleared:
        res["ok"] = True
        if charged:
            res["message"] = "已扣款，购买成功（背包页暂时没读到该道具，可稍后手动查看）"
        elif resp_ok:
            res["message"] = "购买成功（背包页暂时没刷新出来，可稍后手动查看）"
        else:
            res["message"] = "已提交购买，购物车中已移除该商品（背包页暂时没读到，可稍后手动查看）"
    else:
        hint = ""
        if res.get("group") and res["group"] not in ("无限制", "不限"):
            hint = "；该道具仅限「%s」购买" % res["group"]
        res["message"] = "提交了购买表单，但页面没有返回成功提示（可能余额不足、限购或权限不足%s）" % hint
        if added_keys and still_in_cart:
            if _cleanup_cart_items(client, added_keys):
                res["message"] += "（已将该商品移出购物车）"
    return res


def _find_thread_item_action(html, kind=None):
    """在主题页里找「使用顶贴卡 / 高亮卡」的表单。

    返回 (action, fields, matched_text) 或 None。kind 为 bump / highlight 时
    优先匹配对应关键字；找不到精确匹配时再退回任何 /tool-shop/ 或 bump 表单。
    """
    keys = []
    if kind == "bump":
        keys = ["顶贴", "bump"]
    elif kind == "highlight":
        keys = ["高亮", "highlight", "style"]
    cands = []
    for action, method, fields, tag in iter_forms(html):
        if method != "post":
            continue
        # 把 form 开标签和后面 600 字符（按钮文字通常紧跟在里面）一起纳入匹配
        pos = html.find(tag)
        text = html[pos:pos + 600] if pos >= 0 else tag
        low = (action + " " + text).lower()
        if "openbonus" in low or "add-reply" in low or "search" in low or "cookies" in low:
            continue
        if keys and any(k.lower() in low for k in keys):
            cands.insert(0, (action, fields, _unescape_text(text)[:60]))
        elif "/tool-shop/" in action or "bump" in low or "顶贴" in low or "高亮" in low:
            cands.append((action, fields, _unescape_text(text)[:60]))
    return cands[0] if cands else None


def do_thread_item_action(client, cfg, thread, kind="bump"):
    """尝试在主题页使用背包里的顶贴卡 / 高亮卡。

    thread 可以是完整 URL、/threads/xxx/ 或 slug。页面没有可用表单时返回
    {ok: False, reason: ...}。
    """
    raw = str(thread or "").strip()
    if not raw:
        return {"ok": False, "reason": "没填主题"}
    if raw.startswith("http"):
        p = resolve_site_url(raw)
        if not p:
            return {"ok": False, "reason": "主题地址不是本站"}
        path = p
    elif raw.startswith("/"):
        path = raw
    else:
        path = "/threads/%s/" % raw
    status, html = client.get(path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        return {"ok": False, "reason": "主题页返回 HTTP %s" % status}
    found = _find_thread_item_action(html, kind=kind)
    if not found:
        return {"ok": False, "reason": "主题页没找到「%s」可用的表单入口（可能背包里没对应卡或页面改版）" % kind}
    action, fields, matched = found
    data = dict(fields)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(action) or path, data, headers={
        "Referer": BASE + path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    if err:
        return {"ok": False, "reason": "提交失败：" + err}
    return {"ok": True, "reason": "已提交（入口：%s）" % matched, "thread": path}


def maybe_auto_shop(client, cfg, state=None, on_msg=None):
    """自动顶贴 / 高亮：默认关闭，开启后受每日预算和最低余额双重限制。

    流程：依次处理配置里的主题 → 先尝试直接使用已有卡 → 不行再买一张卡
    （受 bump_budget_per_day / min_gold_reserve 限制）后重试。每个主题每天
    只试一次（state.shop_attempts），任何一步失败只记日志，不中断主流程。
    """
    sc = cfg.get("shop") or {}
    res = {"bumped": 0, "highlighted": 0, "bought": 0, "skipped": 0, "reasons": []}
    if not sc.get("enabled", False):
        res["reasons"].append("工具商店自动化未开启")
        return res
    today = time.strftime("%Y-%m-%d")
    if state is not None:
        att = state.setdefault("shop_attempts", {})
        if att.get("date") != today:
            state["shop_attempts"] = {"date": today, "spent": 0.0, "items": {}}
            att = state["shop_attempts"]
    else:
        att = {"date": today, "spent": 0.0, "items": {}}
    attempts = att.setdefault("items", {})
    # 每日花费按「顶贴 / 高亮」分别记账，各自有自己的预算上限。
    # 老 state.json 里的 spent 是单个数字，读进来当成顶贴已花。
    raw_spent = att.get("spent")
    if isinstance(raw_spent, dict):
        spent_by = {"bump": float(raw_spent.get("bump") or 0),
                    "highlight": float(raw_spent.get("highlight") or 0)}
    else:
        spent_by = {"bump": float(raw_spent or 0), "highlight": 0.0}

    def log(msg):
        """把原因追加到结果列表，并同步通知可选的 on_msg 回调。"""
        res["reasons"].append(msg)
        if on_msg:
            on_msg(msg)

    def do_kind(kind, enabled, threads, item_id, item_cost, budget=None):
        """处理自动商店中的一类操作（bump / highlight）。

        参数：
            kind: "bump" 或 "highlight"，用于去重键与分开记账。
            enabled: 该类操作是否开启。
            threads: 目标主题 URL / slug 列表。
            item_id: 对应道具 ID。
            item_cost: 单次价格，用于预算与结果汇总。
            budget: 该类操作的每日预算上限；None 表示不限制。
        行为：
            跳过已尝试过的主题（state.shop_attempts.items），在预算内调用
            do_thread_item_action()；失败、WAF 或异常按原有状态标记处理。
        """
        if not enabled:
            return
        if not threads:
            res["skipped"] += 1
            return
        for th in threads:
            tkey = "%s:%s" % (kind, th)
            if tkey in attempts:
                continue
            attempts[tkey] = "trying"
            try:
                act = do_thread_item_action(client, cfg, th, kind=kind)
                if act.get("ok"):
                    attempts[tkey] = "ok"
                    if kind == "bump":
                        res["bumped"] += 1
                    else:
                        res["highlighted"] += 1
                    log("%s成功：%s" % ("顶贴" if kind == "bump" else "高亮", th))
                    continue
                # 直接用卡不行：看预算和余额是否允许买卡
                cost = float(item_cost or 0)
                if budget is not None and spent_by[kind] + cost > float(budget):
                    attempts[tkey] = "over-budget"
                    log("%s跳过（今日预算不够）：%s" % (kind, th))
                    continue
                if res_wallet is not None:
                    reserve = float(sc.get("min_gold_reserve", 1000) or 0)
                    total_spent = sum(spent_by.values())
                    if float(res_wallet) - total_spent - cost < reserve:
                        attempts[tkey] = "low-balance"
                        log("%s跳过（余额低于保留线）：%s" % (kind, th))
                        continue
                buy = do_buy_item(client, cfg, item_id, confirm=True)
                if not buy.get("ok"):
                    attempts[tkey] = "buy-failed"
                    log("%s买卡没成：%s" % (kind, buy.get("message") or ""))
                    continue
                res["bought"] += 1
                spent_by[kind] += cost
                att["spent"] = dict(spent_by)
                act2 = do_thread_item_action(client, cfg, th, kind=kind)
                if act2.get("ok"):
                    attempts[tkey] = "ok"
                    if kind == "bump":
                        res["bumped"] += 1
                    else:
                        res["highlighted"] += 1
                    log("%s成功（新买卡）：%s" % ("顶贴" if kind == "bump" else "高亮", th))
                else:
                    attempts[tkey] = "use-failed"
                    log("%s卡买了但没用上：%s" % (kind, act2.get("reason") or ""))
            except WafBlocked:
                attempts.pop(tkey, None)
                raise
            except Exception as e:  # noqa
                attempts[tkey] = "error"
                log("%s出错：%s" % (kind, str(e)[:60]))

    res_wallet = None
    try:
        _, snap = fetch_home(client)
        res_wallet = snap.get("wallet")
    except WafBlocked:
        raise
    except Exception:  # noqa
        pass
    do_kind("bump", sc.get("auto_bump", False), list(sc.get("bump_threads") or []),
            sc.get("bump_item_id", 17), sc.get("bump_item_cost", 100),
            budget=sc.get("bump_budget_per_day", 100))
    do_kind("highlight", sc.get("auto_highlight", False), list(sc.get("highlight_threads") or []),
            sc.get("highlight_item_id", 9), sc.get("highlight_item_cost", 500),
            budget=sc.get("highlight_budget_per_day", 500))
    return res


# ---- 转账 / 发金粒 ---------------------------------------------------------

def _find_transfer_form(html, send_path):
    """从转账页面里找出表单，并识别用户名 / 金额 / 附言字段名。"""
    for action, method, fields, tag in iter_forms(html):
        if method != "post":
            continue
        if send_path and send_path not in action and "send-credit" not in action and "transfer" not in action:
            continue
        names = [k for k, _ in fields]
        user_f = next((k for k in names if k.lower() in (
            "username", "user", "recipient", "to", "to_user", "user_id", "username_id")), None)
        amt_f = next((k for k in names if k.lower() in (
            "amount", "points", "credits", "value", "credit", "money")), None)
        msg_f = next((k for k in names if k.lower() in (
            "message", "comment", "note", "reason", "memo")), None)
        if user_f and amt_f:
            return {"action": action, "fields": fields, "user_field": user_f,
                    "amount_field": amt_f, "message_field": msg_f, "tag": tag}
    return None


def do_transfer(client, cfg, to_user, amount, message=None, confirm=False):
    """向站内用户转出金粒，返回操作结果字典。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 transfer.send_path / message。
        to_user: 收款用户名，不能为空。
        amount: 转账金额，必须为正数；提交时去掉多余的小数零。
        message: 附言；为 None 时使用配置里的默认附言。
        confirm: 必须显式传 True 才会提交表单（CLI --yes / 面板确认）。
    返回：
        dict：ok、message、to、amount、form（识别出的用户 / 金额 / 附言字段名）。
        confirm=False 时只解析页面并返回「未确认，没有提交转账」。
    异常：
        金额或用户名非法抛 ValueError；WAF 抛 WafBlocked；页面 HTTP 错误抛
        RuntimeError。页面字段按常见字段名自动识别，提交后检查错误提示和流水。
    """
    tc = cfg.get("transfer") or {}
    send_path = resolve_site_url(tc.get("send_path") or "/credits/send-credit") or "/credits/send-credit"
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise ValueError("金额要是数字")
    if amount <= 0:
        raise ValueError("金额要大于 0")
    to_user = str(to_user or "").strip()
    if not to_user:
        raise ValueError("收款用户名不能为空")
    if message is None:
        message = tc.get("message") or ""
    res = {"ok": False, "message": "", "to": to_user, "amount": amount, "form": None}
    status, html = client.get(send_path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("转账页返回 HTTP %s" % status)
    form = _find_transfer_form(html, send_path)
    if not form:
        res["message"] = "转账页没找到可用表单（可能没开支付密码或页面改版）"
        return res
    res["form"] = {"user_field": form["user_field"], "amount_field": form["amount_field"],
                   "message_field": form["message_field"]}
    if not confirm:
        res["message"] = "未确认，没有提交转账"
        return res
    data = dict(form["fields"])
    data[form["user_field"]] = to_user
    data[form["amount_field"]] = ("%.2f" % amount).rstrip("0").rstrip(".")
    if form["message_field"]:
        data[form["message_field"]] = str(message)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(form["action"]) or send_path, data, headers={
        "Referer": BASE + send_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    if err:
        res["message"] = "转账失败：" + err
        return res
    ok = any(k in rh for k in ("转账成功", "已转账", "发送成功", "成功转"))
    if not ok:
        # 没明确错误也回查一次流水，看有没有新增的 transfer 事件
        try:
            rows = fetch_transactions(client, cfg, max_pages=1, stop_after=5)
            top = rows[0] if rows else {}
            if "transfer" in str(top.get("key") or "") and float(top.get("amount") or 0) < 0:
                ok = True
        except WafBlocked:
            raise
        except Exception:  # noqa
            pass
    res["ok"] = ok
    res["message"] = "转账成功" if ok else "提交了转账表单，但没看到成功提示（可能余额不足/需要支付密码）"
    return res


def maybe_auto_transfer(client, cfg, state=None, wallet=None, on_msg=None):
    """按配置执行一次自动转账：默认关闭，按日限额和收款人轮换。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 transfer.auto_enabled / recipients / amount /
            min_gold_reserve / max_per_day。
        state: 可选的运行状态字典；用 transfer_today 记录日期、已转次数和
            下一个收款人游标，跨天使游标延续。
        wallet: 当前钱包金粒数；为 None 时在需要时请求首页读取。
        on_msg: 可选字符串回调，用于输出跳过、成功、失败原因。
    返回：
        dict：ok、skipped、reason、to、amount，并合并 do_transfer() 的结果。
        未开启、无收款人、金额非正、达到每日次数、余额低于保留线时返回
        skipped=True 与具体原因；WAF 异常向上抛出。
    """
    tc = cfg.get("transfer") or {}
    res = {"ok": False, "skipped": True, "reason": "", "to": "", "amount": 0.0}
    if not tc.get("auto_enabled", False):
        res["reason"] = "未开启自动转账"
        return res
    recipients = [str(x).strip() for x in (tc.get("recipients") or []) if str(x).strip()]
    if not recipients:
        res["reason"] = "没有配置收款人"
        return res
    try:
        amount = float(tc.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        res["reason"] = "转账金额未设置或不是正数"
        return res
    today = time.strftime("%Y-%m-%d")
    if state is not None:
        tr = state.setdefault("transfer_today", {"date": today, "count": 0, "cursor": 0})
        if tr.get("date") != today:
            state["transfer_today"] = {"date": today, "count": 0, "cursor": tr.get("cursor", 0)}
            tr = state["transfer_today"]
    else:
        tr = {"date": today, "count": 0, "cursor": 0}
    max_day = max(0, int(tc.get("max_per_day", 1) or 0))
    if tr.get("count", 0) >= max_day:
        res["reason"] = "今天自动转账次数已用完"
        return res
    if wallet is None:
        try:
            _, snap = fetch_home(client)
            wallet = snap.get("wallet")
        except WafBlocked:
            raise
        except Exception:  # noqa
            wallet = None
    reserve = float(tc.get("min_gold_reserve", 1000) or 0)
    if wallet is not None and float(wallet) < amount + reserve:
        res["reason"] = "钱包 %.2f 金粒，不够转 %.2f 且保留 %.0f" % (float(wallet), amount, reserve)
        if on_msg:
            on_msg("自动转账跳过：" + res["reason"])
        return res
    who = recipients[int(tr.get("cursor", 0)) % len(recipients)]
    r = do_transfer(client, cfg, who, amount, confirm=True)
    res.update(r)
    res["skipped"] = False
    if r.get("ok"):
        tr["count"] = int(tr.get("count", 0)) + 1
        tr["cursor"] = int(tr.get("cursor", 0)) + 1
        if state is not None:
            state["transfer_today"] = tr
        if on_msg:
            on_msg("自动转账成功：给 %s 转 %.2f 金粒" % (who, amount))
    else:
        if on_msg:
            on_msg("自动转账没成：" + str(r.get("message") or ""))
    return res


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


def find_bonus_forms(html):
    """返回页面里所有可提交的红包表单：[{action, post_id, token}, ...]。

    同一主题可能有多楼红包，每个 openBonus 表单都要尝试；缺少 _xfToken 的表单
    跳过，按 action 去重并保持页面顺序。
    """
    out = []
    seen = set()
    for m in re.finditer(r'<form[^>]+action="(/posts/(\d+)/openBonus)"[^>]*>(.*?)</form>', html, re.S):
        action = m.group(1)
        if action in seen:
            continue
        inner = m.group(3)
        tm = re.search(r'name="_xfToken"[^>]*value="([^"]+)"', inner)
        if not tm:
            tm = re.search(r'value="([^"]+)"[^>]*name="_xfToken"', inner)
        if not tm:
            continue
        seen.add(action)
        out.append({"action": action, "post_id": m.group(2), "token": tm.group(1)})
    return out


def find_bonus_form(html):
    """兼容入口：返回页面里第一个可提交的红包表单，没有则返回 None。"""
    forms = find_bonus_forms(html)
    return forms[0] if forms else None


def parse_thread_links(html, keywords=None):
    """从主题列表页提取 [(url, title)]，按 URL 去重并保持页面顺序。

    优先匹配带 data-tp-primary="on" 的主题标题链接，标题内部允许嵌套
    span/strong 等标签；页面上没有该属性时退回到普通 /threads/ 链接。
    keywords 非空时只保留标题包含任一关键词的主题。
    """
    anchors = re.findall(
        r'<a href="(/threads/[^"#]+)"[^>]*data-tp-primary="on"[^>]*>(.*?)</a>',
        html, re.S)
    if not anchors:
        anchors = re.findall(
            r'<a href="(/threads/[^"#]+)"[^>]*>(.*?)</a>', html, re.S)
    out = []
    seen = set()
    for href, inner in anchors:
        u = _norm_thread(href)
        if not u or u in seen:
            continue
        title = _unescape_text(re.sub(r"<[^>]+>", " ", inner))
        title = re.sub(r"\s+", " ", title).strip()
        if keywords and not any(k in title for k in keywords):
            continue
        seen.add(u)
        out.append((u, title))
    return out


def search_threads(client, keyword, max_pages=20, deadline=None, title_only=False):
    """用站内搜索接口按关键词检索主题，翻完可用分页后返回 URL 列表。

    过程：读取搜索页表单 token → POST /search/search 拿第一页与搜索 ID →
    按页面导航继续请求 /search/<id>/?page=N&q=...，最多 max_pages 页。
    title_only=True 时附带 c[title_only]=1，只匹配标题，减少正文噪声并
    检出标题含「发金粒 / 送金粒 / 领金粒」但正文不含原有关键词的旧帖。
    搜索词按相关性排序，每页可能有多条链接指向同一主题，按 URL 去重。
    deadline 为 time.time() 时间戳时到点停止继续翻页，返回已有结果；
    WAF 抛 WafBlocked。
    """
    st, html = client.get("/search/")
    if is_waf(st, html):
        raise WafBlocked()
    m = re.search(r'name="_xfToken"\s+value="([^"]+)"', html)
    if not m:
        return []
    data = {"keywords": keyword, "_xfToken": m.group(1)}
    if title_only:
        data["c[title_only]"] = "1"
    st, html = client.post("/search/search", data,
                           headers={"Referer": BASE + "/search/"})
    if is_waf(st, html):
        raise WafBlocked()
    out = []
    seen = set()

    def collect(page_html):
        """收集一页搜索里的主题 URL，追加到 out 并去重。"""
        for u, _t in parse_thread_links(page_html):
            if u not in seen:
                seen.add(u)
                out.append(u)

    collect(html)
    sid_m = re.search(r'/search/(\d+)/', html)
    if not sid_m:
        return out
    sid = sid_m.group(1)
    q = urllib.parse.quote(str(keyword))
    for p in range(2, max(1, int(max_pages)) + 1):
        if deadline is not None and time.time() >= deadline:
            break
        if ("page=%d" % p) not in html:
            break
        st, html = client.get("/search/%s/?page=%d&q=%s&o=relevance" % (sid, p, q))
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            break
        collect(html)
    return out


def section_threads(client, section, page_from=1, page_to=2, keywords=None):
    """翻取指定版块路径的主题列表，返回 [(url, title)]。

    section 形如 /forums/questions/、/employ/、/servers/；page_from 与
    page_to 是 1 起始的页码，超出末页时该页返回空列表。keywords 为 None
    时保留整页主题，传入关键词列表时只保留标题包含任一关键词的主题。
    """
    base = "/" + str(section).strip("/") + "/"
    out = []
    seen = set()
    for p in range(int(page_from), int(page_to) + 1):
        path = base if p == 1 else f"{base}page-{p}/"
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            continue
        for u, title in parse_thread_links(html, keywords):
            if u not in seen:
                seen.add(u)
                out.append((u, title))
    return out


def forum_threads(client, forum="water", page_from=1, page_to=2, keywords=None):
    """翻取 /forums/<forum>/ 版块列表，可按标题关键词过滤主题。"""
    return section_threads(client, "/forums/%s/" % str(forum).strip("/"),
                           page_from, page_to, keywords)


def whats_new_threads(client, keywords, pages=2):
    """翻取 /whats-new/posts/ 最新回复列表，返回标题包含任一关键词的主题 [(url, title)]。"""
    out = []
    seen = set()
    for p in range(1, max(1, int(pages)) + 1):
        path = "/whats-new/posts/" if p == 1 else f"/whats-new/posts/{p}/"
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            continue
        for u, title in parse_thread_links(html, keywords):
            if u not in seen:
                seen.add(u)
                out.append((u, title))
    return out


def discover_red_threads(client, cfg, state=None, deadline=None, full=False, on_progress=None):
    """汇总红包候选：最新回复、关键词搜索、水区历史页和额外版块，返回 {url: title}。

    来源由 red_packet.sources.{whats_new,search,forum_pages} 控制；任何一路被
    WAF 拦都直接上抛，其他异常只跳过该路。full=False 时搜索每轮轮换一个关键词
    （翻完该关键词的全部搜索页），水区按 forum_cursor 翻 forum_pages_per_scan 页，
    额外版块按 extra_forum_index 和 extra_forum_cursors 轮转翻页；full=True 时
    遍历全部关键词的搜索页、水区 1..forum_total_pages 和每个额外版块
    1..extra_forums_total_pages（遇到空页停止），不移动游标。额外版块不按标题
    过滤，标题不含红包字眼的求助帖也会进入候选。deadline 是 time.time() 的时间戳，
    到点停止往后翻并返回已有候选。on_progress 为可选进度回调，接收一行阶段说明，
    回调异常不影响发现流程。
    """
    rp = cfg.get("red_packet", {})
    kws = list(rp.get("keywords") or ["红包"])
    title_kws = list(rp.get("title_keywords") or ["红包"])
    title_only = bool(rp.get("search_title_only", True))
    src = rp.get("sources") or {}
    forum = str(rp.get("forum") or "water")
    cands = {}
    st_s = state if state is not None else {}

    def late():
        """本轮发现截止时间是否已到；deadline 为 None 时永不超时。"""
        return deadline is not None and time.time() >= deadline

    def progress(msg):
        """调用 on_progress 汇报阶段进度，忽略回调异常。"""
        if on_progress is not None:
            try:
                on_progress(msg)
            except Exception:
                pass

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

    # 2) 全站搜索：普通模式每轮换一个关键词，全量模式遍历全部关键词
    if src.get("search", True) and kws and not late():
        if full:
            kw_list = kws
        else:
            cur = int(st_s.get("search_cursor", 0) or 0)
            kw_list = [kws[cur % len(kws)]]
            st_s["search_cursor"] = cur + 1
        for kw_idx, kw in enumerate(kw_list, 1):
            if late():
                break
            try:
                for u in search_threads(client, kw, deadline=deadline, title_only=title_only):
                    cands.setdefault(u, "")
                    if late():
                        break
            except WafBlocked:
                raise
            except Exception:
                pass
            progress("关键词 %d/%d：%s · 候选 %d" % (kw_idx, len(kw_list), kw, len(cands)))

    # 3) 水区历史页：很早发但没领完的红包也能翻出来
    if src.get("forum_pages", True) and not late():
        total = max(1, int(rp.get("forum_total_pages", 125) or 125))
        if full:
            pages = list(range(1, total + 1))
        else:
            cur = int(st_s.get("forum_cursor", 1) or 1)
            per = int(rp.get("forum_pages_per_scan", 3) or 3)
            pages = [((cur - 1 + i) % total) + 1 for i in range(per)]
        moved = 0
        total_pages = len(pages)
        for pg_idx, pg in enumerate(pages, 1):
            if late():
                break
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
            if pg_idx % 20 == 0 or pg_idx == total_pages:
                progress("水区历史页 %d/%d · 候选 %d" % (pg_idx, total_pages, len(cands)))
        if not full:
            st_s["forum_cursor"] = ((cur - 1 + moved) % total) + 1

    # 4) 额外版块：不按标题过滤，标题里没写红包的求助帖同样进入候选
    extra = [str(x).strip() for x in (rp.get("extra_forums") or []) if str(x).strip()]
    if src.get("forum_pages", True) and extra and not late():
        total = max(1, int(rp.get("extra_forums_total_pages", 140) or 140))
        per = max(1, int(rp.get("extra_forums_pages_per_scan", 1) or 1))
        if full:
            for sec_idx, sec in enumerate(extra, 1):
                if late():
                    break
                base = "/" + sec.strip("/") + "/"
                for pg in range(1, total + 1):
                    if late():
                        break
                    try:
                        got = section_threads(client, base, pg, pg, None)
                    except WafBlocked:
                        raise
                    except Exception:
                        got = []
                    if not got:
                        break
                    for u, t in got:
                        cands.setdefault(u, t)
                    if pg % 20 == 0 or pg == total:
                        progress("补充版块 %d/%d 第 %d 页 · 候选 %d" % (sec_idx, len(extra), pg, len(cands)))
                progress("补充版块 %d/%d：%s 已翻完 · 候选 %d" % (sec_idx, len(extra), base, len(cands)))
        else:
            cursors = st_s.setdefault("extra_forum_cursors", {})
            idx = int(st_s.get("extra_forum_index", 0) or 0) % len(extra)
            for _ in range(per):
                if late():
                    break
                base = "/" + extra[idx].strip("/") + "/"
                cur = int(cursors.get(base, 1) or 1)
                if cur < 1 or cur > total:
                    cur = 1
                try:
                    got = section_threads(client, base, cur, cur, None)
                except WafBlocked:
                    raise
                except Exception:
                    got = []
                if got:
                    for u, t in got:
                        cands.setdefault(u, t)
                    cursors[base] = (cur % total) + 1
                    progress("补充版块 %s 第 %d 页 · 候选 %d" % (base, cur, len(cands)))
                else:
                    cursors[base] = 1
                    progress("补充版块 %s 第 %d 页为空 · 候选 %d" % (base, cur, len(cands)))
                idx = (idx + 1) % len(extra)
                st_s["extra_forum_index"] = idx

    return cands


def claim_red_packet(client, claim, thread_url, message):
    """给指定红包帖提交 openBonus 表单并对比钱包前后差额。

    返回 (ok, amount)：提交被 WAF 拦截抛 WafBlocked；页面错误或无表单
    返回 (False, 0.0)；钱包差值为 0 视为已领过或已领完。
    """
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


def thread_last_page_url(url, html):
    """从主题页的分页链接里取最大页码，返回该主题最后一页的 URL。

    页面没有分页链接时返回 None；用于全量巡检在首页没发现 openBonus
    表单时补查末页，避免红包发在回复楼里的帖子被漏掉。
    """
    path = urllib.parse.urlparse(url).path.rstrip('/')
    if not path:
        return None
    pages = []
    for m in re.finditer(re.escape(path) + r'/page-(\d+)', html or ""):
        try:
            pages.append(int(m.group(1)))
        except ValueError:
            pass
    if not pages:
        return None
    return url.rstrip('/') + '/page-%d' % max(pages)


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


def scan_red_packets(client, cfg, state, limit=None, on_msg=None, full=False, on_progress=None):
    """巡检一轮红包。返回 {scanned, claimed:[{url,title,amount}], earned, skipped, elapsed, timed_out, queued}

    流程：discover_red_threads 汇总候选 → 新候选与 state["red_queue"] 合并 →
    逐个打开找 openBonus 表单 → 每个表单提交一次并对比钱包前后差额。
    limit 不传时取 red_packet.max_threads_per_scan；单轮总时长受
    red_packet.scan_timeout_seconds 限制（默认 60 秒，0 = 不限），到点就把
    timed_out 置 True 收工，没轮到的候选留在 red_queue 里下次继续。
    full=True 时做全量巡检：遍历全部关键词搜索页、水区与补充版块历史页，不限帖数、不限
    时间，只处理未检查过的候选（跳过 state["red_checked"] 里已有的主题）。
    on_progress 为可选进度回调，接收发现候选与检查候选的阶段说明。
    """
    rp = cfg.get("red_packet", {})
    res = {"scanned": 0, "claimed": [], "earned": 0.0, "skipped": 0,
           "elapsed": 0.0, "timed_out": False, "queued": 0}
    if not rp.get("enabled", True):
        res["disabled"] = True
        return res

    started = time.time()
    budget = 0.0 if full else float(rp.get("scan_timeout_seconds", 60) or 0)
    scan_deadline = started + budget if budget > 0 else None

    def late():
        """本轮巡检是否到达时间上限；full=True 或 scan_timeout_seconds=0 时永不超时。"""
        return scan_deadline is not None and time.time() >= scan_deadline

    checked = state.setdefault("red_checked", {})
    now = started
    # 清理太老的已检查记录，state 不会越滚越大（checked_keep_days=0 时不清）
    keep_days = float(rp.get("checked_keep_days", 30) or 0)
    if keep_days > 0:
        cutoff = now - keep_days * 86400
        checked = {u: t for u, t in checked.items() if float(t or 0) >= cutoff}
        state["red_checked"] = checked

    cands = discover_red_threads(client, cfg, state, deadline=scan_deadline, full=full,
                                 on_progress=on_progress)
    recheck = float(rp.get("recheck_hours", 6) or 6) * 3600
    claimed_keep = max(1, int(rp.get("claimed_keep", 200) or 200))
    msgs = rp.get("claim_message") or ["感谢楼主的红包！"]

    def skip_checked(url):
        """是否跳过这个主题：全量模式跳所有看过的，普通模式按 recheck_hours 重检。"""
        if url not in checked:
            return False
        if full:
            return True
        try:
            last = float(checked.get(url, 0) or 0)
        except Exception:
            last = 0
        return now - last < recheck

    # 读取/整理持久候选队列；旧字符串条目也兼容
    queue = state.setdefault("red_queue", [])
    norm = []
    qseen = set()
    for item in queue:
        if isinstance(item, str):
            entry = {"url": item, "title": ""}
        elif isinstance(item, dict):
            entry = {"url": str(item.get("url") or ""), "title": str(item.get("title") or "")}
        else:
            continue
        u = entry["url"]
        if not u or u in qseen or skip_checked(u):
            continue
        qseen.add(u)
        norm.append(entry)
    # 新发现的候选插到队首，旧队列排在后面继续消化
    fresh = []
    for u, t in cands.items():
        if not u or u in qseen or skip_checked(u):
            continue
        qseen.add(u)
        fresh.append({"url": u, "title": t or ""})
    queue[:] = fresh + norm

    limit = 10 ** 9 if full else int(limit or rp.get("max_threads_per_scan", 16) or 16)
    if on_progress is not None and queue:
        try:
            on_progress("检查候选 0/%d" % min(len(queue), limit))
        except Exception:
            pass
    tried = 0
    while queue and tried < limit:
        if late():
            res["timed_out"] = True
            break
        cand = queue[0]
        url = cand["url"]
        if skip_checked(url):
            queue.pop(0)
            continue
        queue.pop(0)
        tried += 1
        res["scanned"] += 1
        if on_progress is not None and (res["scanned"] == 1 or res["scanned"] % 10 == 0):
            try:
                on_progress("检查候选 %d/%d · 领到 %d 个" % (
                    res["scanned"], res["scanned"] + len(queue), len(res["claimed"])))
            except Exception:
                pass
        try:
            st, html = client.get(url)
            if is_waf(st, html):
                raise WafBlocked()
            if st != 200:
                # 页面暂时打不开不算已检查，放回队尾下次再试
                queue.append(cand)
                continue
            forms = find_bonus_forms(html)
            claim_page = url
            if not forms and full:
                # 全量模式：首页没有表单时补查主题末页（2 页及以上），
                # 红包发在回复楼里的帖子也能捡到。
                last_url = thread_last_page_url(url, html)
                if last_url:
                    st2, html2 = client.get(last_url)
                    if is_waf(st2, html2):
                        raise WafBlocked()
                    if st2 == 200:
                        forms2 = find_bonus_forms(html2)
                        if forms2:
                            forms = forms2
                            claim_page = last_url
                            html = html2
            title = _thread_title(html) or cand.get("title") or url
            if not forms:
                # 正常打开、确实没有可领表单，才记进「已检查」避免重复翻
                checked[url] = now
                continue
            aborted = False
            for claim in forms:
                if late():
                    res["timed_out"] = True
                    queue.insert(0, cand)
                    aborted = True
                    break
                try:
                    ok, amt = claim_red_packet(client, claim, claim_page, random.choice(msgs))
                except WafBlocked:
                    raise
                except Exception as e:  # noqa
                    # 网络异常 / 超时等没有完成提交，不标记已检查，下轮重试
                    res.setdefault("errors", []).append(str(e))
                    queue.insert(0, cand)
                    aborted = True
                    break
                if ok:
                    item = {"url": claim_page, "title": title, "amount": amt}
                    res["claimed"].append(item)
                    res["earned"] = round(res["earned"] + amt, 2)
                    state.setdefault("red_claimed", []).append(
                        {"ts": int(time.time()), "url": claim_page, "title": title, "amount": amt})
                    state["red_claimed"] = state["red_claimed"][-claimed_keep:]
                    if on_msg:
                        on_msg(f"领到 {amt:,.2f} 金粒 · {title[:18]}")
                else:
                    res["skipped"] += 1
            if aborted:
                if res.get("timed_out"):
                    break
                continue
            # 所有表单都提交并拿到页面（领到 / 已领完都算检查过）
            checked[url] = now
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            res.setdefault("errors", []).append(str(e))
            queue.append(cand)
    res["queued"] = len(queue)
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

    # 判断是否成功：错误响应里也会把刚提交的原文回显在 textarea 里，
    # 所以不能只看「msg 在页面里」。先找错误块，再要求页面里有已发布帖子
    # 的结构（<article class="message..."> 或 XenForo 的 message--sent 标记）。
    err = ""
    em = re.search(r'blockMessage--error[^>]*>(.*?)</div>', html, re.S)
    if em:
        err = _unescape_text(em.group(1))
    posted_marker = bool(re.search(r'<article\b[^>]*class="[^"]*message[^"]*"', html, re.I)
                         or "message--sent" in html
                         or "data-content=\"message\"" in html)
    ok = (not err) and (msg[:10] in html) and posted_marker
    if ok:
        dates.append(today)
        state["water_last"] = time.time()
        used.append(msg)
        state["water_used"] = used[-used_keep:]
    elif not err:
        err = "提交后没看到已发布的回复，可能被审核 / 表单字段变了"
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
    """把秒数格式化为简短时长文本：优先显示小时与分钟，其次分钟，最后秒。"""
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
    """判断在线心跳是否到期：开启、处于在线窗口且已到 state.online_next 时返回 True。"""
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
    """每日流程：开场自动任务（VIP 续费）→ 签到 → 红包 → 水楼 → 存银行 → 商店/转账 → 在线心跳。

    「开场自动任务」只在配置里明确打开时才动：
      vip.auto_renew       到期前自动续 VIP（会花金粒，默认关）
      transfer.auto_enabled 自动转账（会花金粒，默认关；在签到后、存银行前检查）
      shop.enabled + auto_bump/auto_highlight 自动顶贴/高亮（默认关，在存银行后检查）
    全部包在 try 里：自动任务出错不会挡住签到、红包这些主流程。
    """
    emit = emit or (lambda s: None)
    rep = {
        "username": None, "signed": False, "sign_earned": 0.0,
        "red_earned": 0.0, "red_claimed": [], "red_scanned": 0,
        "red_timed_out": False, "red_elapsed": 0.0,
        "water": None, "deposited": 0.0, "deposit_after": None,
        "rate": None, "wallet_after": None, "online": None,
        "vip": None, "transfer": None, "shop": None,
        "date": time.strftime("%Y-%m-%d"), "ts": int(time.time()),
    }
    client = MineBBS(cfg)
    html, snap = fetch_home(client)
    rep["username"] = snap.get("username")

    # 开场：VIP 到期前自动续费（在存银行之前判断，避免钱包被清空后不够续）
    if (cfg.get("vip") or {}).get("auto_renew", False):
        try:
            vr = maybe_auto_renew_vip(client, cfg, state, wallet=snap.get("wallet"), on_msg=emit)
            rep["vip"] = vr
            if vr.get("renewed"):
                html, snap = fetch_home(client)
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            emit("VIP 自动续费出错：%s" % str(e)[:60])

    sign_reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
    if snap.get("signed"):
        emit("今日已签到")
    else:
        did, snap = do_signin(client, html, snap)
        rep["signed"] = bool(did)
        rep["sign_earned"] = sign_reward if did else 0.0
        emit(f"签到成功 +{sign_reward:g} 金粒" if did else "今日已签到")
    state["last_signin_date"] = rep["date"]
    state["last_signin_ts"] = int(time.time())
    state["next_signin_check"] = next_signin_check_ts(cfg)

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

    # 自动转账放在存银行之前：钱包里的闲钱还在，转完再按保留零钱结算
    if (cfg.get("transfer") or {}).get("auto_enabled", False):
        try:
            tr = maybe_auto_transfer(client, cfg, state, on_msg=emit)
            rep["transfer"] = tr
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            emit("自动转账出错：%s" % str(e)[:60])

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

    # 工具商店自动顶贴 / 高亮（默认关；关了不会发任何购买请求）
    if (cfg.get("shop") or {}).get("enabled", False) and (
            (cfg.get("shop") or {}).get("auto_bump") or (cfg.get("shop") or {}).get("auto_highlight")):
        try:
            sr = maybe_auto_shop(client, cfg, state, on_msg=emit)
            rep["shop"] = sr
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            emit("工具商店自动任务出错：%s" % str(e)[:60])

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
        "vip_renewed": bool(rep.get("vip") and rep["vip"].get("renewed")),
        "transferred": bool(rep.get("transfer") and rep["transfer"].get("ok")),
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
    """生成巡检转圈提示，显示单轮时间上限；配置为 0 时返回「不限时」。"""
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
    """打印成功回执：TTY 下播放 · → • → ✓ 小动画，随后输出绿色 ✓ 标题与说明。"""
    if sys.stdout.isatty():
        for ch in ("·", "•", "✓"):
            sys.stdout.write("\r\033[2K  " + fg(ch, GREEN) + " " + text + ("  " + dim(detail) if detail else ""))
            sys.stdout.flush()
            time.sleep(0.06)
        sys.stdout.write("\n")
    else:
        say(f"  ✓ {text} {detail}".rstrip())


def step_fail(text, detail=""):
    """打印一行红色 ✘ 失败回执，第二行可选显示补充说明。"""
    _clear_line()
    say("  " + fg("✘", RED) + " " + text + ("  " + dim(detail) if detail else ""))


def screen_clear():
    """清空可见屏幕与回滚缓冲区（ESC[3J ESC[2J ESC[H）并立即刷新输出。"""
    sys.stdout.write("\033[3J\033[2J\033[H")
    sys.stdout.flush()


def fmt_money(v):
    """格式化金额：千分位、两位小数；None 或无法转换的值显示「—」。"""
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
    """返回文本文件最后 n 行；文件不存在、为空或读取失败时返回空列表。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return [x.rstrip("\n") for x in f.readlines()[-n:]]
    except Exception:
        return []


def onoff(b):
    """把布尔值格式化为带颜色的「开 / 关」文本，用于状态卡与设置页。"""
    return fg("开", GREEN) if b else fg("关", RED)


# ---------------------------------------------------------------------------
# 键盘输入
# ---------------------------------------------------------------------------

_WIN_SCAN_KEYS = {
    "H": "up", "P": "down", "K": "left", "M": "right",
    "G": "home", "O": "end", "I": "pgup", "Q": "pgdn",
}


def _map_windows_scan_key(ch):
    """映射 Windows msvcrt 方向键第二字节（\x00/\xe0 之后那个字符）。"""
    return _WIN_SCAN_KEYS.get(str(ch or ""), "")


def _map_csi_key(params, final):
    """把 CSI / SS3 转义序列的（参数, 结束字符）映射成按键名。"""
    params = str(params or "")
    final = str(final or "")
    if final == "A":
        return "up"
    if final == "B":
        return "down"
    if final == "C":
        return "right"
    if final == "D":
        return "left"
    if final in ("H", "h"):
        return "home"
    if final in ("F", "f"):
        return "end"
    if final == "~":
        first = params.split(";")[0]
        return {
            "1": "home", "7": "home", "4": "end", "8": "end",
            "2": "insert", "3": "delete", "5": "pgup", "6": "pgdn",
        }.get(first, "")
    if final == "Z":
        return "backtab"
    return ""


# 当前交互界面的终端 raw 模式状态：(fd, 进入 raw 前的 termios 属性)。
# 交互循环全程保持 raw，避免刷新 / 网络请求期间用户按键被终端回显成方向键转义字符。
_RAW_STATE = None


def _term_raw_enter():
    """进入终端 raw 模式；已进入或不是 POSIX TTY 时返回 False。"""
    global _RAW_STATE
    if os.name == "nt" or not sys.stdin.isatty():
        return False
    if _RAW_STATE is not None:
        return False
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setraw(fd, when=termios.TCSADRAIN)
    # 输入侧用 raw（关闭回显、逐键读取），输出侧保留原来的 oflag（OPOST/ONLCR），
    # 这样整个交互期间 say() / draw_frame() 的 \n 仍会被终端转成 \r\n，
    # 满宽行和普通输出都不会出现阶梯错位或多余折行。
    new = termios.tcgetattr(fd)
    new[1] = old[1]
    termios.tcsetattr(fd, termios.TCSADRAIN, new)
    _RAW_STATE = (fd, old)
    return True


def _term_raw_exit():
    """恢复 raw 模式前的终端属性；当前未处于 raw 模式时什么都不做。"""
    global _RAW_STATE
    if _RAW_STATE is None:
        return
    fd, old = _RAW_STATE
    _RAW_STATE = None
    try:
        import termios
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except Exception:
        pass


class raw_terminal:
    """交互循环的终端 raw 模式上下文。

    进入时关闭行缓冲、回显与信号字符处理，退出时恢复原属性。嵌套进入时只有
    最外层负责恢复，内层的 action_overview() 可以直接复用主循环的 raw 状态。
    """

    def __init__(self):
        self._entered = False

    def __enter__(self):
        self._entered = _term_raw_enter()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._entered:
            _term_raw_exit()
        return False


def read_line(prompt=""):
    """交互界面里读一行输入，读取期间临时恢复行缓冲与回显。

    调用 builtins.input，因此测试中 mock.patch("builtins.input") 仍然生效。
    如果调用前处于 raw_terminal 中，读完后重新进入 raw；读取被 Ctrl+C 打断时
    也会恢复 raw，异常继续向上抛给调用方。
    """
    resume = _RAW_STATE is not None
    if resume:
        _term_raw_exit()
    try:
        return input(prompt)
    finally:
        if resume:
            _term_raw_enter()


def read_key(timeout=None):
    """读一个键：up/down/left/right/home/end/pgup/pgdn/insert/delete/enter/esc/字符。

    支持：
    - 标准 CSI 方向键：ESC [ A/B/C/D，以及带修饰参数（ESC [ 1;5 C/D）
    - 应用模式 SS3 方向键：ESC O A/B/C/D/H/F（Termux / 部分终端会发）
    - Home/End/PageUp/PageDown 的常见 CSI 序列（ESC [ H/F/1~/4~/5~/6~）
    - UTF-8 输入字符（按完整多字节读取）
    POSIX 下如果外层已经用 raw_terminal 进入原始终端模式，本次读取不改变终端
    属性；单独调用时临时进入 raw，返回后恢复。ESC 后等待 0.45 秒再判定为单独
    的 Esc，慢速手机终端分段发送方向键时也能拼回完整序列；未知转义序列一次读
    完，不残留到下一次读取。timeout 秒没按返回 None。
    """
    if os.name == "nt":
        import msvcrt
        t0 = time.time()
        while True:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    ch2 = msvcrt.getwch()
                    return _map_windows_scan_key(ch2)
                if ch in ("\r", "\n"):
                    return "enter"
                if ch == "\x1b":
                    return "esc"
                if ch == "\x03":
                    raise KeyboardInterrupt
                return ch.lower()
            if timeout is not None and time.time() - t0 > timeout:
                return None
            time.sleep(0.02)

    fd = sys.stdin.fileno()
    seq_wait = 0.45
    new_raw = _term_raw_enter()

    def _rd(seconds):
        """在 seconds 秒内读 1 个字节；超时返回 None，EOF 返回 b""。"""
        try:
            r, _, _ = select.select([fd], [], [], seconds)
        except (OSError, ValueError):
            return None
        if not r:
            return None
        try:
            return os.read(fd, 1)
        except OSError:
            return b""

    try:
        # _term_raw_enter 使用 TCSADRAIN：不丢弃上一次 read_key 返回后、下一次
        # 调用前已经按下的按键（连按方向键时保持顺序读取）。
        if timeout is not None:
            first = _rd(timeout)
            if first is None:
                return None
        else:
            first = None
            while first is None:
                first = _rd(1.0)
        if first == b"":
            # 管道 / 终端被关掉时 EOF：当成 esc，让各菜单安全退出当前页
            return "esc"
        if first == b"\x1b":
            second = _rd(seq_wait)
            if second in (None, b""):
                return "esc"
            if second == b"[":
                params = b""
                while len(params) <= 32:
                    c = _rd(seq_wait)
                    if c in (None, b""):
                        return ""
                    code = c[0] if isinstance(c, bytes) else ord(c)
                    if 0x40 <= code <= 0x7e:
                        return _map_csi_key(params.decode("ascii", "ignore"),
                                            chr(code))
                    params += c if isinstance(c, bytes) else c.encode("ascii", "ignore")
                return ""
            if second == b"O":
                c = _rd(seq_wait)
                if c in (None, b""):
                    return ""
                final = c.decode("ascii", "ignore")
                return _map_csi_key("", final if final in "ABCDHFabcdhf" else "")
            # Alt+字符或未知 ESC 组合：消费掉后续字节后按 Esc 处理
            return "esc"
        if first in (b"\r", b"\n"):
            return "enter"
        if first == b"\t":
            return "tab"
        if first == b"\x03":
            raise KeyboardInterrupt
        # UTF-8 多字节字符：把后续字节读完再解码，避免残留半个字符
        code0 = first[0]
        need = 0
        if 0xc0 <= code0 < 0xe0:
            need = 1
        elif 0xe0 <= code0 < 0xf0:
            need = 2
        elif 0xf0 <= code0 < 0xf8:
            need = 3
        if need:
            buf = bytearray(first)
            for _ in range(need):
                nxt = _rd(0.05)
                if not nxt:
                    return ""
                buf.extend(nxt)
            return bytes(buf).decode("utf-8", "ignore").lower()
        return first.decode("utf-8", "ignore").lower()
    finally:
        if new_raw:
            _term_raw_exit()


# ---------------------------------------------------------------------------
# 交互面板
# ---------------------------------------------------------------------------

MENU = [
    ("一键执行", "签到·红包·存钱"),
    ("红包巡检", "搜帖领红包"),
    ("水楼回帖", "官方水楼一帖"),
    ("账户中心", "资产·账本·VIP·社区"),
    ("全自动守护", "开关·日志"),
    ("在线挂机", "挂着刷在线时长"),
    ("更新 Cookie", "换新 cookie"),
    ("偏好设置", "改参数"),
    ("退出", ""),
]



def ask_yn(prompt, default=True):
    """命令行 y/n 询问：回车取 default，Ctrl+C 也返回 default。"""
    try:
        ans = read_line(f"  {prompt} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except Exception:
        return default
    if not ans:
        return default
    return ans in ("y", "yes", "是", "好", "1", "true")


def _clipboard_commands():
    """按当前平台返回可用的剪贴板读取命令列表（只探测，不执行）。

    Windows 用 PowerShell 的 Get-Clipboard；macOS 用 pbpaste；Linux 按
    Termux → Wayland（wl-paste）→ X11（xclip / xsel）顺序尝试。
    """
    cmds = []
    if os.name == "nt":
        for name in ("powershell", "pwsh"):
            exe = shutil.which(name)
            if exe:
                cmds.append([exe, "-NoProfile", "-Command",
                             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"])
                break
        return cmds
    if sys.platform == "darwin":
        exe = shutil.which("pbpaste")
        if exe:
            cmds.append([exe])
        return cmds
    exe = shutil.which("termux-clipboard-get")
    if exe:
        cmds.append([exe])
    wayland = os.environ.get("WAYLAND_DISPLAY") or \
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    if wayland:
        exe = shutil.which("wl-paste")
        if exe:
            cmds.append([exe, "--no-newline"])
    for name, args in (("xclip", ["-selection", "clipboard", "-o"]),
                       ("xsel", ["--clipboard", "--output"])):
        exe = shutil.which(name)
        if exe:
            cmds.append([exe] + args)
    return cmds


def read_clipboard():
    """读取系统剪贴板文本；没有可用工具或读取失败时返回空串。

    支持 Windows、macOS、Linux（Wayland / X11）与 Termux。结果最多保留
    20000 个字符，避免误把大段内容当成 Cookie。
    """
    for cmd in _clipboard_commands():
        try:
            out = subprocess.check_output(cmd, timeout=3, stderr=subprocess.DEVNULL)
            text = out.decode("utf-8", "replace").strip()
            if text:
                return text[:20000]
        except Exception:
            continue
    return ""


def _cookie_names_summary(pairs):
    """给界面显示的 Cookie 字段摘要（只列字段名和个数）。"""
    return "已解析 %d 项：%s" % (len(pairs), ", ".join(sorted(pairs.keys())[:6]))


def first_run_wizard(app):
    """首次运行向导：读取 Cookie、验证登录、询问基础偏好并保存配置。

    参数：
        app: App 实例；使用并更新其 cfg / client / snap / err。
    流程：
        1. 展示 Cookie 获取说明，读取输入；空输入时从系统剪贴板兜底；
        2. 校验并合并 Cookie，用临时配置请求首页验证登录；
        3. 验证通过后保存 Cookie，并询问自动存银行、保留零钱、水楼回帖、
           红包巡检、每日任务时间窗口与是否启动守护进程；
        4. 所有修改都落在含新 Cookie 的配置副本上并写盘。
    返回：
        bool：配置保存成功并可以进入主面板返回 True；用户中断、Cookie 缺失、
        格式错误、WAF 拦截、登录失效或网络异常返回 False。
    """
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
    say("  " + dim("把 Cookie 整串贴进来，回车确认；贴完看不见或只看到空行也没关系，"))
    say("  " + dim("后面会显示解析出的字段。直接回车读剪贴板（Termux 需 termux-api）。"))
    try:
        raw = read_line("  Cookie ❯ ").strip()
    except (Exception, KeyboardInterrupt):
        return False
    if not raw:
        raw = read_clipboard()
        if raw:
            say("  " + dim("已从剪贴板读取 %d 个字符" % len(raw)))
    if not raw:
        return False
    pairs = App.parse_cookie_string(raw)
    if pairs:
        say("  " + dim(_cookie_names_summary(pairs)))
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
    # 旧版这里继续改的是保存前的 cfg，最后 save_config(cfg) 会把新 Cookie 写丢。
    # 统一改成在 trial（含新 Cookie）上改设置并落盘。
    cfg = trial
    save_config(cfg)
    say()
    step_ok("登录成功", snap.get("username") or "")
    say()
    say("  接下来几个小问题，直接回车就是默认值：")
    bk = cfg.setdefault("bank", {})
    bk["auto_deposit"] = ask_yn("1) 钱包零钱自动存银行？", True)
    try:
        ans = read_line("  2) 存银行时钱包留多少零钱？[0] ").strip()
        if ans:
            bk["deposit_reserve"] = max(0.0, float(ans))
    except Exception:
        pass
    cfg.setdefault("water_reply", {})["enabled"] = ask_yn("3) 去官方水楼回帖（每天≤1帖）？", True)
    cfg.setdefault("red_packet", {})["enabled"] = ask_yn("4) 自动巡检并领取帖子红包？", True)
    try:
        ans = read_line("  5) 每日时段 07:30 11:30（回车默认）: ").strip()
        parts = ans.replace("-", " ").replace("~", " ").split()
        if len(parts) == 2:
            hs = normalize_hhmm(parts[0])
            he = normalize_hhmm(parts[1])
            if hs and he and hs != he:
                cfg.setdefault("daemon", {})["window_start"] = hs
                cfg["daemon"]["window_end"] = he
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
    """交互面板：主菜单、账户中心与各子页面的状态容器和事件循环。

    职责划分：
        bootstrap()        首次连接：拉首页 / 银行 / 资料 / VIP，执行启动自动任务；
        refresh_quietly()  空闲时的静默刷新，失败只更新 self.err，不清屏；
        draw()             主菜单整帧绘制，按终端行数在完整双卡与紧凑卡间切换；
        action_*()         9 个菜单项对应的交互流程；
        action_overview()  6 分页账户中心（总览 / 账本 / VIP / 社区 / 排行 / 商店）；
        loop()             读键、切换菜单、触发动作与定时刷新。
    状态字段：
        cfg / state        当前配置与运行状态；
        client             已连接的 MineBBS 会话；
        snap / bank        首页快照与银行页解析结果；
        profile / vip      个人主页资料与 VIP 解析结果；
        community          社区动态缓存（按需懒加载）；
        err                连接错误类别（no_cookie / waf / login / error:...）；
        notice             启动自动任务留下的提示文本；
        last_live          最近一次成功拉取数据的时刻，用于静默刷新计时。
    说明：
        面板内所有写操作在提交前都有确认步骤；读取型页面缓存到切换或刷新为止，
        每次修改配置后由对应 action 重新读取，避免使用过期配置。
    """

    def __init__(self):
        """加载配置和状态；client / snap / bank / profile / vip / err 等连上后再填。"""
        self.cfg = load_config()
        self.state = load_state()
        self.client = None
        self.snap = None
        self.bank = None
        self.profile = {}
        self.vip = None               # parse_vip() 的结果（账户中心 / VIP 页共用）
        self.community = None         # 提醒 / 私信 / 我的资源（社区页懒加载）
        self.last_live = 0.0
        self.err = None
        self.notice = ""              # 启动时自动任务留下的提示（如 VIP 自动续费成功）
        self._vip_auto_done = False   # 本次运行是否已经检查过启动自动续费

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
        """面板加载 / 静默刷新时一并把钱包闲钱存银行（开启 auto_deposit 且金额达到 1 金粒才执行）。"""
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

    def _fetch_vip(self):
        """读一次 VIP 状态到 self.vip；WAF 上抛，其他失败保留旧值。"""
        vc = self.cfg.get("vip") or {}
        try:
            st, html = self.client.get(str(vc.get("upgrades_path") or "/account/upgrades"))
            if is_waf(st, html):
                raise WafBlocked()
            if st == 200:
                self.vip = parse_vip(html)
        except WafBlocked:
            raise
        except Exception:
            pass
        return self.vip

    def _auto_vip_on_start(self, wallet=None):
        """「开始的时候」检查一次 VIP 自动续费：只当天一次、默认关闭、余额不够不动。

        bootstrap 会调用；返回 maybe_auto_renew_vip 的结果（没开 / 已检查过返回 None）。
        """
        if getattr(self, "_vip_auto_done", False):
            return None
        self._vip_auto_done = True
        vc = self.cfg.get("vip") or {}
        if not vc.get("auto_renew", False):
            return None
        self.state = load_state()
        vr = None
        try:
            vr = maybe_auto_renew_vip(self.client, self.cfg, self.state, wallet=wallet, on_msg=None)
            if vr.get("renewed"):
                self.notice = "VIP 自动续费成功：" + str(vr.get("reason") or "")
            elif vr.get("reason") and not vr.get("skipped"):
                self.notice = "VIP 自动续费未完成：" + str(vr.get("reason") or "")
            save_state(self.state)
        except WafBlocked:
            raise
        except Exception:
            pass
        return vr

    def _reload_after_vip(self):
        """VIP 续费成功后同步首页 / 银行缓存，让面板余额立刻更新。"""
        html, snap = fetch_home(self.client)
        self.snap = snap
        st, bh = self.client.get(bank_page_path(self.cfg))
        if st == 200 and not is_waf(st, bh):
            self.bank = parse_bank(bh)

    def bootstrap(self):
        """连一次 MineBBS：首页 → 银行 → 启动自动任务（VIP 续费）→ 存闲钱 → VIP 状态 → 资料。"""
        screen_clear()
        say()
        say("  " + gradient("✦ MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
        say()
        if not self.cfg.get("cookies"):
            self.err = "no_cookie"
            return
        try:
            self.client = MineBBS(self.cfg)
            self.state = load_state()
            html, snap = spin("正在连接 MineBBS …", lambda: fetch_home(self.client))
            self.snap = snap
            self.err = None
            bank_ok = False
            try:
                st, bh = self.client.get(bank_page_path(self.cfg))
                if not is_waf(st, bh) and st == 200:
                    self.bank = parse_bank(bh)
                    bank_ok = True
            except WafBlocked:
                raise
            except Exception:
                pass
            # 启动时的自动续费要先于「闲钱存银行」：不然钱包被清空就不够续费了
            wallet_now = (self.bank or {}).get("wallet") if bank_ok else snap.get("wallet")
            try:
                vr = self._auto_vip_on_start(wallet=wallet_now if wallet_now is not None else snap.get("wallet"))
                if vr and vr.get("renewed"):
                    self._reload_after_vip()
                    bank_ok = True
            except WafBlocked:
                raise
            except Exception:
                pass
            if bank_ok:
                try:
                    self._auto_sweep_bank()
                except WafBlocked:
                    raise
                except Exception:
                    pass
            try:
                self._fetch_vip()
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
        """主菜单空闲时的静默刷新：重新拉首页 / 银行 / 个人资料 / VIP，失败只记原因不清屏。"""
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
            try:
                self._fetch_vip()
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
            """按状态卡可用宽度截断文本；n 指定时使用 n 列。"""
            return clip(str(text), n or maxw)

        def row(left, right, color=MINT):
            """拼一行「标签 · 值」，标签限宽 12 列，右侧按剩余列宽截断。"""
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
            unread = []
            if s.get("alerts_unread"):
                unread.append("提醒%d" % s["alerts_unread"])
            if s.get("pm_unread"):
                unread.append("私信%d" % s["pm_unread"])
            if unread:
                bits.append(" ".join(unread))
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
            vip = getattr(self, "vip", None)
            vip_txt = ""
            if vip and vip.get("expires_ts") is not None:
                vip_txt = (" · VIP剩%d天" % vip.get("days_left", 0)) if vip.get("active") else " · VIP已到期"
            cl.append(row("状态", on_txt + " · " + ("守护运行中" if ds["running"] else "守护未启动") + vip_txt,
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
        # 钻石 / 紫水晶（首页货币菜单优先，读不到用个人主页字段兜底）
        dia = s.get("diamonds")
        cry = s.get("crystals")
        if dia is None and p.get("diamonds"):
            dia = p.get("diamonds")
        if cry is None and p.get("crystals"):
            cry = p.get("crystals")
        if dia is not None or cry is not None:
            others = "钻石 %s · 紫水晶 %s" % (
                fmt_money(dia) if isinstance(dia, (int, float)) else (dia or "—"),
                fmt_money(cry) if isinstance(cry, (int, float)) else (cry or "—"))
            main.append(row("其他货币", others, BLUE))
        vip = getattr(self, "vip", None)
        if vip:
            if vip.get("active"):
                vtxt = "● 有效"
                if vip.get("days_left") is not None:
                    vtxt += " · 剩 %d 天" % vip["days_left"]
                if vip.get("expires_text"):
                    vtxt += " · 至 " + short_time(vip["expires_text"])
            elif vip.get("expires_ts"):
                vtxt = "○ 已到期 · " + short_time(vip.get("expires_text") or "")
            else:
                vtxt = "○ 未开通"
            rem = vip_reminder(vip, self.cfg)
            if rem and vip.get("active"):
                main.append(row("VIP", vtxt, GOLD))
                main.append(fg(cut("        " + rem), AMBER))
            else:
                main.append(row("VIP", vtxt, GREEN if vip.get("active") else DIMC))
        unread = []
        if s.get("alerts_unread") is not None:
            unread.append("提醒 %d" % s["alerts_unread"])
        if s.get("pm_unread") is not None:
            unread.append("私信 %d" % s["pm_unread"])
        if unread:
            hot = bool(s.get("alerts_unread") or s.get("pm_unread"))
            main.append(row("未读", " · ".join(unread), GOLD if hot else DIMC))
        if getattr(self, "notice", ""):
            main.append(fg(cut("提示 · " + self.notice), GREEN))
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
            """组装主菜单帧文本；compact 为紧凑单卡，极矮终端再去掉空行。"""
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
            """统计帧内所有字符串按换行拆分后的总行数。"""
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
            # 开头先处理花钱的自动任务（默认关）：VIP 自动续费、自动转账。
            try:
                vr = self._auto_vip_on_start(wallet=snap.get("wallet"))
                if vr and vr.get("renewed"):
                    step_ok("VIP 自动续费成功", str(vr.get("reason") or "")[:28])
                    self._reload_after_vip()
                    html, snap = fetch_home(self.client)
                    self.snap = snap
                elif vr and vr.get("reason") and not vr.get("skipped"):
                    step_ok("VIP 自动续费未完成", str(vr.get("reason") or "")[:28])
            except WafBlocked:
                raise
            except Exception:
                pass
            if (self.cfg.get("transfer") or {}).get("auto_enabled", False):
                try:
                    tr = spin("自动转账 …", lambda: maybe_auto_transfer(
                        self.client, self.cfg, self.state, wallet=self.snap.get("wallet")))
                    if tr.get("ok"):
                        step_ok("自动转账成功", "给 %s 转 %s 金粒" % (tr.get("to", ""), tr.get("amount", "")))
                        html, snap = fetch_home(self.client)
                        self.snap = snap
                    elif tr.get("reason") and "未开启" not in str(tr.get("reason")):
                        step_ok("自动转账跳过", str(tr.get("reason") or "")[:28])
                    save_state(self.state)
                except WafBlocked:
                    raise
                except Exception:
                    pass
            shop_cfg = self.cfg.get("shop") or {}
            if shop_cfg.get("enabled", False) and (shop_cfg.get("auto_bump") or shop_cfg.get("auto_highlight")):
                try:
                    sr = spin("自动顶贴 / 高亮 …", lambda: maybe_auto_shop(
                        self.client, self.cfg, self.state))
                    done = int(sr.get("bumped", 0) or 0) + int(sr.get("highlighted", 0) or 0)
                    if done:
                        step_ok("自动顶贴 / 高亮", "完成 %d 项" % done)
                        html, snap = fetch_home(self.client)
                        self.snap = snap
                    elif sr.get("reasons"):
                        step_ok("自动顶贴 / 高亮跳过", str(sr["reasons"][0] or "")[:28])
                    save_state(self.state)
                except WafBlocked:
                    raise
                except Exception:
                    pass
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
        """打印「今日汇总」盒子：汇总签到、红包、水楼与银行操作结果。"""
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
        say(hbox(f"今日汇总 · {time.strftime('%m 月 %d 日')}", lines))

    # ---- 动作：红包巡检 --------------------------------------------------
    def action_scan(self):
        """菜单 02：执行一轮红包巡检，展示翻帖 / 领取 / 用时回执，并同步钱包与巡检时间。"""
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
        """菜单 03：向官方水楼提交一条回帖，输出成功、跳过或失败原因。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 水楼回帖", GOLD, MINT))
        say()
        say(hbox("说明", [
            "官方水楼，版规允许灌水的地方。",
            "一天最多一帖，随机挑一句日常话。",
            "提交前按页面读取时间与打字延迟执行。",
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
        """菜单 04：账户中心（6 个分页的完整动态看板）。

        分页：1 总览 / 2 账本 / 3 VIP / 4 社区 / 5 排行 / 6 商店。
        键位：← → / h l / Tab / PgUp PgDn / Home End 切页，其他分页也可用
             1-6 切页；↑ ↓ 选择条目并自动滚动（排行页滑动查看当前榜完整
             排名，VIP 多套餐页换套餐）；r 刷新当前页；m 在排行页查询我的
             排名；排行页数字 1-9 进入选榜待选，回车按缓存换榜并加载该榜
             完整排名，无待选时回车返回主菜单；
             总览页 d 立刻存银行、w 从银行取款；
             账本页 c 导出 CSV；VIP 页 v 开关自动续费、n 立刻尝试续费；
             商店页 b 买商品（必须二次确认）；q / Esc 返回主菜单。
        总览页按 ui.live_refresh_seconds 自动刷新，其他分页按需拉取并缓存。
        整个交互期间保持终端 raw 模式，刷新或等待网络时按键不会被回显。
        """
        with raw_terminal():
            return self._action_overview()

    def _action_overview(self):
        """账户中心实现；终端 raw 模式由 action_overview() 进入并在退出时恢复。"""
        screen_clear()
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "")
            self._pause()
            return
        W = ui_width()
        cols = term_cols()
        maxw = max(10, W - 4)
        ui_cfg = self.cfg.get("ui") or {}
        live_n = max(0, int(ui_cfg.get("live_refresh_seconds", 60) or 0))
        rank_keys = list((self.cfg.get("community") or {}).get("rank_keys") or ["brcb"])
        if not rank_keys:
            rank_keys = ["brcb"]
        TABS = [("overview", "总览"), ("ledger", "账本"), ("vip", "VIP"),
                ("community", "社区"), ("rank", "排行"), ("shop", "商店")]
        meta = {
            "tab": "overview", "loaded": set(), "err": "", "note": "",
            "tx": [], "rows": [], "ledger": None, "export_path": "",
            "rank": None, "rank_key": rank_keys[0], "shop": None, "inventory": None,
            "cart": None, "last_fetch": 0.0, "comm": None, "vip_plan": "",
            "shop_page": 0, "shop_detail": None,
            "scroll": {}, "cursor": {}, "sel_count": 0, "sel_lines": [],
            "rank_boards": None, "rank_cache": {}, "rank_pick": None,
            "rank_rows": {}, "rank_pos": 0,
        }

        # ---- 各分页的数据加载（不发动画，safe_load 负责包 try / spin） ----
        def _load_overview():
            """总览：首页 + 银行（自动结算闲钱）+ VIP + 资料 + 最近流水。

            主面板刚在 live_refresh_seconds 内拉过数据时，直接复用
            self.snap / self.bank / self.vip / self.profile，只补一次流水请求；
            进入账户中心或自动刷新间隔已到时才重新拉首页、银行、VIP 与资料。
            在分页按 r 或主循环按 r 会清空 self.last_live 强制全量刷新。
            """
            cli = self.client
            live_sec = max(0, int(ui_cfg.get("live_refresh_seconds", 60) or 0))
            age = time.time() - (self.last_live or 0)
            reuse = (bool(self.last_live) and live_sec > 0 and age < live_sec
                     and bool(self.snap)
                     and isinstance(self.bank, dict)
                     and self.bank.get("deposit") is not None
                     and isinstance(self.profile, dict))
            if not reuse:
                html, snap = fetch_home(cli)
                self.snap = snap
                try:
                    st, bh = cli.get(bank_page_path(self.cfg))
                    if st == 200 and not is_waf(st, bh):
                        nb = parse_bank(bh)
                        if nb.get("deposit") is not None:
                            self.bank = nb
                except WafBlocked:
                    raise
                except Exception:
                    pass
                try:
                    self._auto_sweep_bank()
                except WafBlocked:
                    raise
                except Exception:
                    pass
                try:
                    self._fetch_vip()
                except WafBlocked:
                    raise
                except Exception:
                    pass
                self.profile = fetch_profile(cli, self.cfg)
            try:
                meta["tx"] = get_transactions(cli, self.cfg)
            except WafBlocked:
                raise
            except Exception:
                meta["tx"] = []
            try:
                cli.sync_cookies()
            except Exception:
                pass
            self.last_live = time.time()

        def _load_ledger():
            """账本：翻 ledger.max_pages 页流水并汇总。"""
            rows = fetch_transactions(self.client, self.cfg)
            meta["rows"] = rows
            meta["ledger"] = summarize_ledger(rows, self.cfg)

        def _load_vip():
            """请求兑换页并刷新 self.vip；解析结果写入 meta 供 VIP 分页使用。"""
            vc = self.cfg.get("vip") or {}
            st, html = self.client.get(str(vc.get("upgrades_path") or "/account/upgrades"))
            if is_waf(st, html):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("兑换 VIP 页面返回 HTTP %s" % st)
            self.vip = parse_vip(html)

        def _load_community():
            """社区：提醒、私信、我的资源（一次三页，各自容错）。"""
            meta["comm"] = fetch_community(self.client, self.cfg)
            self.community = meta["comm"]

        def _load_rank_rows(key):
            """读取指定榜单的完整成员列表并写入 meta["rank_rows"]，返回该条缓存。

            每个榜单只请求一次 /members/?key=xxx；失败（非 WAF）时回退到
            榜单首页块的前 5 名，保证排行页仍能画出已有数据。结果含
            {"rows","has_next","pages_checked","error"}，rows 每项带 rank。
            """
            cache = meta.setdefault("rank_rows", {})
            if key in cache:
                return cache[key]
            boards = meta.get("rank_boards") or {}
            top = (boards.get(key) or {}).get("top") or []
            fallback = []
            for i, it in enumerate(top):
                fallback.append({"rank": int(it.get("rank") or i + 1), "uid": it.get("uid"),
                                 "name": it.get("name") or "—", "value": it.get("value") or ""})
            entry = {"rows": fallback, "has_next": False, "pages_checked": 0, "error": ""}
            try:
                data = fetch_rank_rows(self.client, self.cfg, key)
                if data.get("rows"):
                    entry.update(data)
            except WafBlocked:
                raise
            except Exception as e:  # noqa
                entry["error"] = str(e)[:60]
            cache[key] = entry
            return entry

        def _load_rank():
            """排行榜：首次拉榜单首页 + 当前榜完整成员列表，换榜读缓存。

            榜单首页块缓存在 meta["rank_boards"]，各榜完整排名缓存在
            meta["rank_rows"]（每榜首次进入多拉 1 次 /members/?key=xxx，之后
            切回不重复请求）。若当前账号出现在完整列表里，直接写入名次缓存；
            否则按 m 才顺序翻最多 community.rank_max_pages 页查排名。
            """
            uid = cookie_uid(self.cfg)
            key = meta["rank_key"]
            res = fetch_leaderboard(
                self.client, self.cfg, rank_key=key, uid=uid,
                boards=meta.get("rank_boards"), search_rank=False)
            meta["rank_boards"] = res.get("boards") or {}
            res["rank_key"] = key
            cache = meta.setdefault("rank_cache", {})
            cached = cache.get(key) or {}
            if cached.get("searched"):
                # 已手动查过：无论找到名次还是确认没进前 N 页，都沿用结果。
                res["my_rank"] = cached.get("my_rank")
                res["pages_checked"] = cached.get("pages_checked", 0)
                if res.get("my_rank"):
                    res["reason"] = ""
                else:
                    res["reason"] = cached.get("reason") or (
                        "翻了 %s 页没找到，可能未进前 N 名" % res.get("pages_checked", 0))
            elif res.get("my_rank"):
                cache[key] = {"searched": True, "my_rank": res["my_rank"],
                              "pages_checked": 0, "reason": ""}
            else:
                res["reason"] = "未进前 5（按 m 查我的排名）"
            rows_entry = _load_rank_rows(key)
            rows = rows_entry.get("rows") or []
            if uid and not res.get("my_rank"):
                for row in rows:
                    if int(row.get("uid") or 0) == int(uid):
                        res["my_rank"] = {"rank": int(row.get("rank") or 0),
                                          "name": row.get("name") or "",
                                          "value": row.get("value") or "",
                                          "key": key,
                                          "title": (meta.get("rank_boards", {}).get(key) or {}).get("title", key)}
                        res["reason"] = ""
                        cache[key] = {"searched": True, "my_rank": res["my_rank"],
                                      "pages_checked": 1, "reason": ""}
                        break
            try:
                pos = int(meta.get("rank_pos") or 0)
            except (TypeError, ValueError):
                pos = 0
            meta["rank_pos"] = max(0, min(pos, len(rows) - 1)) if rows else 0
            meta["rank"] = res

        def _load_shop():
            """商店分页数据：在售商品 + 背包 + 付款台购物车。

            商品列表是必需数据，失败直接向上抛；背包和付款台是附加信息，
            单项失败时保留空值 / None，不影响商店页其余内容显示。
            重新拉取商店数据时清掉已打开的商品详情，避免展示过期价格或库存。
            """
            st, html = self.client.get("/tool-shop/")
            if is_waf(st, html):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("工具商店返回 HTTP %s" % st)
            meta["shop"] = parse_shop_items(html)
            # 背包用于显示已购道具；读取失败时按空列表展示。
            inv = []
            try:
                st2, ih = self.client.get("/tool-shop/inventory/")
                if is_waf(st2, ih):
                    raise WafBlocked()
                if st2 == 200:
                    inv = parse_inventory(ih)
            except WafBlocked:
                raise
            except Exception:
                inv = []
            meta["inventory"] = inv
            # 付款台用于显示购物车件数与金额；读取失败时 meta["cart"] 为
            # None，商店页走“没有购物车提示”的分支。
            cart_data = None
            try:
                st3, ch = self.client.get("/tool-shop/checkout")
                if is_waf(st3, ch):
                    raise WafBlocked()
                if st3 == 200:
                    cart_data = parse_shop_checkout(ch)
            except WafBlocked:
                raise
            except Exception:
                cart_data = None
            meta["cart"] = cart_data
            meta["shop_detail"] = None

        LOADERS = {"overview": _load_overview, "ledger": _load_ledger, "vip": _load_vip,
                   "community": _load_community, "rank": _load_rank, "shop": _load_shop}
        LABELS = dict(TABS)

        def safe_load(tab, first=False):
            """加载一个分页；失败把原因写 meta['err']，WAF / 登录失效写到 self.err。"""
            def work():
                """调用当前分页的加载器，成功后记录已加载集合与拉取时间。"""
                LOADERS[tab]()
                meta["loaded"].add(tab)
                meta["last_fetch"] = time.time()

            try:
                if first:
                    spin("正在读取%s …" % LABELS.get(tab, tab), work)
                else:
                    work()
                meta["err"] = ""
                return True
            except WafBlocked:
                self.err = "waf"
                meta["err"] = "WAF 拦截，去更新 Cookie"
                return False
            except NotLoggedIn:
                self.err = "login"
                meta["err"] = "登录态失效，去更新 Cookie"
                return False
            except Exception as e:  # noqa
                meta["err"] = str(e)[:60]
                return False

        def exit_if_auth():
            """WAF / 登录失效时给提示并退回主菜单。返回 True 表示已退出。"""
            if self.err == "waf":
                step_fail("被 WAF 拦了", "更新 Cookie")
                self._pause()
                return True
            if self.err == "login":
                step_fail("登录态失效", "更新 Cookie")
                self._pause()
                return True
            return False

        if not safe_load("overview", first=True):
            if exit_if_auth():
                return
            self._pause()
            return

        # ---- 画面小组件 ----
        def cut(t, n=None):
            """把纯文本按显示列宽截断，超过宽度时以省略号结尾。"""
            return clip(str(t if t is not None else "—"), n or maxw)

        def kv(k, v, color=MINT):
            """生成「标签：值」一行文本，按 maxw 截断并保留标签颜色。"""
            l = clip(str(k), 8)
            return fg(l, color) + "  " + cut(v, max(4, maxw - dw(l) - 3))

        def line2(left, right, lcolor=None, rcolor=DIMC, lw=None):
            """把左右两段文本拼成一整行，右侧对齐，总显示宽度不超过 maxw。"""
            r = clip(str(right), max(4, maxw // 2))
            use = max(4, (lw or maxw) - dw(r) - 1)
            l = clip(str(left), use)
            padn = max(1, maxw - dw(l) - dw(r))
            lt = fg(l, lcolor) if lcolor else l
            rt = fg(r, rcolor) if rcolor else r
            return lt + " " * padn + rt

        def spark(vals, width=7):
            """把 7 个净额画成 ▁▂▃▄▅▆▇█ 迷你柱状图（带正负色）。"""
            blocks = "▁▂▃▄▅▆▇█"
            vals = [float(x or 0) for x in vals][-width:]
            if not vals:
                return ""
            mx = max(abs(x) for x in vals) or 1.0
            out = ""
            for x in vals:
                idx = min(7, int(round((abs(x) / mx) * (len(blocks) - 1))))
                ch = blocks[idx] if abs(x) > 0.0001 else "·"
                out += fg(ch, GREEN if x >= 0 else RED)
            return out

        # ---- 各分页的 sections：[{title, lines}] ----
        def sections_overview():
            """总览分页：账号资产、签到、在线时长与最近流水摘要。"""
            s = self.snap or {}
            b = self.bank or {}
            p = self.profile or {}
            v = getattr(self, "vip", None)
            uid = cookie_uid(self.cfg)
            acc = [kv("账号", (s.get("username") or "—") + (" · UID %d" % uid if uid else ""), MINT)]
            wallet, dep = s.get("wallet"), b.get("deposit")
            if dep is not None:
                acc.append(kv("资产", "钱包 %s · 银行 %s 金粒" % (fmt_money(wallet), fmt_money(dep)), GOLD))
                if isinstance(wallet, (int, float)):
                    acc.append(kv("总资产", "%s 金粒" % fmt_money(float(wallet) + float(dep)), GOLD))
                rate = b.get("rate") or 0
                if rate:
                    tail = ""
                    if b.get("last_interest"):
                        tail = " · 结息 " + short_time(b["last_interest"])
                    acc.append(kv("利息", "%s%% · +%.2f 金粒/天%s" % (rate, float(dep) * float(rate) / 100, tail), GOLD))
            else:
                acc.append(kv("钱包", "%s 金粒" % fmt_money(wallet), GOLD))
            dia = s.get("diamonds")
            cry = s.get("crystals")
            if dia is None and p.get("diamonds"):
                dia = p.get("diamonds")
            if cry is None and p.get("crystals"):
                cry = p.get("crystals")
            if dia is not None or cry is not None:
                acc.append(kv("货币", "钻石 %s · 紫水晶 %s" % (
                    fmt_money(dia) if isinstance(dia, (int, float)) else (dia or "—"),
                    fmt_money(cry) if isinstance(cry, (int, float)) else (cry or "—")), BLUE))
            sg = ("✓ 已签" if s.get("signed") else "○ 未签")
            if s.get("signed_count"):
                sg += " %s人" % s["signed_count"]
            if s.get("sign_count") is not None:
                mr = s.get("month_reward")
                mrt = fmt_money(mr).replace(".00", "") if isinstance(mr, (int, float)) else str(mr)
                sg += " · 本月%s次/%s" % (s["sign_count"], mrt)
            acc.append(kv("签到", sg, GREEN if s.get("signed") else GOLD))
            if v:
                if v.get("active"):
                    vt = "● 有效"
                    if v.get("days_left") is not None:
                        vt += " · %d天" % v["days_left"]
                    if v.get("expires_text"):
                        vt += " · 至 " + short_time(v["expires_text"])
                    acc.append(kv("VIP", vt, GREEN))
                elif v.get("expires_ts"):
                    acc.append(kv("VIP", "○ 已到期 · " + short_time(v.get("expires_text") or ""), GOLD))
                rem = vip_reminder(v, self.cfg)
                if rem:
                    acc.append(fg(cut("        " + rem), AMBER))
            un = []
            if s.get("alerts_unread") is not None:
                un.append("提醒 %d" % s["alerts_unread"])
            if s.get("pm_unread") is not None:
                un.append("私信 %d" % s["pm_unread"])
            if un:
                acc.append(kv("未读", " · ".join(un), GOLD if (s.get("alerts_unread") or s.get("pm_unread")) else DIMC))
            prof = []
            if p.get("online"):
                prof.append("在线 " + re.sub(r"\s+", "", str(p["online"])))
            if p.get("joined"):
                prof.append("注册 " + p["joined"])
            if prof:
                acc.append(kv("资料", " · ".join(prof), MINT))
            comm = []
            if p.get("messages"):
                comm.append("发帖 " + str(p["messages"]))
            if p.get("resources"):
                comm.append("资源 " + str(p["resources"]))
            if p.get("likes"):
                comm.append("获赞 " + str(p["likes"]))
            if comm:
                acc.append(kv("社区", " · ".join(comm), MINT))
            if getattr(self, "notice", ""):
                acc.append(fg(cut("提示 · " + self.notice), GREEN))

            ds = daemon_status()
            st = load_state()
            today = time.strftime("%Y-%m-%d")
            red_today = sum(float(x.get("amount", 0)) for x in st.get("red_claimed", [])
                            if time.strftime("%Y-%m-%d", time.localtime(_claim_ts(x))) == today)
            dyn = []
            on_cfg = self.cfg.get("online") or {}
            if not on_cfg.get("enabled", True):
                dyn.append(kv("在线", "○ 未开启", DIMC))
            elif online_window(self.cfg)["online"]:
                nxt = st.get("online_next")
                dyn.append(kv("在线", "● 挂机中" + (" · 下次 %s" % _fmt_clock(nxt) if nxt else ""), GREEN))
            else:
                win = online_window(self.cfg)
                dyn.append(kv("在线", "◌ 休息中 · %s 再上" % _fmt_clock(win.get("next_online")), DIMC))
            dyn.append(kv("守护", ("● 运行中 · pid %s" % ds["pid"]) if ds.get("running") else "○ 未运行",
                          GREEN if ds.get("running") else DIMC))
            dyn.append(kv("日程", "每日 %s · 巡检 %s" % (fmt_ts(ds.get("next_daily")), fmt_ts(ds.get("next_scan"))), MINT))
            if st.get("last_daily"):
                dyn.append(kv("上次每日", fmt_ts(st.get("last_daily")), DIMC))
            if ds.get("last_error"):
                dyn.append(kv("上次出错", str(ds["last_error"])[:36], RED))
            dyn.append(kv("今日红包", ("+%.2f 金粒" % red_today) if red_today else "0", GREEN if red_today else DIMC))
            stamp = time.strftime("%H:%M:%S", time.localtime(meta["last_fetch"] or time.time()))
            dyn.append(kv("最近更新", stamp + (" · 每 %ds 自动刷新" % live_n if live_n else " · r 刷新"), DIMC))
            secs = [("账户", acc), ("动态", dyn)]
            if meta["tx"]:
                tl = []
                for t in meta["tx"][:5]:
                    ev = clip(t.get("event") or "—", 8)
                    amt = float(t.get("amount") or 0)
                    atxt = clip("%+.2f" % amt, 8)
                    tl.append(pad(ev, 8) + " " + fg(pad(atxt, 8), GREEN if amt >= 0 else RED)
                              + " " + dim(short_time(t.get("time") or "")))
                secs.append(("最近金粒流水", tl))
            return secs

        def sections_ledger():
            """账本分页：汇总、近 7 日走势、按事件统计、资源销售与明细。"""
            led = meta["ledger"]
            rows = meta["rows"]
            if not led:
                return [("积分账本", [dim("还没拉取到流水")])]
            secs = []
            lk = self.cfg.get("ledger") or {}
            sum_lines = [
                kv("范围", "最近 %d 条流水 · 最多翻 %s 页" % (
                    led.get("count", 0), lk.get("max_pages", 3)), DIMC),
                kv("总收支", "收入 +%.2f · 支出 -%.2f" % (led["total_in"], led["total_out"]), MINT),
                kv("净增", "%+.2f 金粒" % led["net"], GREEN if led["net"] >= 0 else RED),
                kv("今日", "+%.2f / -%.2f" % (led["today_in"], led["today_out"]), GOLD),
                kv("本月", "+%.2f / -%.2f" % (led["month_in"], led["month_out"]), GOLD),
            ]
            nights = [d["net"] for d in led.get("recent7", [])]
            if nights:
                last_net = nights[-1]
                sum_lines.append("近7日 " + spark(nights) + "  今日 " + fg(
                    "%+.2f" % last_net, GREEN if last_net >= 0 else RED))
            if meta.get("export_path"):
                sum_lines.append(fg(cut("已导出 " + meta["export_path"]), GREEN))
            secs.append(("汇总", sum_lines))
            ev_lines = []
            for e in (led.get("by_event") or [])[:6]:
                nm = clip(e["event"], 8)
                val = clip("%+.2f" % e["total"], 10)
                ev_lines.append(fg(pad(nm, 8), MINT) + dim(" %d次 " % e["count"]) +
                                fg(pad(val, 10), GREEN if e["total"] >= 0 else RED))
            if not ev_lines:
                ev_lines = [dim("（没有流水）")]
            secs.append(("按事件汇总", ev_lines))
            sale_lines = []
            for so in (led.get("sales") or [])[:5]:
                right = "%d笔 +%.2f" % (so["count"], so["revenue"])
                sale_lines.append(line2(so["name"], right, MINT, GREEN))
            if not sale_lines:
                sale_lines = [dim("最近几页里没有资源销售记录")]
            secs.append(("资源销售", sale_lines))
            if rows:
                tail = []
                for r in rows[:8]:
                    ev = clip(r.get("event") or "—", 8)
                    amt = float(r.get("amount") or 0)
                    atxt = clip("%+.2f" % amt, 8)
                    tail.append(pad(ev, 8) + " " + fg(pad(atxt, 8), GREEN if amt >= 0 else RED)
                                + " " + dim(short_time(r.get("time") or "")))
                secs.append(("流水明细（最近 8 条）", tail))
            return secs

        def sections_vip():
            """VIP 分页：当前状态、到期提醒、套餐列表与自动续费开关。"""
            v = getattr(self, "vip", None) or {}
            vc = self.cfg.get("vip") or {}
            if not v:
                return [("VIP 会员", [dim("还没读取到 VIP 状态，按 r 重试")])]
            opts = v.get("options") or []
            pref = meta.get("vip_plan") or vc.get("preferred_plan")
            sel = pick_vip_option(v, preferred=pref) if opts else None
            if sel is None:
                # 旧数据/夹具没有 options 时，用顶部字段拼一个展示用套餐
                sel = {"name": v.get("name") or "", "cost": v.get("cost"),
                       "currency": v.get("currency") or "金粒",
                       "period": v.get("period"), "upgrade_id": v.get("upgrade_id"),
                       "purchase_url": v.get("purchase_url"),
                       "expires_ts": v.get("expires_ts")}
            cur_opt = _current_vip_option(opts, v) if opts else None
            lines = []
            if v.get("active"):
                lines.append(kv("状态", "● 有效中", GREEN))
            elif v.get("expires_ts"):
                lines.append(kv("状态", "○ 已到期", RED))
            else:
                lines.append(kv("状态", "○ 未开通 / 页面没有记录", DIMC))
            if v.get("name"):
                lines.append(kv("当前套餐", v["name"] + (" · 升级 ID %s" % v["upgrade_id"] if v.get("upgrade_id") else ""), MINT))
            if v.get("expires_text"):
                lines.append(kv("到期", v["expires_text"], GOLD))
            if v.get("days_left") is not None:
                dl = v["days_left"] if v.get("active") else 0
                lines.append(kv("剩余", "%d 天" % dl, GREEN if dl > 1 else AMBER))
            cost = sel.get("cost")
            if cost is None:
                cost = v.get("cost") or vc.get("cost_gold", 1000)
            if sel.get("period"):
                price_label = _vip_option_price_text(sel)
            else:
                price_label = "%s %s / 月" % (fmt_money(float(cost)), sel.get("currency") or "金粒")
            label = "续费价" if len(opts) <= 1 else "套餐价"
            lines.append(kv(label, price_label, GOLD))
            auto_on = bool(vc.get("auto_renew", False))
            lines.append(kv("自动续费", "● 已开启" if auto_on else "○ 已关闭（默认）", GREEN if auto_on else DIMC))
            lines.append(kv("续费窗口", "剩 ≤ %s 天；续后保留 ≥ %s 金粒" % (
                vc.get("renew_days_before", 2), fmt_money(float(vc.get("min_gold_reserve", 100) or 0))), MINT))
            rem = vip_reminder(v, self.cfg)
            if rem:
                lines.append(fg(cut("提醒 " + rem), AMBER))
            wallet = (self.snap or {}).get("wallet")
            if isinstance(wallet, (int, float)):
                reserve = float(vc.get("min_gold_reserve", 100) or 0)
                lines.append(kv("钱包", "%s 金粒%s" % (
                    fmt_money(wallet),
                    "（够续费）" if wallet >= float(cost) + reserve
                    else "（不够：续费需 %s + 保留 %s）" % (
                        fmt_money(float(cost)), fmt_money(reserve))),
                    GREEN if wallet >= float(cost) + reserve else GOLD))
            entry = sel.get("purchase_url") or v.get("purchase_url")
            if entry and (len(opts) <= 1 or sel.get("purchase_url")):
                lines.append(kv("入口", entry, MINT))
            if sel.get("catalog"):
                lines.append(fg(cut("提示 该档为官方公告参考价（有效期内页面不展示）"), AMBER))
                lines.append(fg(cut("到期后以兑换页实际价格与入口为准"), AMBER))
            secs = [("VIP 会员", lines)]
            # 多套餐时把页面里的所有档位都列出来，可用 ↑↓ 切换；单套餐不重复占屏
            if len(opts) > 1:
                olines = []
                for o in opts[:8]:
                    is_sel = (sel is not None and o is sel) or (
                        sel is not None and o.get("name") == sel.get("name")
                        and o.get("upgrade_id") == sel.get("upgrade_id"))
                    mark = "●" if is_sel else "○"
                    tags = []
                    if cur_opt is not None and o is cur_opt:
                        tags.append("当前")
                    if o.get("purchase_url"):
                        tags.append("可购")
                    elif o.get("catalog"):
                        tags.append("公告价")
                    elif o.get("expires_ts") is not None and o.get("purchased"):
                        tags.append("有效期内无入口")
                    name = o.get("name") or "未命名套餐"
                    txt = "%s %s · %s" % (mark, name, _vip_option_price_text(o))
                    if tags:
                        txt += " · " + " / ".join(tags)
                    olines.append(fg(cut(txt), GOLD if is_sel else MINT))
                if not olines:
                    olines = [dim("（页面没有解析出套餐）")]
                secs.append(("可选套餐（%d 个 · ↑↓ 切换）" % len(opts), olines))
            note = [
                "开启自动续费后，面板启动和每日流程开头会检查一次。",
                "有效期内当前套餐没有续费按钮时只记录原因，不提交续费；",
                "页面给出购买入口才会花金粒续费；多套餐时按所选套餐续费。",
                "站点每日 VIP 登录奖励在访问首页时自动到账，不需要额外操作。",
            ]
            secs.append(("说明", [dim(cut(x)) for x in note]))
            return secs

        def sections_community():
            """社区分页：未读提醒、最近私信与我的资源，空项显示原因。"""
            cm = meta.get("comm")
            if cm is None:
                return [("社区动态", [dim("还没拉取到社区数据")])]
            secs = []
            al = cm.get("alerts") or []
            if al:
                lines = []
                for a in al:
                    mark = "●" if a.get("unread") else "○"
                    txt = "%s %s%s" % (mark, a.get("title") or "提醒",
                                       (" · " + a["time"]) if a.get("time") else "")
                    lines.append(fg(cut(txt), GOLD if a.get("unread") else MINT))
                secs.append(("提醒（最近 %d 条）" % len(al), lines))
            else:
                err = (cm.get("errors") or {}).get("alerts")
                secs.append(("提醒", [dim(cut("（没有提醒可显示%s）" % ("，" + err if err else "，或页面结构没解析出条目")))]))
            dms = cm.get("dms") or []
            if dms:
                lines = []
                for d in dms:
                    txt = ("● " if d.get("unread") else "○ ") + (d.get("title") or "私信")
                    if d.get("time"):
                        txt += " · " + d["time"]
                    lines.append(fg(cut(txt), GOLD if d.get("unread") else MINT))
                secs.append(("私信（最近 %d 条）" % len(dms), lines))
            else:
                err = (cm.get("errors") or {}).get("dms")
                secs.append(("私信", [dim(cut("（没有私信可显示%s）" % ("，" + err if err else "，或页面结构没解析出条目")))]))
            rs = cm.get("resources") or []
            if rs:
                secs.append(("我的资源（%d 个）" % len(rs),
                             [fg(cut("• " + r["title"]), MINT) for r in rs]))
            else:
                err = (cm.get("errors") or {}).get("resources")
                secs.append(("我的资源", [dim(cut("（没解析到资源%s）" % ("：" + err if err else "，可能页面结构变了")))]))
            return secs

        RANK_WINDOW = 5

        def sections_rank():
            """排行分页：当前榜可滚动排名、我的排名与带序号的榜单列表。

            当前榜展示 meta["rank_rows"][key]["rows"] 的完整列表，窗口固定
            RANK_WINDOW 行；↑↓ 移动 meta["rank_pos"]，窗口跟随并让选中行保持
            可见，选中行由 draw() 统一金底高亮。榜单列表最多展示前 9 个并带
            序号，当前榜标「当前」，数字待选榜标「回车查看」；数字键选榜后
            按回车换榜。
            """
            rk = meta.get("rank")
            keys = rank_keys
            cur_key = meta.get("rank_key") or keys[0]
            if cur_key not in keys:
                cur_key = keys[0]
            idx = keys.index(cur_key)
            if not rk:
                return [("排行榜", [dim("还没拉取到榜单，按 r 重试")])]
            boards = rk.get("boards") or {}
            board = boards.get(cur_key) or {}
            title = board.get("title") or cur_key
            rows_entry = (meta.get("rank_rows") or {}).get(cur_key) or {}
            rows = list(rows_entry.get("rows") or [])
            if not rows:
                rows = [{"rank": int(it.get("rank") or i + 1), "uid": it.get("uid"),
                         "name": it.get("name") or "—", "value": it.get("value") or ""}
                        for i, it in enumerate(board.get("top") or [])]
            total = len(rows)
            try:
                pos = int(meta.get("rank_pos") or 0)
            except (TypeError, ValueError):
                pos = 0
            pos = max(0, min(pos, total - 1)) if total else 0
            meta["rank_pos"] = pos
            win = RANK_WINDOW
            start = max(0, min(total - win, pos - win // 2)) if total > win else 0
            shown = rows[start:start + win]
            lines = [{"text": fg(cut("榜单 %d/%d · %s（数字+回车换榜）" % (
                idx + 1, len(keys), title)), GOLD), "select": False}]
            if not total:
                lines.append({"text": dim("（这个榜没解析出成员）"), "select": False})
            for off, it in enumerate(shown):
                rank_no = int(it.get("rank") or (start + off + 1))
                val = format_rank_value(it.get("value") or "")
                val = clip(val, max(4, min(16, maxw - 10)))
                col = (GOLD, BLUE, AMBER)[rank_no - 1] if 1 <= rank_no <= 3 else MINT
                rank_txt = "#%d" % rank_no
                nm_w = max(4, maxw - dw(rank_txt) - dw(val) - 2)
                lines.append({
                    "text": fg(rank_txt, col) + " " + pad(clip(it.get("name") or "—", nm_w), nm_w)
                            + " " + dim(val),
                    "select": True,
                })
            if shown:
                meta.setdefault("cursor", {})["rank"] = pos - start
            my = rk.get("my_rank")
            if my:
                lines.append({"text": fg(cut("我的排名：第 %d 名 · %s" % (
                    my["rank"], format_rank_value(my.get("value") or ""))), GREEN), "select": False})
            else:
                lines.append({"text": dim(cut("我的排名：" + (rk.get("reason") or "按 m 查询"))), "select": False})
            if total > win:
                box_title = "排行榜 · %d-%d/%d" % (start + 1, start + len(shown), total)
            elif total:
                box_title = "排行榜 · 共 %d 名" % total
            else:
                box_title = "排行榜"
            secs = [(box_title, lines)]
            pick = meta.get("rank_pick")
            board_lines = []
            for i, k in enumerate(keys[:9]):
                b = boards.get(k) or {}
                b_title = b.get("title") or ""
                if b_title and b_title != k:
                    label = "%s (%s)" % (b_title, k)
                else:
                    label = b_title or k
                if pick == i:
                    txt = fg(cut("→ %d. %s · 回车查看" % (i + 1, label)), GOLD)
                elif k == cur_key:
                    txt = fg(cut("● %d. %s · 当前" % (i + 1, label)), GREEN)
                else:
                    txt = dim(cut("  %d. %s" % (i + 1, label)))
                board_lines.append({"text": txt, "select": False})
            if not board_lines:
                board_lines = [{"text": dim("（没有配置榜单）"), "select": False}]
            if len(keys) > 9:
                board_lines.append({
                    "text": dim(cut("… 另有 %d 个榜单未显示" % (len(keys) - 9))),
                    "select": False,
                })
            secs.append(("全部榜单（数字选榜，回车查看）", board_lines))
            return secs

        SHOP_PAGE_SIZE = 10

        def sections_shop():
            """商店分页内容：背包、每页 10 个在售商品、可选商品详情与操作提示。

            meta["shop_page"] 保存当前页码（从 0 开始），商品数量变化后这里
            会把越界页码夹回最后一页；meta["shop_detail"] 是面板按 v 查看
            某个商品时保存的预检结果，刷新或翻页后清空。
            """
            goods = meta.get("shop")
            inv = meta.get("inventory")
            if goods is None:
                return [("工具商店", [dim("还没拉取到商品列表，按 r 重试")])]
            secs = []
            bag_lines = []
            if inv:
                for x in inv[:6]:
                    extra = (" x" + str(x.get("count"))) if x.get("count") else ""
                    bag_lines.append(fg(cut("• " + (x.get("title") or "道具") + extra), MINT))
            else:
                bag_lines.append(dim("（空背包，或页面没解析出条目）"))
            # 购物车是独立于背包的附加块，只在付款台读到商品时追加一行。
            cart_data = meta.get("cart") or {}
            if cart_data.get("items"):
                tot = " + ".join("%s %s" % (fmt_money(v), k)
                                 for k, v in (cart_data.get("total") or {}).items())
                bag_lines.append(fg(cut("购物车：%d 件%s" % (
                    cart_data.get("count") or len(cart_data["items"]),
                    (" · " + tot) if tot else "")), GOLD))
            secs.append(("背包", bag_lines))

            # 商品详情：只在用户按 v 查看某个商品后出现，展示预检拿到的
            # 价格、库存、用户组、限购、钱包余额和可购买状态。
            det = meta.get("shop_detail") or {}
            pre = det.get("pre") or {}
            if det and pre:
                sid = int(det.get("id") or 0)
                title = pre.get("item") or ("商品 #%d" % sid)
                price = pre.get("price")
                if price is not None:
                    price_txt = "%s %s" % (fmt_money(price), pre.get("currency") or "")
                else:
                    price_txt = "价格未显示"
                d_lines = [line2("#%d %s" % (sid, title), price_txt, MINT, GOLD)]
                stock_txt = str(pre.get("stock") or "").strip() or "页面未显示"
                lim_n = pre.get("stock_limit")
                if lim_n is not None:
                    stock_txt += "（最多可买 %d 件）" % int(lim_n)
                d_lines.append(dim(cut("库存：" + stock_txt)))
                group = str(pre.get("group") or "").strip() or "未显示"
                limit = str(pre.get("limit") or "").strip() or "未显示"
                d_lines.append(dim(cut("用户组：" + group)))
                d_lines.append(dim(cut("限购：" + limit)))
                wallet = pre.get("wallet") or {}
                if wallet:
                    w_parts = []
                    for k in ("金粒", "钻石", "紫水晶"):
                        if k in wallet:
                            w_parts.append("%s %s" % (k, fmt_money(wallet[k])))
                    for k, v in wallet.items():
                        if k not in ("金粒", "钻石", "紫水晶"):
                            w_parts.append("%s %s" % (k, fmt_money(v)))
                    w_txt = " · ".join(w_parts)
                else:
                    w_txt = "页面未显示"
                d_lines.append(dim(cut("钱包：" + w_txt)))
                if pre.get("available") is False:
                    st_txt, st_col = "当前已售罄或已下架", RED
                elif pre.get("stock_ok") is False:
                    st_txt, st_col = "库存不足，当前数量买不了", RED
                elif pre.get("balance_ok") is False:
                    st_txt, st_col = "余额不足", RED
                elif group not in ("", "无限制", "不限"):
                    st_txt, st_col = "可购买（需符合上面的用户组）", GOLD
                else:
                    st_txt, st_col = "可购买", GREEN
                d_lines.append(fg(cut("状态：" + st_txt), st_col))
                secs.append(("商品详情 #%d" % sid, d_lines))

            total = len(goods)
            pages = max(1, (total + SHOP_PAGE_SIZE - 1) // SHOP_PAGE_SIZE)
            try:
                page = int(meta.get("shop_page") or 0)
            except (TypeError, ValueError):
                page = 0
            page = min(max(page, 0), pages - 1)
            meta["shop_page"] = page
            start = page * SHOP_PAGE_SIZE
            page_items = goods[start:start + SHOP_PAGE_SIZE]
            # 售罄 / 下架 / 无价格的商品显示状态文字，不可购买。
            gl = []
            for it in page_items:
                available = it.get("available", True) is not False and it.get("price") is not None
                if available:
                    right = "%s %s" % (fmt_money(it.get("price")), it.get("currency") or "")
                else:
                    right = it.get("status") or "暂不可购买"
                extra = ""
                if it.get("stock"):
                    extra = " 库存" + str(it["stock"])
                title = it.get("title") or ("商品 %d" % int(it.get("id") or 0))
                txt = line2("#%d %s%s" % (it["id"], title, extra), right,
                            MINT if available else DIMC, GOLD if available else DIMC)
                gl.append(txt)
            if total == 0:
                gl = [dim("（没解析到在售商品）")]
                shop_title = "在售商品（0 个）"
            elif pages > 1:
                shop_title = "在售商品（%d/%d 页）" % (page + 1, pages)
                gl.append(dim("第 %d-%d 个 / 共 %d 个" % (
                    start + 1, start + len(page_items), total)))
            else:
                shop_title = "在售商品（共 %d 个）" % total
            secs.append((shop_title, gl))
            secs.append(("提示", [
                dim(cut("n/p 翻页 · v 详情 · b 买 · x 清车。")),
                dim(cut("售罄/下架不能买。")),
                dim(cut("b 支持 17 或 17x2；v 输入商品 ID，留空关闭详情。")),
                dim(cut("常买：17 金粒顶贴卡 100 金粒；9 蓝高亮卡 500 金粒。")),
                dim(cut("自动顶贴/高亮在偏好设置里另有开关，默认关闭。")),
            ]))
            return secs

        SECTIONS = {"overview": sections_overview, "ledger": sections_ledger, "vip": sections_vip,
                    "community": sections_community, "rank": sections_rank, "shop": sections_shop}

        def hint_for(tab):
            """按当前分页和终端列数选择完整或缩短版底部按键提示。"""
            vip_opts = (getattr(self, "vip", None) or {}).get("options") or []
            vip_full = "←→/1-6 切页 · ↑↓ 滚动 · v 自动续费 · n 立即续费 · r 刷新 · q 返回"
            vip_short = "←→ 切页 · ↑↓ 滚动 · v 自动续费 · n 续费 · q 返回"
            if len(vip_opts) > 1:
                vip_full = "←→/1-6 切页 · ↑↓ 换套餐 · v 自动续费 · n 续费 · r 刷新 · q 返回"
                vip_short = "←→ 切页 · ↑↓ 换套餐 · v 续费开关 · n 续费 · q 返回"
            full = {
                "overview": "←→/1-6 切页 · ↑↓ 选择 · d 存钱 · w 取款 · r 刷新 · q 返回",
                "ledger": "←→/1-6 切页 · ↑↓ 选择 · c 导出 CSV · r 重算 · q 返回",
                "vip": vip_full,
                "community": "←→/1-6 切页 · ↑↓ 滚动 · r 刷新 · q 返回",
                "rank": "←→ 切页 · 数字选榜+回车 · ↑↓ 看排名 · m 查我 · r 刷新 · q 返回",
                "shop": "←→/1-6 切页 · ↑↓ 选择 · n/p 翻页 · v 详情 · b 买 · x 清车 · q 返回",
            }[tab]
            short = {
                "overview": "←→ 切页 · ↑↓ 选择 · d 存钱 · w 取款 · r 刷新 · q 返回",
                "ledger": "←→ 切页 · ↑↓ 选择 · c 导出 · r 刷新 · q 返回",
                "vip": vip_short,
                "community": "←→ 切页 · ↑↓ 滚动 · r 刷新 · q 返回",
                "rank": "←→切页 · 数字+回车 · ↑↓看排名 · q返回",
                "shop": "←→切页 · ↑↓选择 · n/p翻页 · v详情 · b买 · q返回",
            }[tab]
            return full if dw(full) <= cols - 2 else short

        def draw():
            """拼出账户中心当前帧，并按选中项自动滚动内容区。

            固定区域：标题、分页条、提示 / 错误行、底部按键提示。
            内容区：把当前分页各分区的盒子展开成完整行列表，不截断数据；
            普通文字行作为可选行，↑↓ 移动 cursor 并由 scroll 保证选中行可见。
            选中行用整行金底黑字高亮，宽度保持与普通行一致，避免小终端破框。
            """
            tab = meta["tab"]
            out = ["", "  " + gradient("✦ 账户中心", GOLD, MINT) + dim("  v%s" % VERSION)]
            # 分页条：选中的用金底黑字，其余变暗
            tab_parts = []
            for i, (key, label) in enumerate(TABS):
                txt = "%d%s" % (i + 1, label)
                if key == tab:
                    tab_parts.append(style(txt, FG_SEL, BG_SEL, b=True))
                else:
                    tab_parts.append(dim(txt))
            bar = " ".join(tab_parts)
            if dw(bar) > W:
                bar = " ".join(("%d%s" % (i + 1, lb)) if key == tab else ("%d%s" % (i + 1, lb[0]))
                                for i, (key, lb) in enumerate(TABS))
            out.append("  " + bar)
            if meta.get("note"):
                out.append("  " + fg(cut(meta["note"], maxw), GREEN))
            if meta.get("err"):
                out.append("  " + fg(cut("读取失败：" + meta["err"], maxw), RED))
            out.append("")
            header_len = len(out)
            footer_lines = 2
            max_total = max(14, term_rows() - 1)
            viewport = max(1, max_total - header_len - footer_lines)
            secs = SECTIONS[tab]()
            inner = W - 2
            inner_w = max(4, inner - 2)
            body = []

            def add_box(title, lines):
                """把标题和内容行展开为带盒框的 body 项；分隔线不可选中。

                内容行可以是字符串，也可以是 {"text": ..., "select": bool}
                字典；后者用于标题、说明、榜单列表等只展示不参与 ↑↓ 选择的
                行，避免排行页表头被默认金底高亮。
                """
                head = "─ " + clip(title, max(4, inner - 4)) + " "
                k = inner - dw(head)
                top_border = "╭" + head + "─" * max(k, 0) + "╮"
                bottom = "╰" + "─" * inner + "╯"
                body.append({"text": "  " + fg(top_border, DIMC), "select": False})
                for ln in lines:
                    if isinstance(ln, dict):
                        raw_ln = str(ln.get("text") or "")
                        selectable = bool(ln.get("select", True))
                    else:
                        raw_ln = str(ln)
                        selectable = True
                    plain = clip(_ANSI_RE.sub("", raw_ln), inner_w)
                    normal = ("  " + fg("│", DIMC) + " " + pad(clip_keep_ansi(raw_ln, inner_w), inner_w)
                              + " " + fg("│", DIMC))
                    selected = ("  " + fg("│", DIMC) + " "
                                + style(pad(plain, inner_w), FG_SEL, BG_SEL, b=True)
                                + " " + fg("│", DIMC))
                    body.append({"text": normal, "sel_text": selected,
                                 "select": selectable and bool(plain.strip())})
                body.append({"text": "  " + fg(bottom, DIMC), "select": False})
                body.append({"text": "", "select": False})

            for title, lines in secs:
                add_box(title, lines)

            sel_lines = [i for i, item in enumerate(body) if item["select"]]
            cursors = meta.setdefault("cursor", {})
            scrolls = meta.setdefault("scroll", {})
            cur_line = -1
            if sel_lines:
                try:
                    ci = int(cursors.get(tab, 0))
                except (TypeError, ValueError):
                    ci = 0
                ci = max(0, min(ci, len(sel_lines) - 1))
                cursors[tab] = ci
                cur_line = sel_lines[ci]
            meta["sel_lines"] = sel_lines
            meta["sel_count"] = len(sel_lines)

            try:
                top = int(scrolls.get(tab, 0))
            except (TypeError, ValueError):
                top = 0
            if cur_line >= 0:
                if cur_line < top:
                    top = cur_line
                elif cur_line >= top + viewport:
                    top = cur_line - viewport + 1
            max_top = max(0, len(body) - viewport)
            top = max(0, min(top, max_top))
            scrolls[tab] = top

            hint = hint_for(tab)
            if len(body) > viewport and dw(hint) > 24:
                pos = "第 %d-%d/%d 行 · " % (top + 1, min(top + viewport, len(body)), len(body))
                if dw(pos + hint) > cols - 2:
                    pos = "%d-%d/%d · " % (top + 1, min(top + viewport, len(body)), len(body))
                if dw(pos + hint) <= cols - 2:
                    hint = pos + hint
            out.extend(item["sel_text"] if (item["select"] and i == cur_line) else item["text"]
                       for i, item in enumerate(body[top:top + viewport], start=top))
            out.append("  " + dim(clip(hint, max(8, cols - 2))))
            out.append("")
            draw_frame(out)

        # ---- 交互循环 ----
        cur = "overview"
        cur_idx = 0

        def refresh_current(first=False):
            """刷新当前分页；遇到 WAF / 登录失效返回 False 并由调用方退出。"""
            ok = safe_load(cur, first=first)
            if self.err in ("waf", "login"):
                return False
            return ok

        def switch_to(new_idx):
            """切换分页；第一次进入某分页时带转圈加载。返回 False 表示要退出。"""
            nonlocal cur, cur_idx
            cur_idx = new_idx % len(TABS)
            cur = TABS[cur_idx][0]
            meta["tab"] = cur
            meta["note"] = ""
            meta["err"] = ""
            meta["rank_pick"] = None
            if cur not in meta["loaded"]:
                if not safe_load(cur, first=True):
                    if exit_if_auth():
                        return False
            return True

        def ask(prompt):
            """在整帧界面里临时读一行输入（Ctrl+C 返回空串）；提示太长就按屏宽截断。"""
            try:
                return read_line("  " + clip(prompt, max(8, term_cols() - 6))).strip()
            except (Exception, KeyboardInterrupt):
                return ""

        while True:
            if self.err in ("waf", "login"):
                exit_if_auth()
                return
            try:
                draw()
            except Exception as e:  # noqa
                step_fail("画账户中心出错", str(e)[:40])
                self._pause()
                return
            key = None
            try:
                if cur == "overview" and live_n > 0:
                    remain = live_n - (time.time() - (meta["last_fetch"] or 0))
                    if remain <= 0:
                        if not refresh_current(False):
                            exit_if_auth()
                            return
                        continue
                    key = read_key(timeout=remain)
                    if key is None:
                        continue
                else:
                    key = read_key(timeout=None)
            except KeyboardInterrupt:
                return
            if key is None:
                continue
            if key in ("q", "esc"):
                return
            if key == "enter":
                # 排行页有数字待选时提交换榜（读缓存）；其余情况回车沿用返回主菜单。
                if cur == "rank" and meta.get("rank_pick") is not None:
                    try:
                        idx = int(meta.get("rank_pick"))
                    except (TypeError, ValueError):
                        idx = -1
                    meta["rank_pick"] = None
                    if 0 <= idx < len(rank_keys):
                        cur_key = meta.get("rank_key") or rank_keys[0]
                        if idx == (rank_keys.index(cur_key) if cur_key in rank_keys else 0):
                            title = (((meta.get("rank") or {}).get("boards") or {})
                                     .get(cur_key) or {}).get("title") or cur_key
                            meta["note"] = "当前已是：%s" % title
                        else:
                            meta["rank_key"] = rank_keys[idx]
                            meta["rank_pos"] = 0
                            if meta.get("rank_boards"):
                                _load_rank()
                            else:
                                refresh_current(False)
                            title = (((meta.get("rank") or {}).get("boards") or {})
                                     .get(meta["rank_key"]) or {}).get("title") or meta["rank_key"]
                            meta["note"] = "已切到：%s" % title
                    continue
                return
            if key == "k":
                key = "up"
            elif key == "j":
                key = "down"
            if key in ("left", "right", "h", "l", "tab", "backtab",
                       "pgup", "pgdn", "home", "end"):
                if key in ("left", "h", "backtab", "pgup"):
                    target = cur_idx - 1
                elif key in ("right", "l", "tab", "pgdn"):
                    target = cur_idx + 1
                elif key == "home":
                    target = 0
                else:
                    target = len(TABS) - 1
                if not switch_to(target):
                    return
                continue
            if len(str(key)) == 1 and str(key).isdigit():
                # 排行页数字 1-9 用于选榜，不切分页；其他分页数字 1-6 仍切页。
                if cur == "rank":
                    idx = int(str(key)) - 1
                    if 0 <= idx < min(len(rank_keys), 9):
                        meta["rank_pick"] = idx
                        b = ((meta.get("rank") or {}).get("boards") or {}).get(rank_keys[idx]) or {}
                        title = b.get("title") or rank_keys[idx]
                        meta["note"] = "已选第 %d 个：%s，按回车查看" % (idx + 1, title)
                    else:
                        meta["note"] = "没有第 %s 个榜单（共 %d 个）" % (str(key), len(rank_keys))
                    continue
                if str(key) in "123456":
                    if not switch_to(int(key) - 1):
                        return
                    continue
            if key == "r":
                # 排行榜刷新重新拉榜单首页并清掉手动查排名缓存；总览强制全量刷新。
                if cur == "rank":
                    meta["rank_boards"] = None
                    meta["rank_cache"] = {}
                    meta["rank_rows"] = {}
                    meta["rank_pick"] = None
                    meta["rank_pos"] = 0
                if cur == "overview":
                    self.last_live = 0
                if not refresh_current(False):
                    exit_if_auth()
                    return
                continue
            # ---- 各分页的专属按键 ----
            vip_opts_now = (getattr(self, "vip", None) or {}).get("options") or []
            if (key in ("up", "down") and cur != "rank"
                    and not (cur == "vip" and len(vip_opts_now) > 1)):
                sel = meta.get("sel_lines") or []
                if sel:
                    cursors = meta.setdefault("cursor", {})
                    try:
                        ci = int(cursors.get(cur, 0))
                    except (TypeError, ValueError):
                        ci = 0
                    ci = max(0, min(len(sel) - 1, ci))
                    ci2 = max(0, min(len(sel) - 1, ci + (1 if key == "down" else -1)))
                    cursors[cur] = ci2
                continue
            if cur == "rank" and key == "m":
                uid = cookie_uid(self.cfg)
                if not uid:
                    meta["note"] = "没有读到当前账号 UID，查不了我的排名"
                    continue
                try:
                    res = spin("翻成员列表查我的排名 …", lambda: fetch_leaderboard(
                        self.client, self.cfg, rank_key=meta["rank_key"], uid=uid,
                        boards=meta.get("rank_boards"), search_rank=True))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "查排名失败：" + str(e)[:50]
                    continue
                meta["rank_boards"] = res.get("boards") or meta.get("rank_boards") or {}
                key_now = meta["rank_key"]
                meta.setdefault("rank_cache", {})[key_now] = {
                    "searched": True, "my_rank": res.get("my_rank"),
                    "pages_checked": res.get("pages_checked", 0),
                    "reason": res.get("reason") or "",
                }
                res["rank_key"] = key_now
                meta["rank"] = res
                my = res.get("my_rank")
                if my:
                    meta["note"] = "我的排名：第 %d 名 · %s" % (my["rank"], my.get("value") or "")
                else:
                    meta["note"] = res.get("reason") or "没找到我的排名"
                continue
            if cur == "overview" and key == "d":
                try:
                    bk = spin("把闲钱存进银行 …", lambda: do_deposit(self.client, self.cfg, force=True))
                    self._apply_bank_result(bk)
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                    if bk.get("deposited", 0) > 0:
                        meta["note"] = "已存银行 +%.2f · 存款 %s · 钱包 %s" % (
                            bk["deposited"], fmt_money(bk.get("deposit_after")), fmt_money(bk.get("wallet_after")))
                    else:
                        meta["note"] = "钱包没有超过保留零钱的可存金额"
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "存银行没成：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "overview" and key == "w":
                raw = ask("从银行取多少金粒到钱包（整数，留空取消）：")
                if not raw:
                    continue
                try:
                    amt = float(raw)
                except ValueError:
                    meta["note"] = "取款金额要是数字"
                    continue
                if amt <= 0:
                    meta["note"] = "取款金额要大于 0"
                    continue
                dep_now = (self.bank or {}).get("deposit")
                if dep_now is not None and amt > float(dep_now):
                    meta["note"] = "存款只有 %s，取不出 %s" % (fmt_money(dep_now), fmt_money(amt))
                    continue
                if not ask_yn("确定从银行取 %s 金粒到钱包？" % fmt_money(amt), True):
                    continue
                try:
                    wr = spin("取款中 …", lambda: do_withdraw(self.client, self.cfg, amt))
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                    record_withdraw(amt, wr)
                    if wr.get("wallet_after") is not None and isinstance(self.snap, dict):
                        self.snap["wallet"] = wr["wallet_after"]
                    if wr.get("deposit_after") is not None and isinstance(self.bank, dict):
                        self.bank["deposit"] = wr["deposit_after"]
                    meta["note"] = "已取款 %.2f 金粒 · 存款 %s · 钱包 %s" % (
                        wr.get("withdrawn", 0), fmt_money(wr.get("deposit_after")), fmt_money(wr.get("wallet_after")))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "取款没成：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "ledger" and key == "c":
                rows = meta.get("rows") or []
                if not rows:
                    meta["note"] = "还没有流水可导出"
                    continue
                try:
                    path = export_ledger_csv(rows, self.cfg)
                    meta["export_path"] = path
                    meta["note"] = "已导出 %d 条流水 → %s" % (len(rows), path)
                except Exception as e:  # noqa
                    meta["note"] = "导出失败：" + str(e)[:50]
                continue
            if cur == "vip" and key in ("up", "down"):
                opts = (getattr(self, "vip", None) or {}).get("options") or []
                if len(opts) <= 1:
                    continue
                cur_sel = pick_vip_option(
                    self.vip, preferred=meta.get("vip_plan") or (self.cfg.get("vip") or {}).get("preferred_plan"))
                idx = opts.index(cur_sel) if cur_sel in opts else 0
                idx = (idx + (1 if key == "down" else -1)) % len(opts)
                chosen = opts[idx]
                plan_key = chosen.get("name") or (
                    str(chosen.get("upgrade_id")) if chosen.get("upgrade_id") is not None else "")
                if not plan_key:
                    continue
                meta["vip_plan"] = plan_key
                vc = self.cfg.setdefault("vip", {})
                vc["preferred_plan"] = plan_key
                title = chosen.get("name") or ("升级 ID %s" % chosen.get("upgrade_id"))
                try:
                    save_config(self.cfg)
                    meta["note"] = "已选套餐：%s（%s）" % (title, _vip_option_price_text(chosen))
                except Exception as e:  # noqa
                    meta["note"] = "已选套餐：%s（配置没保存：%s）" % (title, str(e)[:30])
                continue
            if cur == "vip" and key == "v":
                vc = self.cfg.setdefault("vip", {})
                viph = getattr(self, "vip", None) or {}
                sel = pick_vip_option(
                    viph, preferred=meta.get("vip_plan") or vc.get("preferred_plan")) if viph else None
                plan_name = (sel or {}).get("name") or viph.get("name") or "VIP"
                cost = (sel or {}).get("cost")
                if cost is None:
                    cost = viph.get("cost") or vc.get("cost_gold", 1000)
                on = bool(vc.get("auto_renew", False))
                if not on:
                    reserve = vc.get("min_gold_reserve", 100)
                    days = vc.get("renew_days_before", 2)
                    msg = ("开启后：面板启动和每日流程开头检查一次，VIP 剩余 ≤ %s 天且页面有购买入口时，"
                           "自动花约 %s 金粒续「%s」，钱包至少保留 %s 金粒。确定开启？" % (
                               days, fmt_money(float(cost)), plan_name, fmt_money(float(reserve))))
                    if not ask_yn(msg, False):
                        continue
                    vc["auto_renew"] = True
                    self._vip_auto_done = False
                    meta["note"] = "VIP 自动续费已开启（下次启动 / 每日流程开头生效）"
                else:
                    vc["auto_renew"] = False
                    meta["note"] = "VIP 自动续费已关闭"
                try:
                    save_config(self.cfg)
                except Exception as e:  # noqa
                    meta["note"] = "保存配置失败：" + str(e)[:50]
                continue
            if cur == "vip" and key == "n":
                v = getattr(self, "vip", None) or {}
                vc = self.cfg.get("vip") or {}
                pref = meta.get("vip_plan") or vc.get("preferred_plan")
                sel = pick_vip_option(v, preferred=pref) if v else None
                plan_name = (sel or {}).get("name") or v.get("name") or "VIP"
                cost = (sel or {}).get("cost")
                if cost is None:
                    cost = v.get("cost") or vc.get("cost_gold", 1000) or 1000
                cost = float(cost)
                reserve = float(vc.get("min_gold_reserve", 100) or 0)
                wallet = (self.snap or {}).get("wallet")
                if sel and not sel.get("purchase_url") and v.get("active"):
                    meta["note"] = "「%s」有效期内无购买入口，到期后才可兑换" % plan_name
                    continue
                if isinstance(wallet, (int, float)) and wallet < cost + reserve:
                    meta["note"] = "钱包 %s 金粒不够：续费「%s」要 %s，且保留 %s" % (
                        fmt_money(wallet), plan_name, fmt_money(cost), fmt_money(reserve))
                    continue
                if not ask_yn("现在尝试续费「%s」（约 %s 金粒）？页面没有购买入口时会跳过" % (
                        plan_name, fmt_money(cost)), False):
                    continue
                try:
                    vr = spin("检查 / 提交 VIP 续费 …", lambda: do_vip_renew(
                        self.client, self.cfg, force=True, option=(pref or None)))
                    record_vip_renew(vr, plan_name, cost)
                    meta["note"] = ("续费成功：" if vr.get("renewed") else "没续成：") + str(vr.get("reason") or "")
                    if vr.get("renewed"):
                        self._reload_after_vip()
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "续费出错：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "rank" and key in ("up", "down"):
                # 上下键滑动查看当前榜完整排名；换榜改由“数字 + 回车”完成。
                meta["rank_pick"] = None
                rows = ((meta.get("rank_rows") or {}).get(meta["rank_key"]) or {}).get("rows") or []
                if not rows:
                    meta["note"] = "当前榜没有可滚动的排名"
                    continue
                try:
                    pos = int(meta.get("rank_pos") or 0)
                except (TypeError, ValueError):
                    pos = 0
                pos = max(0, min(pos, len(rows) - 1))
                new_pos = max(0, min(len(rows) - 1, pos + (1 if key == "down" else -1)))
                meta["rank_pos"] = new_pos
                if new_pos == pos:
                    meta["note"] = "已经是最后一名" if key == "down" else "已经是第一名"
                else:
                    row = rows[new_pos]
                    meta["note"] = "第 %d 名 · %s" % (
                        int(row.get("rank") or new_pos + 1), row.get("name") or "—")
                continue
            if cur == "shop" and key in ("n", "p"):
                # 翻页：商品列表每页 10 个；翻页时关闭详情，回到商品列表。
                goods = meta.get("shop") or []
                pages = max(1, (len(goods) + SHOP_PAGE_SIZE - 1) // SHOP_PAGE_SIZE)
                if pages <= 1:
                    meta["note"] = "只有 1 页商品"
                    continue
                try:
                    page = int(meta.get("shop_page") or 0)
                except (TypeError, ValueError):
                    page = 0
                page = (page + (1 if key == "n" else -1)) % pages
                meta["shop_page"] = page
                meta["shop_detail"] = None
                start = page * SHOP_PAGE_SIZE + 1
                end = min((page + 1) * SHOP_PAGE_SIZE, len(goods))
                meta["note"] = "商品第 %d/%d 页（第 %d-%d 个）" % (
                    page + 1, pages, start, end)
                continue
            if cur == "shop" and key == "v":
                # 商品详情只读取详情页做预检，不发 POST；
                # 留空关闭已打开的详情，输入 #17 / 17 都可以。
                raw = ask("要查看的商品 ID（留空关闭详情）：")
                if not raw:
                    if meta.get("shop_detail"):
                        meta["shop_detail"] = None
                        meta["note"] = "已关闭商品详情"
                    continue
                raw_id = raw.lstrip("#").strip()
                if not raw_id.isdigit():
                    meta["note"] = "商品 ID 要是数字（如 17）"
                    continue
                sid = int(raw_id)
                item = next((x for x in (meta.get("shop") or []) if x.get("id") == sid), None)
                if item is None:
                    meta["note"] = "没有编号为 %d 的商品（按 r 刷新列表）" % sid
                    continue
                try:
                    pre = spin("读取商品详情 …",
                               lambda: do_buy_item(self.client, self.cfg, sid, confirm=False))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "读取商品详情出错：" + str(e)[:50]
                    continue
                meta["shop_detail"] = {"id": sid, "pre": pre}
                meta["note"] = "已打开商品 #%d 详情；按 v 留空关闭" % sid
                continue
            if cur == "shop" and key == "x":
                # 清空购物车：先读当前件数，确认后调用 remove_cart_items()，
                # 成功后刷新商店分页数据；用户取消时不发任何请求。
                cart_data = meta.get("cart") or {}
                cart_items = cart_data.get("items") or []
                if not cart_items:
                    meta["note"] = "购物车已经是空的"
                    continue
                n = cart_data.get("count") or len(cart_items)
                if not ask_yn("确认清空购物车里的 %d 件商品？" % n, False):
                    continue
                try:
                    r = spin("清空购物车 …", lambda: remove_cart_items(self.client, None))
                    meta["note"] = ("清空购物车：" if r.get("ok") else "清空购物车失败：") + str(r.get("message") or "")
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "清空购物车出错：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "shop" and key == "b":
                # 接受「17」或「17x2」；留空直接取消，不调用购买函数。
                raw = ask("要买的商品 ID 或 数量（如 17 或 17x2，留空取消）：")
                parsed = parse_shop_buy_input(raw)
                if parsed is None:
                    if raw:
                        meta["note"] = "输入格式：商品 ID，或 商品IDx数量（如 17x2）"
                    continue
                sid, qty = parsed
                item = next((x for x in (meta.get("shop") or []) if x.get("id") == sid), None)
                if item is None:
                    meta["note"] = "没有编号为 %d 的商品（按 r 刷新列表）" % sid
                    continue
                if item.get("available", True) is False or item.get("price") is None:
                    meta["note"] = "%s 当前%s，不能购买" % (
                        item.get("title") or ("商品 #%d" % sid), item.get("status") or "不可购买")
                    continue
                # 只读预检：拿准确价格、可购买用户组、限购和钱包余额，并按
                # 数量计算总价；余额不足时直接拦下，不进入确认。
                try:
                    pre = spin("读取商品信息 …",
                               lambda: do_buy_item(self.client, self.cfg, sid, confirm=False, quantity=qty))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "读取商品信息出错：" + str(e)[:50]
                    continue
                if not pre.get("available", True):
                    meta["note"] = "%s 当前已售罄或已下架，不能购买" % (
                        pre.get("item") or item.get("title") or ("商品 #%d" % sid))
                    continue
                if pre.get("stock_ok") is False:
                    meta["note"] = str(pre.get("message") or "库存不足，不能购买")
                    continue
                if pre.get("balance_ok") is False:
                    meta["note"] = str(pre.get("message") or "余额不足，不能购买")
                    continue
                price = pre.get("price") if pre.get("price") is not None else item.get("price")
                currency = pre.get("currency") or item.get("currency") or ""
                total = pre.get("cost")
                if total is None and price is not None:
                    total = price * qty
                name = pre.get("item") or item["title"]
                if qty > 1:
                    desc = "%s × %d，总价约 %s %s" % (name, qty, fmt_money(total), currency)
                else:
                    desc = "%s，价格约 %s %s" % (name, fmt_money(price), currency)
                warn = ""
                group = str(pre.get("group") or "").strip()
                if group and group not in ("无限制", "不限"):
                    warn += "（注意：该道具仅限「%s」购买）" % group
                limit = str(pre.get("limit") or "").strip()
                if limit:
                    warn += "（限购：%s）" % limit
                # 确认前只展示预检信息；用户取消时不进入加购和结算。
                if not ask_yn("确认购买 %s%s？（将加入购物车并结算，钱会直接扣，买错不退）" % (desc, warn), False):
                    continue
                try:
                    # confirm=True 会重新读取最新详情页和付款台再提交，避免沿用
                    # 预检阶段的旧余额 / 旧购物车状态；成功后刷新 Cookie 和当前页。
                    br = spin("提交购买 …", lambda: do_buy_item(self.client, self.cfg, sid, confirm=True, quantity=qty))
                    record_shop_buy(br, sid, qty)
                    meta["note"] = ("购买成功：" if br.get("ok") else "没买成：") + str(br.get("message") or "")
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "购买出错：" + str(e)[:50]
                refresh_current(False)
                continue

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
                c = read_line("  ❯ ").strip()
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
                c = read_line("  ❯ ").strip()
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
                    t = read_line("  每天几点上线（HH:MM，如 08:00）：").strip()
                    if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", t):
                        step_fail("时间格式不对", "要 HH:MM，例如 08:00")
                        self._pause()
                        continue
                    hh, mm = t.split(":")
                    t = f"{int(hh):02d}:{int(mm):02d}"
                    om = int(float(read_line("  每次上线挂多久（分钟）：").strip() or "120"))
                    fm = int(float(read_line("  休息多久再上线（分钟，0 = 每天只一次）：").strip() or "30"))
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
        """菜单 07：粘贴整串 Cookie（或直接回车读剪贴板），验证成功才保存到 config.json。"""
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
            "空着回车：读取系统剪贴板",
            "Termux 需装 termux-api",
        ]))
        say()
        say("  贴完整串 Cookie，回车确认；贴完看着是空的也没事，")
        say("  下一步会显示解析到哪些字段。空着回车 = 从剪贴板读取，Ctrl+C 取消：")
        try:
            raw = read_line("  ❯ ").strip()
        except (Exception, KeyboardInterrupt):
            return
        if not raw:
            raw = read_clipboard()
            if raw:
                say("  " + dim("已从剪贴板读取 %d 个字符" % len(raw)))
        if not raw:
            return
        pairs = self.parse_cookie_string(raw)
        if not pairs:
            step_fail("没解析出 cookie", "格式应该像 a=b; c=d")
            self._pause()
            return
        say("  " + dim(_cookie_names_summary(pairs)))
        trial = copy.deepcopy(self.cfg)
        tc = dict(self.cfg.get("cookies") or {})
        tc.update(pairs)
        trial["cookies"] = tc
        cli = MineBBS(trial)
        try:
            html, snap = spin("验证新 Cookie …", lambda: fetch_home(cli))
            cli.sync_cookies()
            # 关键：不管服务端有没有续期 Set-Cookie，都要把用户刚贴的新 Cookie 落盘
            save_config(trial)
            self.cfg = trial
            self.client = cli
            self.snap = snap
            self.err = None
            self._vip_auto_done = False
            step_ok("验证通过并已保存", f"已登录：{snap['username']} · 字段 {len(tc)} 项")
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

        分成三组：日常（1-12）、花钱的自动任务（13-16，默认关）、账本/排行（17-18）。
        其余参数直接改 config.json，或用 `python3 minebbs_auto.py config` 看说明。
        """
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 偏好设置", GOLD, MINT) + dim("   改完立刻保存"))
            say()
            c = self.cfg
            bk = c.get("bank", {})
            wr = c.get("water_reply", {})
            rp = c.get("red_packet", {})
            dm = c.get("daemon", {})
            on = c.get("online", {})
            vc = c.setdefault("vip", {})
            tc = c.setdefault("transfer", {})
            sc = c.setdefault("shop", {})
            lk = c.setdefault("ledger", {})
            cm = c.setdefault("community", {})
            daily = [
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
            auto_rows = [
                f"13) VIP 自动续费  {onoff(vc.get('auto_renew', False))}"
                + dim(f"  剩≤{vc.get('renew_days_before', 2)}天 · 约{vc.get('cost_gold', 1000)}金粒"),
                f"14) 自动转账      {onoff(tc.get('auto_enabled', False))}"
                + dim(f"  {tc.get('amount', 0)}金粒 × {tc.get('max_per_day', 1)}次/天"),
                f"15) 自动顶贴      {onoff(sc.get('enabled', False) and sc.get('auto_bump', False))}"
                + dim(f"  商品#{sc.get('bump_item_id', 17)} · 预算{sc.get('bump_budget_per_day', 100)}/天"),
                f"16) 自动高亮      {onoff(sc.get('enabled', False) and sc.get('auto_highlight', False))}"
                + dim(f"  商品#{sc.get('highlight_item_id', 9)} · 预算{sc.get('highlight_budget_per_day', 500)}/天"),
            ]
            data_rows = [
                f"17) 账本翻页数    {fg(str(lk.get('max_pages', 3)), GOLD)} 页",
                f"18) 查排名翻页    {fg(str(cm.get('rank_max_pages', 6)), GOLD)} 页",
            ]
            say(hbox("日常", daily))
            say(hbox("自动任务（会花金粒，默认关）", auto_rows))
            say(hbox("账本 / 排行", data_rows))
            say()
            say("  " + dim("13-16 打开后会真实花金粒；收款人/主题列表改 config.json"))
            say("  " + dim("更多参数：python3 minebbs_auto.py config"))
            say()
            say("  输入要改的编号（回车返回）")
            try:
                choice = read_line("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if choice == "1":
                bk["auto_deposit"] = not bk.get("auto_deposit", True)
                save_config(c)
            elif choice == "2":
                try:
                    v = float(read_line("  留多少零钱（0 = 全存）：").strip() or "0")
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
                s = read_line("  例如 07:30 11:30 ：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2:
                    ws, we = normalize_hhmm(parts[0]), normalize_hhmm(parts[1])
                    if ws and we and ws != we:
                        dm["window_start"], dm["window_end"] = ws, we
                        save_config(c)
                    else:
                        step_fail("时间不对", "要 HH:MM，且在 00:00~23:59 之间")
                        self._pause()
                else:
                    step_fail("格式不对", "例如：07:30 11:30")
                    self._pause()
            elif choice == "6":
                try:
                    v = int(float(read_line("  随机延时上限（秒，0~3600）：").strip() or "0"))
                    c["random_delay_max"] = max(0, min(3600, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "7":
                try:
                    v = float(read_line("  两次水楼回帖至少隔几小时：").strip() or "4")
                    wr["min_gap_hours"] = max(0.0, v)
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "8":
                s = read_line("  巡检间隔（分钟，如 45 110）：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2 and all(p.isdigit() for p in parts) and int(parts[0]) <= int(parts[1]):
                    dm["scan_min_minutes"], dm["scan_max_minutes"] = int(parts[0]), int(parts[1])
                    save_config(c)
                else:
                    step_fail("格式不对", "两个数字，前小后大，例如 45 110")
                    self._pause()
            elif choice == "9":
                try:
                    v = int(float(read_line("  每轮最多检查几个帖子（1~60）：").strip() or "16"))
                    rp["max_threads_per_scan"] = max(1, min(60, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "10":
                s = read_line("  静默时段，如 00:30 07:00：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2:
                    qs, qe = normalize_hhmm(parts[0]), normalize_hhmm(parts[1])
                    if qs and qe:
                        dm["quiet_start"], dm["quiet_end"] = qs, qe
                        save_config(c)
                    else:
                        step_fail("时间不对", "要 HH:MM，且在 00:00~23:59 之间")
                        self._pause()
            elif choice == "11":
                on["enabled"] = not on.get("enabled", True)
                save_config(c)
            elif choice == "12":
                try:
                    v = int(float(read_line("  单轮巡检最多多少秒（5~600，0 = 不限）：").strip() or "60"))
                    rp["scan_timeout_seconds"] = 0 if v <= 0 else max(5, min(600, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "13":
                if not vc.get("auto_renew", False):
                    cost = vc.get("cost_gold", 1000)
                    reserve = vc.get("min_gold_reserve", 100)
                    msg = ("开启后：启动/每日开头检查，剩 ≤ %s 天且有购买入口时自动花约 %s 金粒续费，"
                           "钱包保留 ≥ %s 金粒。确定开启？" % (vc.get("renew_days_before", 2), cost, reserve))
                    if not ask_yn(msg, False):
                        continue
                    vc["auto_renew"] = True
                    self._vip_auto_done = False
                else:
                    vc["auto_renew"] = False
                save_config(c)
            elif choice == "14":
                if not tc.get("auto_enabled", False):
                    rec = tc.get("recipients") or []
                    amt = tc.get("amount") or 0
                    if not rec or float(amt or 0) <= 0:
                        step_fail("先配置收款人和金额", "改 config.json 的 transfer.recipients / transfer.amount")
                        self._pause()
                        continue
                    msg = "开启后每日流程开头会给 %s 转 %s 金粒（每天最多 %s 次）。确定开启？" % (
                        "、".join(map(str, rec[:3])), amt, tc.get("max_per_day", 1))
                    if not ask_yn(msg, False):
                        continue
                    tc["auto_enabled"] = True
                else:
                    tc["auto_enabled"] = False
                save_config(c)
            elif choice == "15":
                cur_on = bool(sc.get("enabled", False) and sc.get("auto_bump", False))
                if not cur_on:
                    if not sc.get("bump_threads"):
                        step_fail("先配置要顶的主题", "改 config.json 的 shop.bump_threads（主题 URL 或 slug）")
                        self._pause()
                        continue
                    msg = "开启后会自动买顶贴卡（约 %s 金粒/张，每日预算 %s）并使用。确定开启？" % (
                        sc.get("bump_item_cost", 100), sc.get("bump_budget_per_day", 100))
                    if not ask_yn(msg, False):
                        continue
                    sc["enabled"] = True
                    sc["auto_bump"] = True
                else:
                    sc["auto_bump"] = False
                    if not sc.get("auto_highlight", False):
                        sc["enabled"] = False
                save_config(c)
            elif choice == "16":
                cur_on = bool(sc.get("enabled", False) and sc.get("auto_highlight", False))
                if not cur_on:
                    if not sc.get("highlight_threads"):
                        step_fail("先配置要高亮的主题", "改 config.json 的 shop.highlight_threads")
                        self._pause()
                        continue
                    msg = "开启后会自动买高亮卡（约 %s 金粒/张，每日预算 %s）并使用。确定开启？" % (
                        sc.get("highlight_item_cost", 500), sc.get("highlight_budget_per_day", 500))
                    if not ask_yn(msg, False):
                        continue
                    sc["enabled"] = True
                    sc["auto_highlight"] = True
                else:
                    sc["auto_highlight"] = False
                    if not sc.get("auto_bump", False):
                        sc["enabled"] = False
                save_config(c)
            elif choice == "17":
                try:
                    v = int(float(read_line("  统计账本时最多翻几页（1~30）：").strip() or "3"))
                    lk["max_pages"] = max(1, min(30, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "18":
                try:
                    v = int(float(read_line("  查我的排名最多翻几页（1~30）：").strip() or "6"))
                    cm["rank_max_pages"] = max(1, min(30, v))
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
            read_line()
        except (Exception, KeyboardInterrupt):
            pass

    # ---- 主循环 ----------------------------------------------------------
    def loop(self):
        """主循环入口：进入终端 raw 模式后运行主界面，退出时恢复终端属性。"""
        with raw_terminal():
            return self._loop_impl()

    def _loop_impl(self):
        """主循环实现：绘制主菜单、等待按键并分发菜单动作。

        行为：
            - 每次循环先调用 draw() 画一帧；
            - 有 Cookie 时按 ui.live_refresh_seconds 计算静默刷新时刻，
              到期后 refresh_quietly() 再重画，不按 refresh_seconds 空转重画；
            - q / esc 退出；↑↓ 或 k / j 移动菜单；1-9 直达对应菜单项并执行；
              r 重新 bootstrap 拉取最新数据；
            - 每个动作返回后重新读取轮询与刷新间隔。
        整个循环期间终端保持 raw，需要读整行的提示通过 read_line() 临时恢复
        回显与行缓冲。
        """
        self.bootstrap()
        if self.err == "no_cookie":
            if first_run_wizard(self):
                self.bootstrap()
        idx = 0

        def timing():
            """读取主循环轮询间隔与静默刷新间隔（秒），并套用最小值保护。"""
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
    """检查 PID 对应进程是否存活；Windows 用 OpenProcess + GetExitCodeProcess，POSIX 用 kill(pid, 0)。"""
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
        "next_signin_check": st.get("next_signin_check"),
        "last_daily": st.get("last_daily"),
        "last_signin_date": st.get("last_signin_date") or "",
        "last_error": st.get("last_error") or "",
    }


def normalize_hhmm(text):
    """把「8:5」「08:05」这类时间规范成 HH:MM；不是合法时刻返回空串。"""
    m = re.match(r"^\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*$", str(text or ""))
    if not m:
        return ""
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return ""
    return "%02d:%02d" % (h, mi)


def _min_of(hhmm):
    """「07:30」→ 450（从 0 点起的分钟数）；解析失败返回 0。"""
    norm = normalize_hhmm(hhmm)
    if not norm:
        return 0
    h, m = norm.split(":")
    return int(h) * 60 + int(m)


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


def next_signin_check_ts(cfg, base=None):
    """下一次零点前兜底签到检查的时间戳。

    signin.before_midnight 关闭时返回 0。fallback_time 默认 23:10，解析失败
    时按默认值处理，最晚截到 23:55；今天该时刻还没到就排今天，过了排明天。
    """
    sg = cfg.get("signin") or {}
    if not sg.get("before_midnight", True):
        return 0
    raw = normalize_hhmm(sg.get("fallback_time", "23:10")) or "23:10"
    mins = min(_min_of(raw), 23 * 60 + 55)
    now = base or datetime.now()
    target = now.replace(hour=mins // 60, minute=mins % 60,
                         second=random.randint(0, 59), microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()


def prepare_signin_check(cfg, state, now=None):
    """守护启动时安排兜底签到：今天还没记录就尽快补签，否则排下一个兜底时刻。

    只看 state 里的 last_signin_date，真正的签到状态由 run_signin_catchup
    请求首页确认；before_midnight 关闭时把 next_signin_check 置 0。
    """
    now = time.time() if now is None else float(now)
    sg = cfg.get("signin") or {}
    if not sg.get("before_midnight", True):
        state["next_signin_check"] = 0
        return 0
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    nxt = float(state.get("next_signin_check") or 0)
    if state.get("last_signin_date") != today:
        state["next_signin_check"] = now + random.randint(3, 8)
    elif not nxt or nxt < now - 60:
        state["next_signin_check"] = next_signin_check_ts(
            cfg, base=datetime.fromtimestamp(now))
    return state["next_signin_check"]


def run_signin_catchup(cfg, state, emit=None):
    """零点前兜底签到：当天还没签就补签一次。

    守护进程启动时若今天没有签到记录会立即调用，每天 fallback_time 再核对
    一次。以首页「今日签到已完成」为准：已签只记状态；未签提交签到表单并
    把结果写入 last_signin_date / last_signin_ts，同时在历史记录里追加一条
    带 catchup 标记的签到记录。WAF 与登录态异常原样上抛给调用方退避。
    """
    emit = emit or (lambda s: None)
    today = time.strftime("%Y-%m-%d")
    reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
    client = MineBBS(cfg)
    html, snap = fetch_home(client)
    now = int(time.time())
    if snap.get("signed"):
        state["last_signin_date"] = today
        state["last_signin_ts"] = now
        emit("兜底签到：今日已签到")
        client.sync_cookies()
        return {"checked": True, "already": True, "signed": False,
                "earned": 0.0, "wallet": snap.get("wallet"),
                "sign_count": snap.get("sign_count")}
    did, snap = do_signin(client, html, snap)
    state["last_signin_date"] = today
    state["last_signin_ts"] = now
    client.sync_cookies()
    if did:
        append_history({
            "ts": now, "date": today, "signed": True, "red_earned": 0.0,
            "deposited": 0.0, "deposit_after": None, "water": False,
            "vip_renewed": False, "transferred": False, "catchup": True,
        })
        emit(f"零点前补签成功 +{reward:g} 金粒 · 钱包 {fmt_money(snap.get('wallet'))}")
        return {"checked": True, "already": False, "signed": True,
                "earned": reward, "wallet": snap.get("wallet"),
                "sign_count": snap.get("sign_count")}
    return {"checked": True, "already": True, "signed": False,
            "earned": 0.0, "wallet": snap.get("wallet"),
            "sign_count": snap.get("sign_count")}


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
    """守护进程主体（`daemon run` 与 daemon_start 拉起的子进程都执行它）。

    启动阶段：
        检查是否已有存活实例，写入 daemon.pid，清理遗留的 daemon.stop，
        加载配置与状态；缺少或已过期的 next_daily / next_scan 按配置重排；
        通过 prepare_signin_check 安排零点前兜底签到：今天还没签到记录就
        几秒内补签一次，否则排到下一个 fallback_time。
    循环阶段：
        每 tick_seconds 秒比较一次时间戳：到 next_daily 执行每日流程，到
        next_signin_check 核对并补签（当天已签跳过网络请求），到
        next_scan 巡检红包，并按 online 配置发送在线心跳。
    异常处理：
        WAF、登录态失效与普通异常分别记录日志并写入 state.last_error，按
        配置的退避时间推后下一次任务；收到 daemon.stop 信号或 SIGTERM 后
        清理 PID 文件并退出。
    返回：
        int：已有存活实例时返回 1，正常退出返回 0。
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
    prepare_signin_check(cfg, state, now=now)
    save_state(state)
    daemon_log(f"守护进程启动 pid={os.getpid()} · 下次每日 {fmt_ts(state['next_daily'])}")
    if state.get("next_signin_check"):
        daemon_log(f"零点前兜底签到已开启 · 下次核对 {fmt_ts(state['next_signin_check'])}")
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
                        state["next_signin_check"] = next_signin_check_ts(cfg)
                        state["last_error"] = ""
                    except Exception:
                        state["next_daily"] = time.time() + 60 * float(_d_get(cfg, "retry_daily_minutes", 60))
                        raise
                elif now >= float(state.get("next_signin_check") or 0):
                    today = time.strftime("%Y-%m-%d")
                    if state.get("last_signin_date") == today:
                        daemon_log("兜底签到：今日已签，跳过")
                        state["next_signin_check"] = next_signin_check_ts(cfg)
                    else:
                        try:
                            rs = run_signin_catchup(cfg, state, emit=daemon_log)
                            daemon_log(
                                "兜底签到完成：%s · 累计 %s 次 · 钱包 %s" % (
                                    "补签 +%g" % rs.get("earned", 0) if rs.get("signed") else "今日已签",
                                    rs.get("sign_count", "?"), fmt_money(rs.get("wallet"))))
                            state["next_signin_check"] = next_signin_check_ts(cfg)
                            state["last_error"] = ""
                        except WafBlocked:
                            raise
                        except NotLoggedIn:
                            raise
                        except Exception as e:  # noqa
                            state["next_signin_check"] = time.time() + 10 * 60
                            daemon_log("兜底签到出错：" + str(e)[:80])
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
                        # 巡检后按 auto_deposit 把钱包闲钱存银行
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
                state["next_signin_check"] = time.time() + 60 * mins
                state["online_next"] = time.time() + 60 * mins
                save_state(state)
            except NotLoggedIn:
                mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                daemon_log(f"✗ 登录态失效，{mins:g} 分钟后再试（更新 Cookie 就能恢复）")
                state["last_error"] = "login：Cookie 失效"
                state["next_daily"] = time.time() + 60 * mins
                state["next_scan"] = time.time() + 60 * mins
                state["next_signin_check"] = time.time() + 60 * mins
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
    """在后台拉起守护进程并等待其就绪。

    先检查 daemon.pid 对应的进程是否存活，已运行则直接返回 0。清理
    daemon.stop 后以脱离终端的方式启动 `daemon run`：POSIX 使用
    start_new_session，Windows 优先 pythonw.exe + DETACHED_PROCESS。
    子进程标准输出和错误追加到 daemon.log，父进程立即关闭日志句柄。
    启动后按 daemon.start_timeout_seconds 轮询 PID 文件，就绪则打印 PID、
    下次每日任务与下次巡检时间并返回 0；超时返回 1 并提示查看日志。
    """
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
    try:
        subprocess.Popen(
            cmd,
            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=env, cwd=APP_DIR, **popen_kw,
        )
    finally:
        # 子进程已经继承日志 fd，父进程这份要关掉，否则每次 start 漏一个句柄
        try:
            logf.close()
        except Exception:
            pass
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
    """优雅停止守护进程。

    先确认 PID 对应进程存活；未运行时清理残留 daemon.pid 并返回 0。
    运行中时写入 daemon.stop 作为停止信号，在 daemon.stop_timeout_seconds
    内每 0.5 秒检查进程是否退出；超时后发送 SIGTERM 兜底。最后删除
    daemon.pid 与 daemon.stop，保证状态文件不残留。
    """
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
MIRROR_HOSTS = (
    "cdn.jsdelivr.net",
    "gcore.jsdelivr.net",
    "fastly.jsdelivr.net",
    "testingcf.jsdelivr.net",
)
# 兜底用的 @2 浮动标签；各节点对它的缓存更新时间不一致，只在取不到精确版本时使用
UPDATE_MIRRORS = tuple(
    "https://%s/gh/%s@2/minebbs_auto.py" % (host, REPO) for host in MIRROR_HOSTS
)


def _jsdelivr_latest_tag(timeout=6):
    """向 jsDelivr 元数据接口取最新发布版本（如 v2.6.1）；失败返回空串。

    镜像的 @2 浮动标签在不同节点上可能缓存着不同旧版本，直接比 @2 会漏掉
    新版本；改用精确版本标签（@vX.Y.Z）后四个节点返回同一份文件。
    """
    url = "https://data.jsdelivr.com/v1/packages/gh/" + REPO
    data = json.loads(_http_get_bytes(url, timeout=timeout, limit=512 * 1024).decode("utf-8"))
    versions = []
    for item in data.get("versions") or []:
        ver = str(item.get("version") or "") if isinstance(item, dict) else ""
        if re.match(r"^\d+\.\d+\.\d+$", ver):
            versions.append(ver)
    if not versions:
        return ""
    return "v" + max(versions, key=_ver_tuple)


def _update_candidates():
    """返回更新候选列表：(标签, URL)。精确版本镜像排在浮动标签前面。"""
    candidates = [("GitHub", UPDATE_ASSET)]
    try:
        tag = _jsdelivr_latest_tag()
    except Exception:  # noqa
        tag = ""
    if tag:
        for host in MIRROR_HOSTS:
            candidates.append((
                "jsDelivr %s @%s" % (host, tag),
                "https://%s/gh/%s@%s/minebbs_auto.py" % (host, REPO, tag),
            ))
    for i, url in enumerate(UPDATE_MIRRORS, 1):
        candidates.append(("镜像%d" % i, url))
    return candidates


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


AUTOSTART_TASK = "MineBBS-Auto"


def _autostart_kind():
    """当前平台的开机自启方式：schtasks / termux / systemd / launchd / unsupported。"""
    if os.name == "nt":
        return "schtasks"
    if os.environ.get("TERMUX_VERSION") or os.path.isdir("/data/data/com.termux/files/usr"):
        return "termux"
    if sys.platform.startswith("linux"):
        return "systemd"
    if sys.platform == "darwin":
        return "launchd"
    return "unsupported"


def _windows_autostart_command(script_path=None, python_exe=None):
    """Windows 计划任务要执行的命令行：优先 pythonw.exe，避免弹出控制台窗口。"""
    script_path = script_path or os.path.abspath(__file__)
    python_exe = python_exe or sys.executable
    pyw = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
    if os.path.exists(pyw):
        python_exe = pyw
    return '"%s" "%s" daemon run' % (python_exe, script_path)


def _schtasks_query():
    """用 schtasks /Query 查询 MineBBS-Auto 任务是否已注册；存在返回 True。"""
    exe = shutil.which("schtasks")
    if not exe:
        return False
    try:
        return subprocess.call([exe, "/Query", "/TN", AUTOSTART_TASK],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        return False


def _schtasks_enable():
    """创建登录触发的 Windows 计划任务；成功返回 True。"""
    exe = shutil.which("schtasks")
    if not exe:
        return False
    try:
        return subprocess.call([
            exe, "/Create", "/F", "/SC", "ONLOGON", "/TN", AUTOSTART_TASK,
            "/TR", _windows_autostart_command(),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        return False


def _schtasks_disable():
    """删除 Windows 计划任务；成功返回 True。"""
    exe = shutil.which("schtasks")
    if not exe:
        return False
    try:
        return subprocess.call([exe, "/Delete", "/TN", AUTOSTART_TASK, "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        return False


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
    """按自启类型返回对应的文件路径：Termux:Boot 脚本、systemd 单元或 launchd plist。"""
    if kind == "termux":
        return os.path.join(os.path.expanduser("~"), ".termux", "boot", "minebbs-auto.sh")
    if kind == "systemd":
        return os.path.join(os.path.expanduser("~"), ".config", "systemd", "user", "minebbs-auto.service")
    if kind == "launchd":
        return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "com.minebbs-auto.plist")
    return ""


def cmd_withdraw(args):
    """`withdraw 100` / `withdraw --all`：从银行取款回钱包。

    参数：
        args.amount: 取款金额；args.all 为 True 时取当前存款的整数部分。
        args.dry_run: 只解析银行页和取款表单并检查金额，不提交。
        args.yes: 确认提交；未带 --yes 且未带 --dry-run 时直接拒绝。
    行为：
        --all 先读银行页取 floor(存款)；--dry-run 不写历史；真正提交后
        record_withdraw() 向 history.jsonl 追加手动记录。
    返回：
        int 退出码：0 成功或跳过，1 参数 / 页面 / 执行失败，2 WAF 拦截。
    """
    cfg = load_config()
    if not args.yes and not args.dry_run:
        say("取款会把银行里的金粒放回钱包；确认请在命令后加 --yes（先用 --dry-run 检查也可以）")
        return 1
    if args.amount is None and not args.all:
        say("写金额或 --all，例如：withdraw 100 --yes / withdraw --all --yes")
        return 1
    if args.amount is not None and args.all:
        say("金额和 --all 二选一")
        return 1
    client = MineBBS(cfg)
    try:
        amount = args.amount
        if args.all:
            st, bh = client.get(bank_page_path(cfg))
            if is_waf(st, bh):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("银行页返回 HTTP %s" % st)
            bank = parse_bank(bh)
            if bank.get("deposit") is None:
                say("✗ 银行页没解析到当前存款")
                return 1
            amount = math.floor(float(bank["deposit"]))
            if amount <= 0:
                say("银行里没有可取的整数金粒（存款 %s）" % fmt_money(bank["deposit"]))
                return 0
        res = spin("取款 %s 金粒 …" % fmt_money(amount),
                   lambda: do_withdraw(client, cfg, amount, check_only=args.dry_run))
        client.sync_cookies()
        if not args.dry_run:
            record_withdraw(amount, res)
        if res.get("skipped"):
            say("跳过：" + str(res.get("reason") or ""))
            return 0
        if args.dry_run:
            say("✓ " + str(res.get("reason") or "检查通过"))
            say("  存款 %s · 钱包 %s（未提交）" % (fmt_money(res.get("deposit_before")), fmt_money(res.get("wallet_before"))))
            return 0
        say("✓ 已取款 %s 金粒 · 存款 %s → %s · 钱包 %s" % (
            fmt_money(res.get("withdrawn")), fmt_money(res.get("deposit_before")),
            fmt_money(res.get("deposit_after")), fmt_money(res.get("wallet_after"))))
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except ValueError as e:
        say("✗ " + str(e))
        return 1
    except Exception as e:  # noqa
        say(f"✗ 取款失败：{e}")
        return 1


def cmd_ledger(args):
    """`ledger [--pages N] [--csv] [--out 路径] [--json]`：金粒流水账本。

    翻取 /credits/transactions/ 至多 N 页（默认 ledger.max_pages），用
    summarize_ledger() 汇总总收入、总支出、净增、今日 / 本月、按事件与资源
    销售统计；--csv 时导出到 exports/ 或 --out 指定路径；--json 直接输出
    汇总、原始流水与 CSV 路径。返回 0 成功，2 WAF 拦截，1 其他错误。
    """
    cfg = load_config()
    client = MineBBS(cfg)
    try:
        rows = spin("翻金粒流水 …", lambda: fetch_transactions(client, cfg, max_pages=args.pages))
        client.sync_cookies()
        summ = summarize_ledger(rows, cfg)
        csv_path = None
        if args.csv:
            csv_path = export_ledger_csv(rows, cfg, args.out or None)
        if args.json:
            say(json.dumps({"summary": summ, "rows": rows, "csv": csv_path}, ensure_ascii=False, indent=2))
            return 0
        say("金粒账本：共 %d 条金粒流水" % summ["count"])
        say("  收入 %s · 支出 %s · 净 %+.2f" % (fmt_money(summ["total_in"]), fmt_money(summ["total_out"]), summ["net"]))
        say("  今日 +%s / -%s · 本月 +%s / -%s" % (
            fmt_money(summ["today_in"]), fmt_money(summ["today_out"]),
            fmt_money(summ["month_in"]), fmt_money(summ["month_out"])))
        if summ["by_event"]:
            say()
            say("按事件（前 8 个）：")
            for e in summ["by_event"][:8]:
                say("  %-12s %3d 笔  净 %+.2f" % (str(e["event"])[:12], e["count"], e["total"]))
        if summ["sales"]:
            say()
            say("资源销售（前 6 个）：")
            for x in summ["sales"][:6]:
                say("  %-24s %2d 笔  +%.2f 金粒" % (str(x["name"])[:24], x["count"], x["revenue"]))
        say()
        say("最近 7 天净收入：" + "  ".join(
            "%s %+.2f" % (d["date"][5:], d["net"]) for d in summ["recent7"]))
        if csv_path:
            say("已导出 CSV：" + csv_path)
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_rank(args):
    """`rank [--key brcb] [--me] [--json]`：查看排行榜或自己的排名。

    未指定 --key 时拉取全部配置榜单；带 --me 但未指定 --key 时优先选
    brcb（金粒榜），否则取返回的第一张榜，再按当前 UID 翻页查找我的排名。
    --json 原样输出 fetch_leaderboard() 的结果。
    """
    cfg = load_config()
    client = MineBBS(cfg)
    uid = cookie_uid(cfg)
    try:
        key = args.key
        res = fetch_leaderboard(client, cfg, rank_key=key, uid=uid if key else None)
        boards = res.get("boards") or {}
        if args.me and not key:
            chosen = "brcb" if "brcb" in boards else (next(iter(boards), None))
            if chosen:
                key = chosen
                res = fetch_leaderboard(client, cfg, rank_key=key, uid=uid)
        client.sync_cookies()
        if args.json:
            say(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if not boards:
            say("排行榜页没解析到榜单（可能页面改版或被限制）")
        for k, b in boards.items():
            say("%s（key=%s）" % (b.get("title") or k, k))
            for it in b.get("top", []):
                mark = "  ← 我" if uid and int(it.get("uid") or 0) == int(uid) else ""
                say("  #%-2d %-18s %s%s" % (it.get("rank", 0), str(it.get("name") or "")[:18],
                                            it.get("value") or "", mark))
        if key:
            my = res.get("my_rank")
            if my:
                say()
                say("我的 %s 排名：第 %s 名 · %s" % (my.get("title") or key, my.get("rank"), my.get("value") or ""))
            else:
                say()
                say("我的排名：" + (res.get("reason") or "没找到"))
        elif args.me and not uid:
            say("没从 Cookie 里读出 UID，没法查自己排名")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_vip(args):
    """`vip [--auto on|off] [--plan 套餐|升级ID] [--renew [--force] [--dry-run] --yes]`：VIP 状态与续费。

    --renew 不带 --dry-run 时会把手动续费结果写入 history.jsonl。
    """
    cfg = load_config()
    vc = cfg.setdefault("vip", {})
    if args.auto:
        vc["auto_renew"] = (args.auto == "on")
        save_config(cfg)
        say("VIP 自动续费：" + ("已开启" if vc["auto_renew"] else "已关闭") + "（配置已保存）")
    client = MineBBS(cfg)
    try:
        path = str(vc.get("upgrades_path") or "/account/upgrades")
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st >= 400:
            raise RuntimeError("兑换页返回 HTTP %s" % st)
        vip = parse_vip(html)
        rem = vip_reminder(vip, cfg)
        if args.json and not args.renew:
            say(json.dumps({"vip": vip, "reminder": rem, "auto_renew": vc.get("auto_renew", False)},
                           ensure_ascii=False, indent=2))
            client.sync_cookies()
            return 0
        say("VIP 状态：" + ("有效" if vip.get("active") else ("已过期" if vip.get("expired") else "未开通/没读到")))
        if vip.get("name"):
            say("  会员：" + vip["name"])
        if vip.get("expires_text"):
            days = vip.get("days_left")
            say("  到期：%s%s" % (vip["expires_text"], ("（剩 %d 天）" % days) if days is not None else ""))
        opts = vip.get("options") or []
        pref = getattr(args, "plan", None) or vc.get("preferred_plan")
        sel = pick_vip_option(vip, preferred=pref) if opts else None
        if len(opts) > 1:
            say("  可选套餐（%d 个）：" % len(opts))
            for o in opts:
                mark = "●" if sel is not None and o.get("name") == sel.get("name") \
                    and o.get("upgrade_id") == sel.get("upgrade_id") else "○"
                tags = []
                if o.get("purchased") or o.get("expires_ts") is not None:
                    tags.append("当前")
                if o.get("purchase_url"):
                    tags.append("可购")
                elif o.get("catalog"):
                    tags.append("公告价")
                else:
                    tags.append("无购买入口")
                say("    %s %s · %s · %s" % (
                    mark, o.get("name") or "未命名套餐", _vip_option_price_text(o), " / ".join(tags)))
        elif vip.get("cost") is not None:
            sel_price = _vip_option_price_text(sel) if sel else ""
            if not sel_price:
                sel_price = "%s 金粒/月" % fmt_money(vip["cost"])
            say("  续费价：" + sel_price)
        say("  页面有续费入口：" + ("是" if vip.get("renewable") else "否（到期后才出现）"))
        say("  自动续费：" + ("开启" if vc.get("auto_renew", False) else "关闭"))
        if rem:
            say("  提醒：" + rem)
        if args.renew:
            if not args.yes and not args.dry_run:
                say("续费会花金粒；确认请加 --yes（或先用 --dry-run 检查）")
                return 1
            r = spin("尝试续费 VIP …", lambda: do_vip_renew(
                client, cfg, force=args.force, dry_run=args.dry_run,
                option=(getattr(args, "plan", None) or None)))
            client.sync_cookies()
            if not args.dry_run:
                record_vip_renew(r, getattr(args, "plan", None) or "", r.get("cost"))
            if args.json:
                say(json.dumps(r, ensure_ascii=False, indent=2))
                return 0
            if args.dry_run and r.get("would_renew"):
                say("✓ 可以续费：%s（dry-run，未提交）" % r.get("purchase_url"))
                return 0
            if r.get("renewed"):
                say("✓ 续费成功：" + str(r.get("reason") or ""))
                return 0
            say("跳过/未续费：" + str(r.get("reason") or ""))
            return 0 if r.get("skipped") else 1
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_shop(args):
    """工具商店命令行入口。

    子命令：
      - list：读取 /tool-shop/，列出商品名称、价格、库存与售罄状态；
      - inventory：读取 /tool-shop/inventory/，列出背包道具、数量与到期时间；
      - cart：读取 /tool-shop/checkout，列出购物车条目、总金额与钱包；
      - clear：调用 remove_cart_items() 清空购物车；
      - buy <id> [--quantity N] [--yes]：不带 --yes 时只做只读预检并显示
        价格 / 数量 / 余额不足或不可售原因，带 --yes 才执行真实加购与结算。

    退出码：0 成功；1 未购买 / 购买失败 / 参数错误；2 被 WAF 拦截。
    --json 输出解析或购买结果的原始字典，便于脚本处理。
    """
    cfg = load_config()
    act = args.action or "list"
    client = MineBBS(cfg)
    try:
        if act in ("list", "inventory", "cart"):
            # 三个只读子命令各自对应一个页面路径，统一做 WAF 与 HTTP 状态检查。
            if act == "list":
                path = "/tool-shop/"
            elif act == "inventory":
                path = "/tool-shop/inventory/"
            else:
                path = "/tool-shop/checkout"
            st, html = client.get(path)
            if is_waf(st, html):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("页面返回 HTTP %s" % st)
            if act == "list":
                # 商品列表：名称、单价、库存、销量与状态。
                items = parse_shop_items(html)
                if args.json:
                    say(json.dumps(items, ensure_ascii=False, indent=2))
                    return 0
                say("工具商店（%d 件）：" % len(items))
                for it in items:
                    price = ("%g %s" % (it["price"], it["currency"])) if it.get("price") is not None \
                        else (it.get("status") or "暂不可购买")
                    extra = []
                    if it.get("stock"):
                        extra.append("库存 " + it["stock"])
                    if it.get("sold"):
                        extra.append("销量 " + it["sold"])
                    say("  #%-3s %-22s %s%s" % (it["id"], str(it.get("title") or "")[:22], price,
                                                ("  " + " · ".join(extra)) if extra else ""))
            elif act == "inventory":
                # 背包列表：数量字段为空时显示 ?，不猜测具体数量。
                inv = parse_inventory(html)
                if args.json:
                    say(json.dumps(inv, ensure_ascii=False, indent=2))
                    return 0
                if not inv:
                    say("背包是空的（或页面结构读不出来）")
                else:
                    say("背包（%d 件）：" % len(inv))
                    for it in inv:
                        extra = []
                        if it.get("expiry"):
                            extra.append("到期 " + it["expiry"])
                        say("  #%-3s %s x%s%s" % (it.get("id"), it.get("title"),
                                                   it.get("count") or "?",
                                                   ("  " + " · ".join(extra)) if extra else ""))
            else:
                # 购物车：逐项显示商品、数量、金额与规格，再显示合计与钱包。
                cart = parse_shop_checkout(html)
                if args.json:
                    say(json.dumps(cart, ensure_ascii=False, indent=2))
                    return 0
                if not cart["items"]:
                    say("购物车是空的")
                    return 0
                say("购物车（%d 件）：" % cart["count"])
                for it in cart["items"]:
                    if it.get("amount") is not None:
                        price = "%s %s" % (fmt_money(it["amount"]), it.get("currency") or "")
                    else:
                        price = "?"
                    extra = (" · " + it["variant"]) if it.get("variant") else ""
                    say("  #%-3s %s x%d  %s%s" % (
                        it.get("id"), it.get("title"), it.get("quantity") or 1, price, extra))
                if cart.get("total"):
                    say("总金额：" + " + ".join(
                        "%s %s" % (fmt_money(v), k) for k, v in cart["total"].items()))
                if cart.get("wallet"):
                    say("钱包：" + " · ".join(
                        "%s %s" % (k, fmt_money(v)) for k, v in cart["wallet"].items()))
            return 0
        if act == "clear":
            # 清空购物车传 keys=None；返回 ok=False 时退出码为 1。
            r = remove_cart_items(client, None)
            client.sync_cookies()
            if args.json:
                say(json.dumps(r, ensure_ascii=False, indent=2))
                return 0 if r.get("ok") else 1
            say(("✓ " if r.get("ok") else "✗ ") + str(r.get("message") or ""))
            return 0 if r.get("ok") else 1
        if act == "buy":
            if not args.item_id:
                say("用 shop buy <商品ID> [--quantity N] --yes")
                return 1
            raw_qty = getattr(args, "quantity", 1)
            try:
                qty = int(raw_qty if raw_qty is not None else 1)
            except (TypeError, ValueError):
                say("✗ 数量要是正整数")
                return 1
            if qty < 1:
                say("✗ 数量要大于等于 1")
                return 1
            # 不带 --yes 只做预检：输出商品名、数量、总价，以及不可售或余额不足
            # 的原因；不打开购买页、不提交任何 POST，统一返回 1 提醒需要确认。
            if not args.yes:
                r = do_buy_item(client, cfg, args.item_id, confirm=False, quantity=qty)
                cost = r.get("cost")
                if cost is None:
                    cost = r.get("price")
                price_txt = ("%s %s" % (fmt_money(cost), r.get("currency") or "")) if cost is not None else "?"
                if qty > 1 and r.get("price") is not None:
                    price_txt += "（%s × %d）" % (fmt_money(r["price"]), qty)
                say("要买的是：%s · 数量 %d · 价格 %s" % (
                    r.get("item") or ("商品 %s" % args.item_id), qty, price_txt))
                if r.get("stock"):
                    say("库存：" + str(r["stock"]))
                if r.get("available") is False:
                    say("当前不可购买：已售罄或已下架")
                elif r.get("stock_ok") is False:
                    say(str(r.get("message") or "库存不足"))
                elif r.get("balance_ok") is False:
                    say(str(r.get("message") or "余额不足"))
                else:
                    group = str(r.get("group") or "").strip()
                    if group and group not in ("无限制", "不限"):
                        say("注意：该道具仅限「%s」购买，无权限时结算会失败" % group)
                    limit = str(r.get("limit") or "").strip()
                    if limit:
                        say("限购：" + limit)
                    say("确认购买请加 --yes；会先加入购物车，再到付款台提交购买并从余额扣款")
                return 1
            # 带 --yes 才执行真实购买；do_buy_item 内部按「详情 → 加购 →
            # 付款台结算 → 背包 / 钱包核验」执行，并返回可读的 message。
            r = spin("购买商品 #%s …" % args.item_id,
                     lambda: do_buy_item(client, cfg, args.item_id, confirm=True, quantity=qty))
            client.sync_cookies()
            record_shop_buy(r, args.item_id, qty)
            if args.json:
                say(json.dumps(r, ensure_ascii=False, indent=2))
                return 0 if r.get("ok") else 1
            say(("✓ " if r.get("ok") else "✗ ") + str(r.get("message") or ""))
            return 0 if r.get("ok") else 1
        say("未知动作：" + act)
        return 1
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_transfer(args):
    """`transfer <用户名> <金额> [--message ...] [--yes]`：转金粒给站内用户。

    每次 --yes 转账无论成功失败都会记入 history.jsonl。
    """
    cfg = load_config()
    if not args.yes:
        say("转账会真实扣金粒；确认请在命令后加 --yes")
        return 1
    client = MineBBS(cfg)
    try:
        r = spin("给 %s 转账 …" % args.user, lambda: do_transfer(
            client, cfg, args.user, args.amount, message=args.message, confirm=True))
        client.sync_cookies()
        record_transfer(args.user, args.amount, r)
        if args.json:
            say(json.dumps(r, ensure_ascii=False, indent=2))
            return 0 if r.get("ok") else 1
        say(("✓ " if r.get("ok") else "✗ ") + str(r.get("message") or ""))
        return 0 if r.get("ok") else 1
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except ValueError as e:
        say("✗ " + str(e))
        return 1
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_community(args):
    """`community [--json]`：看提醒、私信、我的资源。"""
    cfg = load_config()
    client = MineBBS(cfg)
    try:
        data = spin("拉社区动态 …", lambda: fetch_community(client, cfg))
        client.sync_cookies()
        if args.json:
            say(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        say("未读提醒：%d 条" % len(data.get("alerts") or []))
        for a in data.get("alerts") or []:
            say("  · " + str(a.get("title") or a.get("text") or a)[:60])
        if data.get("errors", {}).get("alerts"):
            say("  （提醒页：" + data["errors"]["alerts"] + "）")
        say("私信：%d 条" % len(data.get("dms") or []))
        for d in data.get("dms") or []:
            say("  · " + str(d.get("title") or d.get("from") or d)[:60])
        if data.get("errors", {}).get("dms"):
            say("  （私信页：" + data["errors"]["dms"] + "）")
        res = data.get("resources") or []
        say("我的资源：%d 个" % len(res))
        for r in res[:20]:
            say("  · " + str(r.get("title") or "")[:40])
        if data.get("errors", {}).get("resources"):
            say("  （资源页：" + data["errors"]["resources"] + "）")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_report(args):
    """`report [--days 7] [--offline] [--save] [--json]`：最近 N 天收支与执行周报。

    参数：
        args.days: 统计窗口天数，钳制在 1–90，默认 7；
        args.offline: 只读 history.jsonl 与本地状态，不联网拉流水；
        args.save: 把文本周报写入 exports/ 并返回路径；
        args.json: 输出结构化 JSON。
    统计口径：
        每日流程只统计没有 kind=manual 的记录；手动买商品 / VIP 续费 / 转账 /
        取款按 action 分开汇总成功次数、失败次数与金额，取款按次数和合计
        金额展示；联网时额外合并金粒流水并按币种汇总。
    返回：
        0 输出成功；联网拉取失败时按命令实现返回对应非零退出码。
    """
    cfg = load_config()
    days = max(1, min(90, int(args.days or 7)))
    now = time.time()
    since = now - days * 86400
    recs = load_history(5000)
    picked = []
    for r in recs:
        ts0 = r.get("ts")
        try:
            if ts0 is not None and float(ts0) >= since:
                picked.append(r)
            elif ts0 is None and str(r.get("date") or "") >= time.strftime("%Y-%m-%d", time.localtime(since)):
                picked.append(r)
        except (TypeError, ValueError):
            continue
    # history.jsonl 同时保存每日流程记录（无 kind）和手动操作记录
    # （kind="manual"）；周报只把前者算作每日流程执行次数。
    runs = [r for r in picked if r.get("kind") != "manual"]
    manual = [r for r in picked if r.get("kind") == "manual"]
    manual_ok = [r for r in manual if r.get("ok")]
    manual_fail = [r for r in manual if not r.get("ok")]
    shop_ok = [r for r in manual_ok if r.get("action") == "shop_buy"]
    vip_ok = [r for r in manual_ok if r.get("action") == "vip_renew"]
    tr_ok = [r for r in manual_ok if r.get("action") == "transfer"]
    wd_ok = [r for r in manual_ok if r.get("action") == "withdraw"]
    wd_total = sum(float(r.get("amount") or 0) for r in wd_ok)
    lines = []
    lines.append("MineBBS 金粒管家 v%s · 最近 %d 天周报" % (VERSION, days))
    lines.append("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)))
    lines.append("")
    lines.append("每日流程：执行 %d 次 · 签到 %d 天 · 水楼 %d 次 · 红包 %d 个（+%.2f 金粒）" % (
        len(runs), sum(1 for r in runs if r.get("signed")),
        sum(1 for r in runs if r.get("water") and (r.get("water") or {}).get("ok")),
        sum(len(r.get("red_claimed") or []) for r in runs),
        sum(float(r.get("red_earned") or 0) for r in runs)))
    lines.append("自动存银行：累计 %.2f 金粒 · VIP 自动续费 %d 次 · 自动转账 %d 次" % (
        sum(float(r.get("deposited") or 0) for r in runs),
        sum(1 for r in runs if r.get("vip_renewed")),
        sum(1 for r in runs if r.get("transferred"))))
    lines.append("手动操作：共 %d 次（成功 %d · 失败 %d）" % (
        len(manual), len(manual_ok), len(manual_fail)))
    lines.append("  购物 %d 次（%s） · VIP 续费 %d 次（%s） · 转账 %d 次（%s） · 取款 %d 次（合计 %s 金粒）" % (
        len(shop_ok), _manual_spend_text(shop_ok),
        len(vip_ok), _manual_spend_text(vip_ok),
        len(tr_ok), _manual_spend_text(tr_ok),
        len(wd_ok), fmt_money(wd_total)))
    data = {"days": days, "runs": len(runs), "generated": now,
            "manual": {
                "count": len(manual), "ok": len(manual_ok), "failed": len(manual_fail),
                "shop_buy": len(shop_ok), "vip_renew": len(vip_ok),
                "transfer": len(tr_ok), "withdraw": len(wd_ok),
            }}
    if not args.offline:
        client = MineBBS(cfg)
        try:
            html, snap = fetch_home(client)
            lines.append("")
            lines.append("当前账户：%s · 钱包 %s 金粒 · 签到 %s · 累计 %s 次" % (
                snap.get("username") or "", fmt_money(snap.get("wallet")),
                "今日已签" if snap.get("signed") else "今日未签", snap.get("sign_count") or "?"))
            data["wallet"] = snap.get("wallet")
            rows = fetch_transactions(client, cfg)
            summ = summarize_ledger(rows, cfg)
            lines.append("账本（最近 %d 条金粒流水）：收入 %.2f · 支出 %.2f · 净 %+.2f" % (
                summ["count"], summ["total_in"], summ["total_out"], summ["net"]))
            lines.append("  今日净 %+.2f · 本月净 %+.2f" % (
                summ["today_in"] - summ["today_out"], summ["month_in"] - summ["month_out"]))
            if summ["sales"]:
                top = summ["sales"][0]
                lines.append("  最畅销资源：%s（%d 笔，+%.2f 金粒）" % (top["name"], top["count"], top["revenue"]))
            lines.append("  最近 7 天净收入：" + " ".join(
                "%s %+.2f" % (d["date"][5:], d["net"]) for d in summ["recent7"]))
            data["ledger"] = summ
            client.sync_cookies()
        except WafBlocked:
            lines.append("")
            lines.append("（联网部分被 WAF 拦住，只统计了本地历史；更新 cookie 后重试）")
            data["error"] = "waf"
        except Exception as e:  # noqa
            lines.append("")
            lines.append("（联网部分失败：%s；只统计了本地历史）" % str(e)[:50])
            data["error"] = str(e)[:80]
    text = "\n".join(lines)
    if args.json:
        say(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        say(text)
    if args.save:
        d = str((cfg.get("ledger") or {}).get("export_dir") or "exports")
        if not os.path.isabs(d):
            d = os.path.join(APP_DIR, d)
        try:
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "minebbs_report_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
            with open(path, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            say("已保存：" + path)
        except OSError as e:
            say("保存失败：" + str(e))
    return 0


def cmd_history(args):
    """`history [N] [--json]`：查看最近的每日流程与手动操作记录。

    N 限制在 1–200，默认 15；按时间从旧到新显示。每日流程记录汇总签到、
    红包、存银行和水楼结果；kind=manual 记录显示操作类型、成功标记与摘要，
    失败时附上原因。--json 输出 load_history() 的原始记录列表。
    """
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
    say("最近 %d 条记录（从旧到新）" % len(recs))
    manual_labels = {"shop_buy": "买商品", "vip_renew": "VIP 续费",
                     "transfer": "转账", "withdraw": "取款"}
    for r in recs:
        ts0 = r.get("ts")
        when = fmt_ts(ts0) if ts0 else (r.get("date") or "—")
        if r.get("kind") == "manual":
            label = manual_labels.get(r.get("action"), "手动操作")
            detail = str(r.get("summary") or label)
            if not r.get("ok") and r.get("message"):
                detail += "：" + str(r.get("message"))[:40]
            say("  " + when + "  手动 %s %s %s" % (
                label, "✓" if r.get("ok") else "✗", detail[:60]))
            continue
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
    """`update [--check] [--force]`：检查并安装新版本 minebbs_auto.py。

    候选来源由 _update_candidates() 生成：GitHub Release 直链、jsDelivr 精确
    版本节点与 @2 兜底。逐个下载字节内容后，_check_update_payload() 校验
    载荷声明版本与 VERSION 一致；低于当前版本的结果一律丢弃，--force 也不会
    接受旧版本。最终选择版本号最高的候选。
    返回：
        0 已是最新或更新成功；1 检查 / 下载 / 校验失败。命令会更新脚本自身，
        其他文件（配置、状态、安装脚本）保持不变。
    """
    say("当前版本  v" + VERSION)
    raw = None
    ver = ""
    last_err = ""
    best = None
    candidates = _update_candidates()
    for label, url in candidates:
        try:
            data = _http_get_bytes(url, timeout=20, limit=8 * 1024 * 1024)
            v = _check_update_payload(data)
        except Exception as e:  # noqa
            last_err = "%s：%s" % (label, e)
            continue
        if _ver_tuple(v) < _ver_tuple(VERSION):
            # 任何来源都不允许“更新”成更低版本（GitHub 旧 tag / 镜像缓存都一样）
            last_err = "%s 版本 v%s 比当前 v%s 旧" % (label, v, VERSION)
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
    """`autostart enable|disable|status`：配置开机自启。

    支持 Windows（计划任务）、Termux:Boot、Linux（systemd 用户服务）、
    macOS（launchd）；其他平台输出手动配置命令。
    """
    act = args.action or "status"
    kind = _autostart_kind()
    if kind == "unsupported":
        if act == "status":
            say("开机自启（手动配置）：未写入系统配置")
        else:
            say("当前平台通过启动脚本或 cron 配置开机自启，把下面的命令加入即可：")
        say("  cd %s && %s minebbs_auto.py daemon start"
            % (shlex.quote(APP_DIR), shlex.quote(sys.executable)))
        return 0 if act == "status" else 1
    label = {
        "schtasks": "Windows 计划任务（登录时）",
        "termux": "Termux:Boot",
        "systemd": "systemd 用户服务",
        "launchd": "launchd",
    }[kind]
    if kind == "schtasks":
        exists = _schtasks_query()
        if act == "status":
            say("开机自启（%s）：%s" % (label, "已配置" if exists else "未配置"))
            say("  任务名  " + AUTOSTART_TASK)
            return 0
        if act == "enable":
            if _schtasks_enable():
                say("✓ 已创建计划任务：" + AUTOSTART_TASK)
                say("  下次登录 Windows 时自动启动守护进程")
                return 0
            say("✗ 自动创建计划任务失败，可在任务计划程序里手动新建：")
            say("  操作：启动程序；触发：登录时")
            say("  程序：%s" % _windows_autostart_command().split('"')[1])
            say("  参数：\"%s\" daemon run" % os.path.abspath(__file__))
            say("  起始位置：%s" % APP_DIR)
            return 1
        if act == "disable":
            if _schtasks_disable() or not exists:
                say("✓ 已关闭开机自启" + ("" if exists else "（本来就没配置）"))
                return 0
            say("✗ 删除计划任务失败，可在任务计划程序里手动删除：" + AUTOSTART_TASK)
            return 1
        say("用法：autostart enable | disable | status")
        return 1
    path = _autostart_path(kind)
    exists = os.path.exists(path)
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
    """返回「YYYY-MM-DD HH:MM:SS」格式的本地时间字符串，用于命令行日志前缀。"""
    return time.strftime("%Y-%m-%d %H:%M:%S")


def cmd_run(args):
    """`run [--jitter] [--no-scan] [--no-water]`：执行一轮每日流程并保存历史。

    --jitter 先随机等待 0~900 秒；--no-scan / --no-water 跳过对应步骤。
    返回 0 成功，2 WAF 拦截，3 登录态失效，1 其他失败。
    """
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
    """`scan [--all]`：只执行一轮红包巡检并保存状态，巡检后按配置自动存银行。

    --all 做全量巡检：全部关键词搜索页 + 水区与补充版块历史页，跳过看过的主题，不限帖数
    与时间；普通模式按配置轮换搜索关键词并受单轮上限约束。
    输出翻帖数、领取数与金额；WAF 返回 2，登录失效返回 3。
    """
    cfg = load_config()
    state = load_state()
    full = bool(getattr(args, "all", False))
    try:
        client = MineBBS(cfg)
        label = "全量红包巡检 …" if full else "红包巡检 …"
        prog = {"text": ""}

        def scan_label():
            """返回带当前阶段说明的提示文本，供 spin 刷新显示。"""
            return label + (" " + prog["text"] if prog["text"] else "")

        rr = spin(scan_label, lambda: scan_red_packets(
            client, cfg, state, full=full,
            on_progress=lambda text: prog.__setitem__("text", text)))
        client.sync_cookies()
        save_state(state)
        say(f"翻帖 {rr.get('scanned', 0)} 个 · 领到 {len(rr.get('claimed', []))} 个 · +{rr.get('earned', 0):.2f} 金粒 · 用时 {rr.get('elapsed', 0)}s")
        if rr.get("queued"):
            say(f"队列剩余 {rr['queued']} 个候选，下次巡检继续")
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
    """`online [--beat]`：查看在线挂机状态，或立刻发送一次心跳。

    不带 --beat 时打印开关、模式、计划窗口、当前在线判断、心跳间隔、轮换
    路径与上次 / 下次心跳时间。带 --beat 时调用 do_online_beat()，成功后
    保存 state 并输出访问路径、累计次数与下次时间。
    返回：
        0 成功，1 心跳失败或普通错误，2 WAF 拦截，3 登录态失效。
    """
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
    """`status`：打印账户概览并以 0/1/2/3 返回状态。

    只读请求首页、银行页与个人主页，输出账号、签到、钱包、银行、本月奖励、
    在线时长与注册时间。WAF 返回 2，登录失效返回 3，其他异常返回 1；
    单个资料块解析失败不阻断其余字段输出。
    """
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
        red = red_claim_summary(state)
        if red["total_count"]:
            say("红包记录：今日 %d 个 +%s 金粒 · 近 7 天 %d 个 +%s 金粒" % (
                red["today_count"], fmt_money(red["today_amount"]),
                red["week_count"], fmt_money(red["week_amount"])))
        ds = daemon_status()
        say("守护进程：" + (f"运行中（pid {ds['pid']}，下次 {fmt_ts(ds['next_daily'])}）" if ds["running"] else "未运行"))
        sg_cfg = cfg.get("signin") or {}
        if sg_cfg.get("before_midnight", True):
            say(f"兜底签到：每日 {normalize_hhmm(sg_cfg.get('fallback_time', '23:10')) or '23:10'} 核对"
                + (f" · 下次 {fmt_ts(state.get('next_signin_check'))}" if ds["running"] and state.get("next_signin_check") else "")
                + (f" · 上次已签 {state.get('last_signin_date')}" if state.get("last_signin_date") else ""))
        else:
            say("兜底签到：未开启")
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
    """`cookie "..."` 校验并保存新 Cookie；`cookie --check` 只检查当前 Cookie。

    不传 raw 也没加 --check 时尝试从系统剪贴板读取（Termux 需 termux-api）。
    """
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
    raw = " ".join(args.raw).strip()
    if not raw:
        raw = read_clipboard()
        if raw:
            say("已从剪贴板读取 %d 个字符" % len(raw))
    pairs = App.parse_cookie_string(raw)
    if not pairs:
        say("没解析出 cookie，格式：xf_user=...; xf_session=...")
        return 1
    say("解析到 %d 项：%s" % (len(pairs), ", ".join(sorted(pairs.keys())[:6])))
    trial = copy.deepcopy(cfg)
    tc = dict(cfg.get("cookies") or {})
    tc.update(pairs)
    trial["cookies"] = tc
    try:
        client = MineBBS(trial)
        html, snap = fetch_home(client)
        client.sync_cookies()
        # 新旧 Cookie 相同时 sync_cookies 跳过写盘，这里显式保存一次
        save_config(trial)
        say(f"✓ Cookie 有效并已保存：{snap['username']}")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住：需要连 sl_jwt_session / sl-session 一起带上")
        return 2
    except NotLoggedIn:
        say("✗ 没登录成功：xf_user / xf_session 可能不对")
        return 3
    except Exception as e:  # noqa
        say(f"✗ 检查失败：{e}")
        return 1


def cmd_daemon(args):
    """`daemon start|stop|status|run|log`：守护进程控制入口。

    start / stop / run 分别转交 daemon_start() / daemon_stop() / daemon_run()；
    log 打印日志末尾 ui.log_lines 行；status 默认动作，输出运行状态、
    PID、下次每日 / 巡检 / 心跳时间与上次错误。
    """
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
    _cfg = load_config()
    if (_cfg.get("signin") or {}).get("before_midnight", True):
        say(f"兜底签到     每日 {normalize_hhmm((_cfg.get('signin') or {}).get('fallback_time', '23:10')) or '23:10'}"
            f" · 下次 {fmt_ts(ds.get('next_signin_check'))} · 上次已签 {ds.get('last_signin_date') or '未记录'}")
    say(f"上次每日任务  {fmt_ts(ds['last_daily'])}")
    if (load_config().get("online") or {}).get("enabled", True):
        st = load_state()
        say(f"下次在线心跳  {_fmt_clock(st.get('online_next'))} · 累计 {int(st.get('online_beats') or 0)} 次")
    if ds["last_error"]:
        say("上次出错  " + ds["last_error"])
    return 0


def _is_auth_error(text):
    """判断 state.last_error 或日志文本是否属于 WAF / 登录态失效提示，

    用于 doctor 输出针对性的排查建议；普通网络或页面错误返回 False。
    """
    s = str(text or "").lower()
    return s.startswith(("waf", "login")) or any(k in s for k in (
        "安全验证", "安全检测", "登录失效", "cookie 失效", "sl_jwt", "http 468"))


def _daemon_log_hint():
    """从 daemon.log 末尾 4KB 逆序查找最近一条包含 WAF、登录失效、错误或异常的日志行；

    文件不存在、读取失败或没有匹配行时返回空串。
    """
    if not os.path.exists(LOG_PATH):
        return ""
    try:
        size = os.path.getsize(LOG_PATH)
        with open(LOG_PATH, "rb") as f:
            f.seek(max(0, size - 4096))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    keys = ("waf", "安全验证", "安全检测", "http 468", "sl_jwt", "登录失效",
            "cookie 失效", "error", "traceback", "失败", "错误", "异常")
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s and any(k in s.lower() for k in keys):
            return s[:120]
    return ""


def doctor_report(online=False):
    """执行完整环境自检，返回 `(ok, lines)`。

    检查项：Python / 终端 / HTTP 后端 / 目录 / Cookie 基础信息；config.json
    与 state.json 是否可解析及权限是否 600；daemon.pid 是否残留；state 中的
    上次错误与 daemon.log 最近异常线索。online=True 时额外发一次只读首页请求，
    区分 WAF 拦截、Cookie 失效与普通网络错误。
    """
    c_state = _json_file_state(CONFIG_PATH)
    s_state = _json_file_state(STATE_PATH)
    state_data = {}
    if s_state["exists"] and s_state["valid"]:
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                state_data = d
        except Exception:
            state_data = {}
    ok, lines = env_report(quiet=True)
    # config.json：解析状态与权限（load_config 读取时会自动把过宽权限收紧到 600）。
    if not c_state["exists"]:
        lines.append("配置     config.json 未创建（首次运行会进入向导）")
    elif not c_state["valid"]:
        ok = False
        bak = _backup_broken_config()
        lines.append("配置     ✗ config.json 解析失败：%s%s" % (
            c_state["error"][:60],
            ("；已备份到 " + os.path.basename(bak)) if bak else ""))
    else:
        cur_mode = _file_mode(CONFIG_PATH)
        if _mode_too_open(cur_mode):
            ok = False
            lines.append("配置     ✗ config.json 权限 %s 过宽，应改成 600" % cur_mode)
        elif _mode_too_open(c_state["mode"]):
            lines.append("配置     ✓ config.json 可解析（权限 %s，已自动收紧为 600）" % c_state["mode"])
        else:
            lines.append("配置     ✓ config.json 可解析" + (
                ("（权限 %s）" % cur_mode) if cur_mode else ""))
    # state.json：损坏时 load_state() 会静默回退空状态，doctor 需要单独报出来。
    if not s_state["exists"]:
        lines.append("状态     state.json 未创建（首次运行后生成）")
    elif not s_state["valid"]:
        ok = False
        lines.append("状态     ✗ state.json 解析失败：%s（建议先改名备份，下次运行会按空状态重建）" % s_state["error"][:60])
    else:
        s_mode = _file_mode(STATE_PATH)
        if _mode_too_open(s_mode):
            ok = False
            lines.append("状态     ✗ state.json 权限 %s 过宽，应改成 600" % s_mode)
        else:
            lines.append("状态     ✓ state.json 可解析" + (("（权限 %s）" % s_mode) if s_mode else ""))
    # 守护进程 PID：文件存在但进程不在时提示清理残留文件。
    if not os.path.exists(PID_PATH):
        lines.append("守护进程 未启动（没有 daemon.pid）")
    else:
        pid = _read_pid()
        if pid is None:
            lines.append("守护进程 ! daemon.pid 内容无效，下次 daemon start 会自动覆盖")
        elif not _pid_ok(pid):
            lines.append("守护进程 ! 残留 daemon.pid（PID %d 已不存在，下次 daemon start 会自动覆盖）" % pid)
        else:
            lines.append("守护进程 ✓ 运行中（PID %d）" % pid)
    # 最近错误：只作为线索展示，不单凭历史记录判定失败；WAF / 登录类提示用
    # doctor --online 做当前状态复核。
    last_err = str(state_data.get("last_error") or "").strip()
    if last_err:
        if _is_auth_error(last_err):
            lines.append("上次错误 %s（WAF/登录线索：运行 doctor --online 复核，必要时更新 Cookie）" % last_err[:80])
        else:
            lines.append("上次错误 %s（上次任务记录，仅供参考）" % last_err[:80])
    else:
        hint = _daemon_log_hint()
        if hint:
            lines.append("日志线索 " + hint[:100])
    if online:
        cfg = load_config(quiet=True)
        if not cfg.get("cookies"):
            ok = False
            lines.append("在线检查 ✗ 未配置 Cookie，无法验证登录与 WAF 状态")
        else:
            try:
                client = MineBBS(cfg)
                _, snap = fetch_home(client)
                lines.append("在线检查 ✓ 登录有效（%s，钱包 %s 金粒）" % (
                    snap.get("username") or "未知", fmt_money(snap.get("wallet"))))
            except WafBlocked:
                ok = False
                lines.append("在线检查 ✗ 被 WAF 拦截（HTTP 468 或安全验证页）：请在浏览器完成验证后更新 Cookie")
            except NotLoggedIn:
                ok = False
                lines.append("在线检查 ✗ 登录失效：Cookie 已过期，请更新 Cookie")
            except Exception as e:  # noqa
                ok = False
                lines.append("在线检查 ✗ 请求失败：%s" % str(e)[:80])
    return ok, lines


def cmd_doctor(args):
    """`doctor`：环境自检；--online 额外发一次只读首页请求核对 Cookie / WAF。"""
    ok, lines = doctor_report(online=bool(getattr(args, "online", False)))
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


def _cfg_leaf_value(cfg, path):
    """按点号路径读取嵌套配置值，返回 (是否存在, 值)；路径中任一层不是字典或缺少该键时返回 (False, None)。"""
    node = cfg
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _parse_cfg_value(path, text, current=None):
    """把 config --set 的文本值按当前字段类型解析。

    bool 接受 true/false/1/0/yes/no/on/off/是/否/开/关；数字按 int 或 float
    转换；列表接受 JSON 数组（最多保留 200 项）或逗号分隔文本；其余按
    字符串处理。类型不匹配时抛 ValueError，由 cmd_config() 转为退出码 1。
    """
    raw = str(text).strip()
    if isinstance(current, bool):
        low = raw.lower()
        if low in ("1", "true", "yes", "on", "是", "开"):
            return True
        if low in ("0", "false", "no", "off", "否", "关"):
            return False
        raise ValueError("要 true / false")
    if isinstance(current, (int, float)) and not isinstance(current, bool):
        return type(current)(float(raw)) if isinstance(current, float) else int(float(raw))
    if isinstance(current, list):
        if raw.startswith("["):
            v = json.loads(raw)
            if not isinstance(v, list):
                raise ValueError("要列表，如 [1,2]")
            return v[:200]
        return [x.strip() for x in re.split(r"[,，]", raw) if x.strip()]
    if current is None:
        try:
            return json.loads(raw)
        except Exception:
            return raw
    return raw


def cmd_config(args):
    """`config [--set 键=值 ...] [--json]`：查看或修改当前生效配置。

    --set 可重复，格式为 KEY=VALUE；KEY 必须存在于 CONFIG_NOTES，拒绝修改
    cookies 及其子键，值按原字段类型解析（布尔、数字、列表、字典、字符串）。
    所有修改成功后一次性 save_config()。默认输出当前生效配置（含默认值合并）
    与逐项说明；--json 输出脱敏后的配置对象，Cookie 值不会出现在输出中。
    返回 0 成功，1 参数或键值非法。
    """
    cfg = load_config()
    sets = getattr(args, "set", None) or []
    if sets:
        changed = 0
        for expr in sets:
            if "=" not in expr:
                say("✗ 格式要是 键=值，例如：--set vip.auto_renew=true")
                return 1
            path, text = expr.split("=", 1)
            path = path.strip()
            if path == "cookies" or path.startswith("cookies."):
                say("✗ 不允许用 config --set 改 Cookie，请用 cookie 子命令或面板 [07]")
                return 1
            if path not in CONFIG_NOTES:
                say("✗ 不认识的配置项：%s（用 config 查看所有可改键）" % path)
                return 1
            ok, current = _cfg_leaf_value(cfg, path)
            if not ok:
                say("✗ 配置里找不到：%s" % path)
                return 1
            try:
                val = _parse_cfg_value(path, text, current)
            except Exception as e:  # noqa
                say("✗ %s 的值不对：%s" % (path, e))
                return 1
            node = cfg
            parts = path.split(".")
            for part in parts[:-1]:
                node = node[part]
            node[parts[-1]] = val
            say("已改 %s = %s" % (path, json.dumps(val, ensure_ascii=False)))
            changed += 1
        if changed:
            save_config(cfg)
            say("✓ 已保存到 %s" % CONFIG_PATH)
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
    """命令行入口：配置标准输出编码、解析子命令并分发处理函数。

    流程：
        1. Python 3.7+ 尝试 reconfigure UTF-8 输出；Windows + Python 3.6
           用 TextIOWrapper 包装 stdout，避免中文与框线字符编码失败。
        2. argparse 注册全部子命令（run / scan / deposit / water / online /
           status / history / cookie / update / autostart / daemon / doctor /
           withdraw / ledger / rank / vip / shop / transfer / community /
           report / config），--version 输出 VERSION。
        3. 无子命令时检查 stdin / stdout 都是 TTY：不是 TTY 则打印可用的一次性
           命令并返回 1；是 TTY 则启动 App().loop()，KeyboardInterrupt 时正常
           退出并返回 0。
        4. 有子命令时调用 args.func(args)，返回值转为进程退出码。
    返回：
        int 进程退出码。
    """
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

    p_scan = sub.add_parser("scan", help="只巡检红包（--all 全量搜索所有关键词页与历史页）")
    p_scan.add_argument("--all", action="store_true", help="全量巡检：遍历全部关键词搜索页、水区与补充版块历史页，只处理未检查过的主题，不限帖数与时间")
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

    p_hist = sub.add_parser("history", help="查看最近执行与手动操作记录")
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

    p_as = sub.add_parser("autostart", help="配置开机自启（Termux:Boot / systemd / launchd / Windows 任务计划）")
    p_as.add_argument("action", nargs="?", default="status", choices=["enable", "disable", "status"])
    p_as.set_defaults(func=cmd_autostart)

    p_dm = sub.add_parser("daemon", help="全自动守护进程")
    p_dm.add_argument("action", nargs="?", default="status",
                      choices=["start", "stop", "status", "run", "log"])
    p_dm.set_defaults(func=cmd_daemon)

    p_doc = sub.add_parser("doctor", help="环境自检")
    p_doc.add_argument("--online", action="store_true",
                       help="额外发一次只读首页请求，检查 Cookie 与 WAF 状态")
    p_doc.set_defaults(func=cmd_doctor)

    p_wd = sub.add_parser("withdraw", help="从银行取款回钱包（--yes 才提交）")
    p_wd.add_argument("amount", nargs="?", type=float, help="取多少金粒（整数）")
    p_wd.add_argument("--all", action="store_true", help="把银行存款取整全部取出")
    p_wd.add_argument("--dry-run", action="store_true", help="只检查金额，不提交")
    p_wd.add_argument("--yes", action="store_true", help="确认提交取款")
    p_wd.set_defaults(func=cmd_withdraw)

    p_ld = sub.add_parser("ledger", help="金粒账本：收支统计 / 资源销售 / 导出 CSV")
    p_ld.add_argument("--pages", type=int, default=None, help="最多翻几页流水（默认按配置）")
    p_ld.add_argument("--csv", action="store_true", help="导出 CSV")
    p_ld.add_argument("--out", default=None, help="CSV 输出路径（默认 exports/ 自动命名）")
    p_ld.add_argument("--json", action="store_true", help="输出 JSON")
    p_ld.set_defaults(func=cmd_ledger)

    p_rk = sub.add_parser("rank", help="看排行榜 / 查自己的排名")
    p_rk.add_argument("--key", default=None, help="榜单 key，如 brcb（金粒榜）")
    p_rk.add_argument("--me", action="store_true", help="查我在这张榜的排名（不写 --key 用金粒榜）")
    p_rk.add_argument("--json", action="store_true", help="输出 JSON")
    p_rk.set_defaults(func=cmd_rank)

    p_vp = sub.add_parser("vip", help="VIP 状态、自动续费开关、手动续费")
    p_vp.add_argument("--auto", choices=["on", "off"], default=None, help="开启/关闭自动续费并保存")
    p_vp.add_argument("--plan", default=None, help="续费指定套餐（套餐名或升级 ID；默认当前/最便宜可用套餐）")
    p_vp.add_argument("--renew", action="store_true", help="立刻尝试续费（要 --yes 或 --dry-run）")
    p_vp.add_argument("--force", action="store_true", help="忽略剩余天数阈值（仍需页面有购买入口）")
    p_vp.add_argument("--dry-run", action="store_true", help="只检查购买入口，不提交")
    p_vp.add_argument("--yes", action="store_true", help="确认花金粒续费")
    p_vp.add_argument("--json", action="store_true", help="输出 JSON")
    p_vp.set_defaults(func=cmd_vip)

    p_sh = sub.add_parser("shop", help="工具商店：list / inventory / cart / buy <id> / clear")
    p_sh.add_argument("action", nargs="?", default="list",
                      choices=["list", "inventory", "cart", "buy", "clear"])
    p_sh.add_argument("item_id", nargs="?", type=int, help="buy 时的商品 ID")
    p_sh.add_argument("--quantity", type=int, default=1, help="buy 时买几个（默认 1）")
    p_sh.add_argument("--yes", action="store_true", help="确认购买（会花货币）")
    p_sh.add_argument("--json", action="store_true", help="输出 JSON")
    p_sh.set_defaults(func=cmd_shop)

    p_tr = sub.add_parser("transfer", help="给站内用户转金粒（--yes 才提交）")
    p_tr.add_argument("user", help="收款用户名")
    p_tr.add_argument("amount", type=float, help="金额（金粒）")
    p_tr.add_argument("--message", default=None, help="附言")
    p_tr.add_argument("--yes", action="store_true", help="确认转账")
    p_tr.add_argument("--json", action="store_true", help="输出 JSON")
    p_tr.set_defaults(func=cmd_transfer)

    p_cm = sub.add_parser("community", help="提醒 / 私信 / 我的资源")
    p_cm.add_argument("--json", action="store_true", help="输出 JSON")
    p_cm.set_defaults(func=cmd_community)

    p_rp = sub.add_parser("report", help="最近 N 天收支 / 执行周报")
    p_rp.add_argument("--days", type=int, default=7, help="统计最近多少天（默认 7）")
    p_rp.add_argument("--offline", action="store_true", help="只看本地历史，不联网")
    p_rp.add_argument("--save", action="store_true", help="同时保存成文本文件（exports/）")
    p_rp.add_argument("--json", action="store_true", help="输出 JSON")
    p_rp.set_defaults(func=cmd_report)

    p_cfg = sub.add_parser("config", help="查看或修改生效配置（config --set 键=值）")
    p_cfg.add_argument("--json", action="store_true", help="输出 JSON（Cookie 已脱敏）")
    p_cfg.add_argument("--set", action="append", default=None, metavar="KEY=VALUE",
                       help="修改一项配置并保存，可重复；如 --set vip.auto_renew=true")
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