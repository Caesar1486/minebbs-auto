#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""账户中心（6 分页看板）离线 UI 测试，需要 pyte：

    python3 tests/ui_account_center_test.py

1. 6 个分页都能画出来：总览 / 账本 / VIP / 社区 / 排行 / 商店，不丢关键信息；
2. 48x40 终端下随机敲 300 次键（切页/刷新/换榜/乱按）不崩、没有 Traceback、能退出；
3. 40x24 小终端：每个框线行宽度不超过终端列数（不折行、不撑破边框）；
4. 总览页自动刷新：live_refresh_seconds=1.2 秒，跑 3.5 秒应刷新 2~4 次；
5. 账户中心动作键：v 开关自动续费（要二次确认）、c 导出 CSV、数字 + 回车换榜、
   b 买商品（确认 + 调用 do_buy_item）、d 存银行 都能走通。
"""
import json
import os
import re
import sys
import time

try:
    import pyte
    _ = pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ui_stability_test import run_pty, screen_from  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FIXTURES = r'''
import copy, json, re, sys, time
import minebbs_auto as ma

HOME = {"username": "忧渊(老婆控)", "signed": True, "signed_count": 349,
        "sign_count": 7, "month_reward": 350.0, "wallet": 196.92,
        "diamonds": 0, "crystals": 15, "alerts_unread": 1, "pm_unread": 0}
BANK = {"deposit": 4967.0, "rate": 0.05, "last_interest": "2026/12/26， 11:44"}
PROFILE = {"online": "2 日 6 时 34 分", "joined": "2024/09/23",
           "messages": "65", "resources": "12", "likes": "7"}
_vip_future = int(time.time()) + 2 * 86400
VIP = {"active": True, "name": "兑换月度会员", "expires_ts": _vip_future,
       "expires_text": time.strftime("%Y/%m/%d %H:%M", time.localtime(_vip_future)),
       "days_left": 2, "expired": False,
       "cost": 1000, "upgrade_id": 1, "purchase_url": None, "renewable": False}
BANK_HTML = ('<dl><label>当前存款</label></dt><dd>4,967.00 金粒</dd>'
             '<label>每日利息</label><dd>0.05%</dd></dl>')
SHOP = ('<div class="itemList-item structItem"><a href="/tool-shop/17/">金粒顶贴卡</a>'
        '<a href="/tool-shop/17/purchase">100 金粒</a><dl><dt>库存</dt><dd>9</dd>'
        '<dt>销量</dt><dd>3</dd></dl></div>'
        '<div class="itemList-item structItem"><a href="/tool-shop/9/">蓝色高亮卡</a>'
        '<a href="/tool-shop/9/purchase">500 金粒</a></div>')
TX5 = [
    {"event": "bonus", "amount": 20.5, "time": "2026-12-26 12:00", "ts": time.time(),
     "currency": "金粒", "trigger": "", "desc": "", "url": "", "key": "bonus", "id": "1"},
    {"event": "daily_clock", "amount": 50.0, "time": "2026-12-26 08:00", "ts": time.time() - 3600,
     "currency": "金粒", "trigger": "", "desc": "", "url": "", "key": "daily_clock", "id": "2"},
    {"event": "出售资源", "amount": 30.0, "time": "2026-12-25 09:00", "ts": time.time() - 86400,
     "currency": "金粒", "trigger": "买家", "desc": "出售了 VeinMiner｜连锁采集",
     "url": "", "key": "mjrcp-sell_resource", "id": "3"},
    {"event": "存入银行", "amount": -196.92, "time": "2026-12-25 08:00", "ts": time.time() - 90000,
     "currency": "金粒", "trigger": "", "desc": "", "url": "", "key": "dbshop-bank-input", "id": "4"},
    {"event": "bonus", "amount": 8.8, "time": "2026-12-24 12:00", "ts": time.time() - 2 * 86400,
     "currency": "金粒", "trigger": "", "desc": "", "url": "", "key": "bonus", "id": "5"},
]
COMMUNITY = {
    "alerts": [{"title": "有人回复了你的主题", "time": "10 分钟前", "unread": True},
               {"title": "你的主题被点赞", "time": "昨天", "unread": False}],
    "dms": [{"title": "测试私信会话", "time": "昨天 12:00", "unread": True}],
    "resources": [{"title": "VeinMiner｜连锁采集", "href": "/resources/veinminer.101/"},
                  {"title": "Wisp 移动光源", "href": "/resources/wisp.102/"}],
    "errors": {},
}
RANK = {
    "boards": {
        "brcb": {"key": "brcb", "title": "金粒榜", "href": "/members/?key=brcb", "top": [
            {"rank": 1, "uid": 1, "name": "Alice", "value": "12,000 金粒"},
            {"rank": 2, "uid": 136214, "name": "忧渊(老婆控)", "value": "8,000 金粒"}]},
        "most_messages": {"key": "most_messages", "title": "发帖榜", "href": "/members/?key=most_messages",
                          "top": [{"rank": 1, "uid": 2, "name": "Bob", "value": "300"}]},
    },
    "rank_key": "brcb", "my_rank": {"rank": 2, "name": "忧渊(老婆控)", "value": "8,000 金粒",
                                    "key": "brcb", "title": "金粒榜"},
    "pages_checked": 1, "reason": "",
}
'''

BASE = FIXTURES + r'''
app = object.__new__(ma.App)
app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
app.cfg["cookies"] = {"xf_user": "136214%2Cabc"}
app.cfg["ui"]["live_refresh_seconds"] = 600
app.snap = copy.deepcopy(HOME)
app.bank = copy.deepcopy(BANK)
app.profile = copy.deepcopy(PROFILE)
app.vip = copy.deepcopy(VIP)
app.state = {}
app.err = None
app.notice = ""
app.community = None
app._vip_auto_done = False
app.last_live = 0.0

STATS = {"home": 0, "deposit": 0, "buy": [], "export": 0, "saved": 0, "rank": 0}
VIP_HTML = ('<div class="block">已购买升级资格'
            '<label class="formRow-label">兑换月度会员</label>'
            '<dfn class="formRow-hint">续费 1,000 金粒 / 月</dfn>'
            '过期：<time data-timestamp="%d">%s</time></div>') % (int(VIP["expires_ts"]), VIP["expires_text"])
ROUTES = {"/tool-shop/": (200, SHOP), "/tool-shop/inventory/": (200, ""),
          "/account/upgrades": (200, VIP_HTML)}
app.client = type("FC", (), {
    "get": lambda self, path: ROUTES.get(path, (200, "")),
    "sync_cookies": lambda self: None,
})()

def _fetch_home(cli):
    STATS["home"] += 1
    return "", copy.deepcopy(HOME)

ma.fetch_home = _fetch_home
ma.fetch_profile = lambda cli, cfg: copy.deepcopy(PROFILE)
ma.get_transactions = lambda cli, cfg: copy.deepcopy(TX5[:3])
ma.fetch_transactions = lambda cli, cfg, **kw: copy.deepcopy(TX5)
ma.fetch_community = lambda cli, cfg: copy.deepcopy(COMMUNITY)
def _fetch_leaderboard(cli, cfg, rank_key=None, uid=None, boards=None, search_rank=True):
    # 统计真正需要联网的调用：拉榜单首页（boards=None）或翻页查排名（search_rank=True）；
    # 换榜时传 boards 且 search_rank=False 只是读缓存。
    if boards is None or search_rank:
        STATS["rank"] += 1
    key = rank_key or "brcb"
    res = copy.deepcopy(RANK)
    res["rank_key"] = key
    if key != "brcb":
        res["my_rank"] = None
        if search_rank:
            res["pages_checked"] = 2
            res["reason"] = "翻了 2 页没找到，可能未进前 20 名"
        else:
            res["reason"] = "未进前 5（按 m 查我的排名）"
    return res

ma.fetch_leaderboard = _fetch_leaderboard
ma.daemon_status = lambda: {"running": False, "pid": 0, "next_scan": None, "next_daily": None}
ma.load_history = lambda n=1: []
ma.load_state = lambda: {}
ma.save_config = lambda cfg: STATS.__setitem__("saved", STATS["saved"] + 1)

def _do_deposit(client, cfg, force=False):
    STATS["deposit"] += 1
    return {"deposited": 10.0, "deposit_after": 4977.0, "wallet_after": 186.92, "rate": 0.05}

ma.do_deposit = _do_deposit
ma.do_buy_item = lambda client, cfg, item_id, confirm=False, quantity=1: (
    STATS["buy"].append([int(item_id), bool(confirm)]) or
    {"ok": True, "message": "购买成功", "item": "金粒顶贴卡", "price": 100, "currency": "金粒"})
ma.export_ledger_csv = lambda rows, cfg, path=None: (
    STATS.__setitem__("export", STATS["export"] + 1) or "/tmp/fake_ledger.csv")

app._auto_sweep_bank = lambda: None
app._fetch_vip = lambda: None
app._reload_after_vip = lambda: None
app._apply_bank_result = lambda bk: None
'''

TAIL = r'''
print("STATS=%s" % json.dumps(STATS, ensure_ascii=False))
print("ACCOUNT_DONE")
'''


def build_code(keys, extra="", answers=None, live=None):
    parts = [BASE]
    if live is not None:
        parts.append('app.cfg["ui"]["live_refresh_seconds"] = %s\n' % live)
    parts.append("KEYS = %r\n" % list(keys))
    if answers is not None:
        parts.append('import builtins\n_ANS = %r\ndef _fake_input(prompt=""):\n'
                     '    return _ANS.pop(0) if _ANS else ""\n'
                     'builtins.input = _fake_input\n' % list(answers))
    parts.append('''
def _fast_key(timeout=None):
    return KEYS.pop(0) if KEYS else "q"
ma.read_key = _fast_key
''')
    parts.append(extra)
    parts.append("app.action_overview()\n")
    parts.append(TAIL)
    return "".join(parts)


def keys_width(s):
    """和程序同一套显示宽度（简化版，够检查框线用）。"""
    import unicodedata
    n = 0
    for ch in s:
        n += 0 if unicodedata.category(ch) in ("Mn", "Me", "Cf") else (
            2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1)
    return n


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) 逐页展示的关键内容
    tabs = [
        ("1", ["账户", "动态", "最近金粒流水", "忧渊(老婆控)", "银行", "4,967.00",
               "VIP", "2天", time.strftime("%m/%d %H:%M", time.localtime(int(time.time()) + 2 * 86400)).lstrip("0").replace("/0", "/"), "提醒 1", "私信 0"]),
        ("2", ["汇总", "按事件汇总", "资源销售", "流水明细", "VeinMiner", "净增"]),
        ("3", ["VIP 会员", "有效中", "兑换月度会员", "套餐价", "自动续费", "说明"]),
        ("4", ["提醒（最近", "有人回复了你的主题", "私信（最近", "测试私信会话",
               "我的资源", "Wisp 移动光源"]),
        ("5", ["排行榜", "金粒榜", "Alice", "12,000 金粒", "我的排名", "第 2 名"]),
        ("6", ["在售商品", "金粒顶贴卡", "100.00 金粒", "蓝色高亮卡", "500.00 金粒", "提示"]),
    ]
    for tab, needles in tabs:
        raw, rc = run_pty(build_code([tab, "q"]), 34, 48, timeout=15)
        scr = screen_from(raw, 34, 48)
        check(rc == 0, "分页 %s 退出码 %s" % (tab, rc))
        check("Traceback" not in raw, "分页 %s 出现 Traceback" % tab)
        check("ACCOUNT_DONE" in raw, "分页 %s 没正常结束" % tab)
        for needle in needles:
            check(needle in scr, "分页 %s 屏幕缺少：%s" % (tab, needle))
    print("[1] 6 个分页关键内容检查完成")

    # 2) 300 次随机按键压力：不崩、不残留 Traceback、能退出
    keys = ["1", "2", "3", "4", "5", "6", "r", "right", "left", "down", "up",
            "k", "j", "x", "1", "5", "down", "2", "r"] * 16
    raw, rc = run_pty(build_code(keys, live=None), 30, 44, timeout=30)
    scr = screen_from(raw, 30, 44)
    check(rc == 0, "300 键压力退出码 %s" % rc)
    check("Traceback" not in raw, "300 键压力出现 Traceback")
    check("ACCOUNT_DONE" in raw, "300 键压力没走到结束")
    print("[2] 300 次随机按键：rc=%s，ACCOUNT_DONE=%s" % (rc, "ACCOUNT_DONE" in raw))

    # 3) 40x24 小终端：框线行宽度不超过 40（不折行）
    raw, rc = run_pty(build_code(["1", "2", "3", "4", "5", "6", "q"]), 24, 40, timeout=20)
    scr = screen_from(raw, 24, 40)
    check(rc == 0, "小终端退出码 %s" % rc)
    bad = []
    for ln in scr.splitlines():
        s = ln.rstrip()
        if s and (s.startswith("  ╭") or s.startswith("  │") or s.startswith("  ╰")):
            bad.append((keys_width(s), s))
    too_wide = [b for b in bad if b[0] > 40]
    check(not too_wide, "小终端有框线超过 40 列：%r" % too_wide[:3])
    print("[3] 40x24 小终端框线：共 %d 行，超宽 %d 行" % (len(bad), len(too_wide)))

    # 4) 自动刷新：live=1.2s，跑 3.5 秒
    live_extra = r'''
LIVE_START = time.time()
def _tick_key(timeout=None):
    time.sleep(0.12)
    if time.time() - LIVE_START > 3.5:
        return "q"
    return None
ma.read_key = _tick_key
'''
    raw, rc = run_pty(build_code([], extra=live_extra, live=1.2), 30, 44, timeout=15)
    m = re.search(r"STATS=(\{.*?\})", raw)
    stats = json.loads(m.group(1)) if m else {}
    home_calls = int(stats.get("home", -1))
    check(rc == 0, "自动刷新退出码 %s" % rc)
    check(2 <= home_calls <= 5, "自动刷新次数异常：home_calls=%s（应 2~5）" % home_calls)
    check("Traceback" not in raw, "自动刷新出现 Traceback")
    print("[4] 自动刷新 live=1.2s / 3.5s：home_calls=%s rc=%s" % (home_calls, rc))

    # 5) 动作键：v 开关自动续费、c 导出、数字 + 回车换榜、d 存银行、b 买商品
    #    ask_yn 被 patch 成 True，input 给 "17" / "y"
    extra = r'''
ma.ask_yn = lambda prompt, default=True: True
app._pause = lambda: None
'''
    raw, rc = run_pty(build_code(
        ["3", "v", "v", "2", "c", "5", "3", "enter", "home", "d", "6", "b", "q"],
        extra=extra, answers=["17", "y"]), 36, 48, timeout=20)
    scr = screen_from(raw, 36, 48)
    m = re.search(r"STATS=(\{.*?\})", raw)
    stats = json.loads(m.group(1)) if m else {}
    check(rc == 0, "动作键退出码 %s" % rc)
    check("Traceback" not in raw, "动作键出现 Traceback")
    check(stats.get("saved") == 2, "v 开关自动续费应保存 2 次，实际 %s" % stats.get("saved"))
    check(stats.get("export") == 1, "c 导出 CSV 应调用 1 次，实际 %s" % stats.get("export"))
    check(stats.get("deposit") == 1, "d 存银行应调用 1 次，实际 %s" % stats.get("deposit"))
    check(stats.get("buy") == [[17, False], [17, True]],
          "b 买商品应先只读核对再确认购买 17，实际 %s" % stats.get("buy"))
    plain_raw = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw)
    check("发帖榜" in plain_raw, "数字 3 + 回车应切到发帖榜")
    print("[5] 动作键：saved=%s export=%s deposit=%s buy=%s rc=%s" % (
        stats.get("saved"), stats.get("export"), stats.get("deposit"),
        stats.get("buy"), rc))

    if failures:
        print("✗ 账户中心 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ 账户中心 UI 测试全部通过")


if __name__ == "__main__":
    main()