#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.0 新功能离线测试（不联网）。

覆盖：
- VIP 状态解析 / 提醒 / 续费 / 启动自动续费
- 银行取款
- 金粒账本、资源销售统计、CSV 导出、多页流水去重
- 社区：提醒 / 私信 / 排行榜 / 我的资源
- 工具商店：商品解析、购买、自动顶贴/高亮与预算
- 转账与自动转账
- 配置 --set、Cookie 保存、首次向导不丢 Cookie
- 随机稳定性：宽度/裁剪/解析器对脏 HTML 的容错

运行：python3 -m pytest -q tests/test_v26.py
"""

import argparse
import builtins
import copy
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


# ---------------------------------------------------------------------------
# 夹具：尽量贴近 MineBBS 页面结构，字段名和真实站点保持一致
# ---------------------------------------------------------------------------

def bank_html(deposit, wallet=200.0, rate=0.05):
    """银行页夹具（parse_bank 认这几段文字）。"""
    return (
        '<dl><dt><label>当前存款</label></dt><dd>%s 金粒</dd>'
        '<dt><label>每日利息</label></dt><dd>%s%%</dd>'
        '<dt><label>上次收取：</label><time title="2026/12/26， 11:44">今天</time></dt>'
        '<dt> 金粒 </dt><dd> %s </dd></dl>'
    ) % ("{:,.2f}".format(deposit), rate, "{:,.2f}".format(wallet))


def vip_html(expires_ts=None, cost=1000, purchase=False, upgrade_id=1, active_block=True):
    """VIP 兑换页夹具。active_block=True 时带「已购买升级资格」区块。"""
    parts = []
    if active_block and expires_ts is not None:
        parts.append(
            '<div class="block">已购买升级资格'
            '<label class="formRow-label">兑换月度会员</label>'
            '<dfn class="formRow-hint">续费 %s 金粒 / 月</dfn>'
            '过期：<time data-timestamp="%s">2026/12/28 20:03</time>'
            '</div>' % ("{:,.0f}".format(cost), int(expires_ts))
        )
    if not active_block:
        parts.append('<div>月度会员 %s 金粒 / 月</div>' % "{:,.0f}".format(cost))
    if purchase:
        parts.append('<a href="/account/upgrades/%d/purchase">续费会员</a>' % upgrade_id)
    return "".join(parts)


def tx_html(rows):
    """金粒流水页夹具。rows: [(event, amount_text, time_text, key, id, trigger, desc)]"""
    out = ['<table><tr class="dataList-row dataList-row--header"><td>标题</td></tr>']
    for ev, amt, tm, key, tid, trigger, desc in rows:
        out.append(
            '<tr class="dataList-row">'
            '<td><a href="/credits/transactions/%s.%s">%s</a>'
            '<span class="dataList-secondRow"> %s </span></td>'
            '<td>%s</td><td></td><td>%s</td><td></td><td>%s</td></tr>'
            % (key, tid, ev, tm, amt, trigger, desc)
        )
    out.append("</table>")
    return "".join(out)


ALERTS_HTML = (
    '<ul>'
    '<li class="alert is-unread"><a href="/threads/demo.1/">有人回复了你的主题</a>'
    '<time title="10 分钟前">10 分钟前</time></li>'
    '<li class="alert"><a href="/threads/demo.2/">你的主题被点赞</a>'
    '<time title="昨天">昨天</time></li>'
    '</ul>'
)

DMS_HTML = (
    '<ul><li class="is-unread"><time title="昨天 12:00"></time>'
    '<a href="/direct-messages/hello.123/">测试私信会话</a></li>'
    '<li><a href="/direct-messages/world.456/">另一个会话</a></li></ul>'
)

LEADERBOARD_HTML = (
    '<li class="memberOverviewBlock">'
    '<a href="/members/?key=brcb">金粒榜</a>'
    '<ol class="memberOverviewBlock-list">'
    '<li><a class="username" href="/members/alice.1/">Alice</a>'
    '<div class="contentRow-extra">12,000 金粒</div></li>'
    '<li><a class="username" href="/members/youyuan.136214/">忧渊</a>'
    '<div class="contentRow-extra">8,000 金粒</div></li>'
    '</ol></li>'
    '<li class="memberOverviewBlock">'
    '<a href="/members/?key=most_messages">发帖榜</a>'
    '<ol class="memberOverviewBlock-list">'
    '<li><a class="username" href="/members/bob.2/">Bob</a>'
    '<div class="contentRow-extra">300</div></li>'
    '</ol></li>'
)

MEMBER_LIST_HTML = (
    '<ol class="memberOverviewBlock-list">'
    '<li><a class="username" href="/members/alice.1/">Alice</a>'
    '<div class="contentRow-extra">12,000 金粒</div></li>'
    '<li><a class="username" href="/members/youyuan.136214/">忧渊</a>'
    '<div class="contentRow-extra">8,000 金粒</div></li>'
    '<li><a class="username" href="/members/charlie.3/">Charlie</a>'
    '<div class="contentRow-extra">7,500 金粒</div></li>'
    '</ol><a class="pageNav-jump--next" href="?page=2">下一页</a>'
)

RESOURCES_HTML = (
    '<div><a href="/resources/veinminer.101/">VeinMiner｜连锁采集</a></div>'
    '<div><a href="/resources/wisp.102/">Wisp 移动光源</a></div>'
    '<div><a href="/resources/veinminer.101/">VeinMiner｜连锁采集</a></div>'
)

SHOP_HTML = (
    '<div class="itemList-item structItem">'
    '<a href="/tool-shop/17/">金粒顶贴卡</a>'
    '<a href="/tool-shop/17/purchase">100 金粒</a>'
    '<dl><dt>库存</dt><dd>9</dd><dt>销量</dt><dd>3</dd></dl></div>'
    '<div class="itemList-item structItem">'
    '<a href="/tool-shop/9/">蓝色高亮卡</a>'
    '<a href="/tool-shop/9/purchase">500 金粒</a></div>'
    '<div class="itemList-item structItem">'
    '<a href="/tool-shop/21/">钻石置顶卡</a>'
    '<a href="/tool-shop/21/purchase">2 钻石</a></div>'
)

ITEM_DETAIL_HTML = {
    17: (
        '<meta property="og:title" content="金粒顶贴卡">'
        '<a class="button button--purchase" href="/tool-shop/17/purchase">'
        '<i class="fa"></i> 100 金粒</a>'
    ),
    9: (
        '<meta property="og:title" content="蓝色高亮卡">'
        '<a class="button button--purchase" href="/tool-shop/9/purchase">'
        '<i class="fa"></i> 500 金粒</a>'
    ),
}

PURCHASE_HTML = (
    '<form action="/tool-shop/17/purchase" method="post">'
    '<input type="hidden" name="_xfToken" value="tokbuy" />'
    '<input name="quantity" value="" />'
    '<button type="submit">购买</button></form>'
)

THREAD_NO_FORM = "<html><body>主题正文，没有可用道具</body></html>"
THREAD_BUMP_FORM = (
    '<form action="/threads/demo.1/bump" method="post">'
    '<input type="hidden" name="_xfToken" value="tokbump" />'
    '<button type="submit">使用顶贴卡顶贴</button></form>'
)
THREAD_HIGHLIGHT_FORM = (
    '<form action="/threads/demo.1/highlight" method="post">'
    '<input type="hidden" name="_xfToken" value="tokhl" />'
    '<button type="submit">使用高亮卡高亮</button></form>'
)

TRANSFER_HTML = (
    '<form action="/credits/send-credit" method="post">'
    '<input type="hidden" name="_xfToken" value="toktr" />'
    '<input name="username" value="" />'
    '<input name="amount" value="" />'
    '<textarea name="message"></textarea>'
    '<button type="submit">发送</button></form>'
)

WITHDRAW_HTML = (
    '<form action="/tool-shop/bank/1/withdraw" method="post">'
    '<input type="hidden" name="_xfToken" value="tokwd" />'
    '<input type="number" name="points" value="0" />'
    '<button type="submit">取出</button></form>'
)


class FakeClient:
    """假客户端：按路径返回夹具，记录 POST 数据；支持路由为函数。"""

    def __init__(self, routes=None, posts=None):
        self.routes = routes or {}
        self.posts = posts or {}
        self.get_calls = []
        self.post_calls = []
        self.synced = 0

    def get(self, path):
        self.get_calls.append(path)
        if callable(self.routes):
            return self.routes(path)
        r = self.routes.get(path)
        if callable(r):
            return r(path)
        return r if r is not None else (404, "")

    def post(self, path, data=None, headers=None):
        self.post_calls.append((path, dict(data or {}), dict(headers or {})))
        if callable(self.posts):
            return self.posts(path, data, headers)
        r = self.posts.get(path)
        if callable(r):
            return r(path, data, headers)
        return r if r is not None else (404, "")

    def sync_cookies(self):
        self.synced += 1


class _Base(unittest.TestCase):
    """统一把 human_pause 换成空操作，避免测试里 sleep。"""

    def setUp(self):
        self._old_pause = ma.human_pause
        self._old_color = ma.COLOR
        ma.human_pause = lambda *a, **k: None
        ma.COLOR = False

    def tearDown(self):
        ma.human_pause = self._old_pause
        ma.COLOR = self._old_color


# ---------------------------------------------------------------------------
# 工具函数 / 宽度
# ---------------------------------------------------------------------------

class TestHelpers(_Base):
    def test_normalize_hhmm(self):
        self.assertEqual(ma.normalize_hhmm("7:30"), "07:30")
        self.assertEqual(ma.normalize_hhmm(" 08：05 "), "08:05")
        self.assertEqual(ma.normalize_hhmm("23:59"), "23:59")
        self.assertEqual(ma.normalize_hhmm("0:0"), "00:00")
        for bad in ("24:00", "99:99", "12:60", "abc", "", None, "12:3:4"):
            self.assertEqual(ma.normalize_hhmm(bad), "", bad)

    def test_min_of_uses_strict_validation(self):
        self.assertEqual(ma._min_of("07:30"), 450)
        self.assertEqual(ma._min_of("7:5"), 425)
        self.assertEqual(ma._min_of("99:99"), 0)
        self.assertEqual(ma._min_of("bad"), 0)

    def test_clean_text_strips_terminal_escape(self):
        raw = "\x1b[2J标题\x1b]0;title\x07\r\n\t危险\x00"
        got = ma.clean_text(raw)
        self.assertNotIn("\x1b", got)
        self.assertNotIn("\x00", got)
        self.assertNotIn("\n", got)
        self.assertIn("标题", got)
        self.assertIn("危险", got)

    def test_clip_keep_ansi_keeps_codes_and_width(self):
        red = ma.fg("这是一段很长的红色文字", (255, 0, 0)) if ma.COLOR else ""
        # 强制走颜色分支，直接拼 ANSI 串
        red = "\x1b[31m这是一段很长的红色文字\x1b[0m"
        out = ma.clip_keep_ansi(red, 8)
        self.assertIn("\x1b[", out)
        self.assertLessEqual(ma.dw(out), 8)
        self.assertEqual(out.count("\x1b[0m") >= 1, True)
        # 宽度足够时原样返回
        self.assertEqual(ma.clip_keep_ansi(red, 200), red)

    def test_hbox_never_overflows(self):
        ma.COLOR = True
        for width in (38, 44, 56):
            for n in range(0, 80):
                line = ma.fg("长" * n + "abc" * n, (10, 200, 100))
                box = ma.hbox("标题" * 20, [line, "短行"], width)
                for row in box.splitlines():
                    self.assertLessEqual(ma.dw(row), width + 2, (width, n, row))

    def test_pad_and_dw_consistent(self):
        for s in ("abc", "中文", "e\u0301", "a\u200bb", ""):
            self.assertEqual(ma.dw(ma.pad(s, 12)), 12)

    def test_random_fuzz_text_and_boxes(self):
        """随机生成 2000 条脏字符串：清理/宽度/裁剪/画盒都不抛异常、不超宽。"""
        import random
        rnd = random.Random(20261226)
        alphabet = (
            "abc中文测试"
            "\x1b[31m\x1b[0m\x1b]0;x\x07\r\n\t\x00"
            "e\u0301\u200b\u200d…😀"
        )
        for i in range(2000):
            s = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
            c = ma.clean_text(s)
            self.assertNotIn("\x1b", c)
            self.assertNotIn("\r", c)
            self.assertNotIn("\n", c)
            w = rnd.randint(1, 40)
            cl = ma.clip(c, w)
            self.assertLessEqual(ma.dw(cl), w)
            ka = ma.clip_keep_ansi("\x1b[32m" + c + "\x1b[0m", w)
            self.assertLessEqual(ma.dw(ka), w)
            self.assertGreaterEqual(ma.dw(ma.pad(c, w)), w)


# ---------------------------------------------------------------------------
# 解析器
# ---------------------------------------------------------------------------

class TestVip(_Base):
    def test_parse_vip_active_and_reminder(self):
        now = 1_800_000_000
        ts = int(now + 2 * 86400 + 3600)  # 剩 2 天多 1 小时 → 整天向下取整 2
        d = ma.parse_vip(vip_html(ts), now=now)
        self.assertTrue(d["active"])
        self.assertFalse(d["expired"])
        self.assertEqual(d["days_left"], 2)
        self.assertEqual(d["name"], "兑换月度会员")
        self.assertEqual(d["cost"], 1000)
        self.assertEqual(d["expires_ts"], ts)
        self.assertFalse(d["renewable"])
        self.assertEqual(ma.vip_reminder(d, ma.DEFAULT_CONFIG, now=now), "")
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["vip"]["remind_days"] = [3, 1]
        self.assertEqual(ma.vip_reminder(ma.parse_vip(vip_html(int(now + 86400 + 60)), now=now),
                                         cfg, now=now).count("1 天"), 1)
        self.assertIn("今天到期", ma.vip_reminder(ma.parse_vip(vip_html(int(now + 3600)), now=now),
                                                  cfg, now=now))

    def test_parse_vip_expired_and_purchase_entry(self):
        now = 1_800_000_000
        old = int(now - 100)
        d = ma.parse_vip(vip_html(old, purchase=True, upgrade_id=3), now=now)
        self.assertFalse(d["active"])
        self.assertTrue(d["expired"])
        self.assertEqual(d["days_left"], 0)
        self.assertTrue(d["renewable"])
        self.assertEqual(d["upgrade_id"], 3)
        self.assertEqual(d["purchase_url"], "/account/upgrades/3/purchase")
        rem = ma.vip_reminder(d, ma.DEFAULT_CONFIG, now=now)
        self.assertIn("已到期", rem)

    def test_parse_vip_empty_and_cost_fallback(self):
        self.assertFalse(ma.parse_vip("")["active"])
        self.assertIsNone(ma.parse_vip("")["expires_ts"])
        d = ma.parse_vip(vip_html(active_block=False, cost=1200))
        self.assertIsNone(d["expires_ts"])
        self.assertEqual(d["cost"], 1200)

    def test_do_vip_renew_success_and_dry_run(self):
        now = int(time.time())
        before = now + 86400  # 剩 1 天
        after = before + 30 * 86400
        pages = {"n": 0}

        def get(path):
            if path == "/account/upgrades":
                # 第一次给续费前，提交后再读取给续费后
                pages["n"] += 1
                ts = before if pages["n"] <= 1 else after
                return 200, vip_html(ts, purchase=True)
            if path == "/account/upgrades/1/purchase":
                return 200, ('<form action="/account/upgrades/1/purchase" method="post">'
                             '<input type="hidden" name="_xfToken" value="tokvip">'
                             '<button type="submit">购买</button></form>')
            return 404, ""

        cli = FakeClient(routes=get, posts={"/account/upgrades/1/purchase": (200, "购买成功")})
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["vip"]["auto_renew"] = True
        r = ma.do_vip_renew(cli, cfg, force=False, dry_run=True)
        self.assertTrue(r.get("would_renew"))
        self.assertFalse(r.get("attempted"))
        self.assertEqual(len(cli.post_calls), 0)

        pages["n"] = 0
        r2 = ma.do_vip_renew(cli, cfg, force=False)
        self.assertTrue(r2["renewed"])
        self.assertTrue(r2["attempted"])
        self.assertEqual(len(cli.post_calls), 1)
        self.assertEqual(cli.post_calls[0][1].get("_xfToken"), "tokvip")

    def test_do_vip_renew_no_entry_skips_without_post(self):
        now = int(time.time())
        cli = FakeClient(routes={"/account/upgrades": (200, vip_html(now + 3600, purchase=False))})
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_vip_renew(cli, cfg, force=True)
        self.assertFalse(r["renewed"])
        self.assertTrue(r["skipped"])
        self.assertIn("没有续费入口", r["reason"])
        self.assertEqual(cli.post_calls, [])

    def test_maybe_auto_renew_once_per_day_and_wallet_guard(self):
        now = int(time.time())
        pages = {"n": 0}

        def get(path):
            if path == "/account/upgrades":
                pages["n"] += 1
                ts = now + 86400 if pages["n"] <= 2 else now + 31 * 86400
                return 200, vip_html(ts, purchase=True)
            if path == "/account/upgrades/1/purchase":
                return 200, ('<form action="/account/upgrades/1/purchase" method="post">'
                             '<input type="hidden" name="_xfToken" value="t">'
                             '<button type="submit">买</button></form>')
            return 404, ""

        cli = FakeClient(routes=get, posts={"/account/upgrades/1/purchase": (200, "购买成功")})
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["vip"]["auto_renew"] = True
        cfg["vip"]["min_gold_reserve"] = 100
        state = {}
        # 钱包不够：不提交，并且记下今天已检查
        r = ma.maybe_auto_renew_vip(cli, cfg, state, wallet=500)
        self.assertFalse(r["renewed"])
        self.assertIsNone(r.get("attempted"))
        self.assertEqual(cli.post_calls, [])
        self.assertIn("vip_auto_last_date", state)
        # 同一天再调用：直接跳过
        pages["n"] = 0
        r2 = ma.maybe_auto_renew_vip(cli, cfg, state, wallet=9999)
        self.assertIn("今天已经检查过", r2["reason"])
        self.assertEqual(cli.post_calls, [])

        # 新的一天 + 钱包够：续费成功
        state2 = {}
        r3 = ma.maybe_auto_renew_vip(cli, cfg, state2, wallet=5000)
        self.assertTrue(r3["renewed"])
        self.assertEqual(len(cli.post_calls), 1)
        self.assertIn("vip_last_renew", state2)

    def test_maybe_auto_renew_waf_does_not_consume_day(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["vip"]["auto_renew"] = True
        cli = FakeClient(routes={"/account/upgrades": (468, '<div class="slg-title">challenge</div>')})
        state = {}
        with self.assertRaises(ma.WafBlocked):
            ma.maybe_auto_renew_vip(cli, cfg, state, wallet=5000)
        self.assertNotIn("vip_auto_last_date", state)


class TestWithdraw(_Base):
    def _client(self, deposit=4967.0, wallet=196.92):
        bank = {"deposit": deposit, "wallet": wallet, "form_ok": True}

        def get(path):
            if path == "/tool-shop/bank/":
                return 200, bank_html(bank["deposit"], bank["wallet"])
            if path == "/tool-shop/bank/1/withdraw":
                if not bank["form_ok"]:
                    return 200, "<html>没有表单</html>"
                return 200, WITHDRAW_HTML
            return 404, ""

        def post(path, data, headers):
            amt = float((data or {}).get("points") or 0)
            if bank["form_ok"] and path == "/tool-shop/bank/1/withdraw":
                bank["deposit"] -= amt
                bank["wallet"] += amt
                return 200, "操作成功"
            return 200, '<div class="blockMessage blockMessage--error">操作失败</div>'

        cli = FakeClient(routes=get, posts=post)
        return cli, bank

    def test_withdraw_check_only(self):
        cli, bank = self._client()
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_withdraw(cli, cfg, 100, check_only=True)
        self.assertFalse(r["skipped"])
        self.assertIn("可以取", r["reason"])
        self.assertEqual(bank["deposit"], 4967.0)
        self.assertEqual(cli.post_calls, [])

    def test_withdraw_success_updates_balances(self):
        cli, bank = self._client()
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_withdraw(cli, cfg, 100)
        self.assertEqual(r["withdrawn"], 100.0)
        self.assertEqual(bank["deposit"], 4867.0)
        self.assertAlmostEqual(bank["wallet"], 296.92)
        self.assertAlmostEqual(r["deposit_after"], 4867.0)
        self.assertAlmostEqual(r["wallet_after"], 296.92)
        self.assertEqual(cli.post_calls[0][1]["points"], "100")

    def test_withdraw_over_balance_and_bad_amount(self):
        cli, _ = self._client()
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_withdraw(cli, cfg, 99999)
        self.assertTrue(r["skipped"])
        self.assertIn("取不出", r["reason"])
        with self.assertRaises(ValueError):
            ma.do_withdraw(cli, cfg, 0)
        with self.assertRaises(ValueError):
            ma.do_withdraw(cli, cfg, 1.5)
        with self.assertRaises(ValueError):
            ma.do_withdraw(cli, cfg, "abc")

    def test_withdraw_form_missing_raises(self):
        cli, bank = self._client()
        bank["form_ok"] = False
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        with self.assertRaises(RuntimeError):
            ma.do_withdraw(cli, cfg, 100)


class TestLedger(_Base):
    def _rows(self):
        now = time.time()
        today = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
        yday = time.strftime("%Y-%m-%d %H:%M", time.localtime(now - 86400))
        rows = [
            {"event": "红包", "amount": 20.0, "currency": "金粒", "time": today, "ts": now},
            {"event": "每日签到", "amount": 50.0, "currency": "金粒", "time": today, "ts": now},
            {"event": "存入银行", "amount": -196.92, "currency": "金粒", "time": yday, "ts": now - 86400},
            {"event": "出售资源", "amount": 30.0, "currency": "金粒", "time": yday,
             "ts": now - 86400, "desc": "出售了 VeinMiner｜连锁采集"},
            {"event": "出售资源", "amount": 20.0, "currency": "金粒", "time": today,
             "ts": now, "desc": "出售了 Wisp 移动光源"},
            {"event": "红包", "amount": 5.0, "currency": "钻石", "time": today, "ts": now},
        ]
        return rows

    def test_summarize_ledger(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        rows = self._rows()
        s = ma.summarize_ledger(rows, cfg)
        self.assertEqual(s["count"], 5)  # 钻石那条不算金粒账本
        self.assertAlmostEqual(s["total_in"], 120.0)
        self.assertAlmostEqual(s["total_out"], 196.92)
        self.assertAlmostEqual(s["net"], -76.92)
        self.assertAlmostEqual(s["today_in"], 90.0)  # 20 红包 + 50 签到 + 20 出售资源
        self.assertAlmostEqual(s["today_out"], 0.0)
        self.assertEqual(len(s["recent7"]), 7)
        self.assertEqual(s["sales"][0]["name"], "VeinMiner｜连锁采集")
        self.assertEqual(s["sales"][0]["count"], 1)
        self.assertEqual(len(s["sales"]), 2)
        self.assertTrue(s["by_event"])
        self.assertEqual(s["by_event"][0]["event"], "存入银行")

    def test_export_ledger_csv(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        rows = self._rows()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ledger.csv")
            got = ma.export_ledger_csv(rows, cfg, path)
            self.assertEqual(got, path)
            with open(path, "rb") as f:
                raw = f.read()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # utf-8-sig，Excel 不乱码
            text = raw.decode("utf-8-sig")
            self.assertIn("时间,事件,金额", text)
            self.assertIn("VeinMiner", text)

    def test_fetch_transactions_pagination_and_dedupe(self):
        page1 = tx_html([
            ("红包", "+20.00 金粒", "2026/12/26， 12:00", "bonus", "1", "", ""),
            ("每日签到", "+50.00 金粒", "2026/12/26， 08:00", "daily_clock", "2", "", ""),
        ])
        # 第一页只有 2 条（<15），按逻辑不会翻第二页；把每页凑够 15 条来验证翻页
        filler = [("事件%d" % i, "+1.00 金粒", "2026/12/25， 10:00", "evt", str(100 + i), "", "")
                  for i in range(15)]
        page1 = tx_html(filler + [
            ("红包", "+20.00 金粒", "2026/12/26， 12:00", "bonus", "1", "", ""),
        ])
        page2 = tx_html([
            ("红包", "+20.00 金粒", "2026/12/26， 12:00", "bonus", "1", "", ""),  # 重复
            ("出售资源", "+30.00 金粒", "2026/12/25， 09:00", "mjrcp-sell_resource", "9", "张三",
             "出售了 VeinMiner｜连锁采集"),
        ])
        cli = FakeClient(routes={
            "/credits/transactions/": (200, page1),
            "/credits/transactions/page-2/": (200, page2),
        })
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        rows = ma.fetch_transactions(cli, cfg, max_pages=3)
        self.assertEqual(len(rows), 17)  # 16 + 1 新，重复的被去掉
        self.assertEqual(cli.get_calls, ["/credits/transactions/", "/credits/transactions/page-2/"])
        self.assertEqual(rows[-1]["event"], "出售资源")
        self.assertEqual(rows[-1]["trigger"], "张三")
        self.assertEqual(rows[-1]["desc"], "出售了 VeinMiner｜连锁采集")
        self.assertEqual(rows[-1]["key"], "mjrcp-sell_resource")
        self.assertEqual(rows[-1]["id"], "9")

    def test_fetch_transactions_waf_raises(self):
        cli = FakeClient(routes={"/credits/transactions/": (468, '<div class="slg-title"></div>')})
        with self.assertRaises(ma.WafBlocked):
            ma.fetch_transactions(cli, copy.deepcopy(ma.DEFAULT_CONFIG))


class TestCommunity(_Base):
    def test_parse_alerts(self):
        got = ma.parse_alerts(ALERTS_HTML, limit=5)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["title"], "有人回复了你的主题")
        self.assertTrue(got[0]["unread"])
        self.assertFalse(got[1]["unread"])
        self.assertEqual(got[0]["href"], "/threads/demo.1/")

    def test_parse_dms(self):
        got = ma.parse_dms(DMS_HTML, limit=5)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["title"], "测试私信会话")
        self.assertTrue(got[0]["unread"])
        self.assertEqual(got[0]["time"], "昨天 12:00")
        self.assertEqual(got[1]["title"], "另一个会话")

    def test_parse_leaderboard_and_member_list(self):
        boards = ma.parse_leaderboard(LEADERBOARD_HTML)
        self.assertIn("brcb", boards)
        self.assertIn("most_messages", boards)
        self.assertEqual(boards["brcb"]["title"], "金粒榜")
        self.assertEqual(len(boards["brcb"]["top"]), 2)
        self.assertEqual(boards["brcb"]["top"][1]["uid"], 136214)
        self.assertEqual(boards["brcb"]["top"][1]["value"], "8,000 金粒")
        rows, has_next = ma.parse_member_list(MEMBER_LIST_HTML)
        self.assertEqual(len(rows), 3)
        self.assertTrue(has_next)
        self.assertEqual(rows[1]["name"], "忧渊")

    def test_fetch_leaderboard_my_rank_on_first_page(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cli = FakeClient(routes={"/members/": (200, LEADERBOARD_HTML)})
        res = ma.fetch_leaderboard(cli, cfg, rank_key="brcb", uid=136214)
        self.assertEqual(res["my_rank"]["rank"], 2)
        self.assertEqual(res["my_rank"]["value"], "8,000 金粒")

    def test_fetch_leaderboard_follows_pages(self):
        # 首页榜单前 5 里没有我，第二页成员列表里有我 → 第 3 名 + offset 2 = 5
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        first_page = (
            '<li class="memberOverviewBlock"><a href="/members/?key=brcb">金粒榜</a>'
            '<ol class="memberOverviewBlock-list">'
            '<li><a class="username" href="/members/a.1/">A</a>'
            '<div class="contentRow-extra">1</div></li></ol></li>'
        )
        cli = FakeClient(routes={
            "/members/": (200, first_page),
            "/members/?key=brcb": (200, MEMBER_LIST_HTML),
            "/members/?key=brcb&page=2": (200, MEMBER_LIST_HTML),
        })
        res = ma.fetch_leaderboard(cli, cfg, rank_key="brcb", uid=136214)
        # 列表第 2 条就是 uid 136214；offset=0 时 rank=2
        self.assertEqual(res["my_rank"]["rank"], 2)
        self.assertEqual(res["pages_checked"], 1)

    def test_fetch_community_collects_all_three(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)

        def get(path):
            if path == "/account/alerts":
                return 200, ALERTS_HTML
            if path == "/direct-messages/":
                return 200, DMS_HTML
            if path.startswith("/resources/authors/136214"):
                return 200, RESOURCES_HTML
            return 404, ""

        cfg["cookies"] = {"xf_user": "136214%2Cabc"}
        cli = FakeClient(routes=get)
        res = ma.fetch_community(cli, cfg)
        self.assertEqual(len(res["alerts"]), 2)
        self.assertEqual(len(res["dms"]), 2)
        self.assertEqual(len(res["resources"]), 2)  # 重复标题去重
        self.assertEqual(res["resources"][0]["title"], "VeinMiner｜连锁采集")
        self.assertEqual(res["errors"], {})

    def test_fetch_community_section_errors_are_isolated(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["cookies"] = {"xf_user": "136214%2Cabc"}

        def get(path):
            if path == "/account/alerts":
                return 500, "err"
            if path == "/direct-messages/":
                return 200, DMS_HTML
            return 404, ""

        res = ma.fetch_community(FakeClient(routes=get), cfg)
        self.assertEqual(len(res["dms"]), 2)
        self.assertIn("alerts", res["errors"])
        self.assertIn("resources", res["errors"])


class TestShopAndTransfer(_Base):
    def test_parse_shop_items(self):
        items = ma.parse_shop_items(SHOP_HTML)
        self.assertEqual([x["id"] for x in items], [17, 9, 21])
        self.assertEqual(items[0]["title"], "金粒顶贴卡")
        self.assertEqual(items[0]["price"], 100)
        self.assertEqual(items[0]["currency"], "金粒")
        self.assertEqual(items[0]["stock"], "9")
        self.assertEqual(items[0]["sold"], "3")
        self.assertEqual(items[2]["currency"], "钻石")
        self.assertEqual(items[2]["price"], 2)

    def test_parse_inventory(self):
        html = ('<a href="/tool-shop/17/">金粒顶贴卡</a>'
                '<a href="/tool-shop/9/">蓝色高亮卡</a>')
        inv = ma.parse_inventory(html)
        self.assertEqual([x["id"] for x in inv], [17, 9])

    def test_find_thread_item_action_kinds(self):
        bump = ma._find_thread_item_action(THREAD_BUMP_FORM, kind="bump")
        self.assertIsNotNone(bump)
        self.assertIn("/bump", bump[0])
        hl = ma._find_thread_item_action(THREAD_HIGHLIGHT_FORM, kind="highlight")
        self.assertIsNotNone(hl)
        self.assertIn("highlight", hl[0])
        self.assertIsNone(ma._find_thread_item_action(THREAD_NO_FORM, kind="bump"))

    def test_do_buy_item_requires_confirm(self):
        cli = FakeClient(routes={"/tool-shop/17/": (200, ITEM_DETAIL_HTML[17])})
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=False)
        self.assertFalse(r["ok"])
        self.assertIn("未确认", r["message"])
        self.assertEqual(cli.post_calls, [])

    def test_do_buy_item_success(self):
        inv_page = "<div>金粒顶贴卡</div>"
        cli = FakeClient(routes={
            "/tool-shop/17/": (200, ITEM_DETAIL_HTML[17]),
            "/tool-shop/17/purchase": (200, PURCHASE_HTML),
            "/tool-shop/inventory/": (200, inv_page),
        }, posts={"/tool-shop/17/purchase": (200, "购买成功")})
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["price"], 100)
        self.assertEqual(r["currency"], "金粒")
        self.assertEqual(cli.post_calls[0][1]["quantity"], "1")

    def test_thread_action_posts_form(self):
        cli = FakeClient(routes={"/threads/demo.1/": (200, THREAD_BUMP_FORM)},
                         posts={"/threads/demo.1/bump": (200, "顶贴成功")})
        r = ma.do_thread_item_action(cli, copy.deepcopy(ma.DEFAULT_CONFIG), "demo.1", kind="bump")
        self.assertTrue(r["ok"])
        self.assertEqual(cli.post_calls[0][1]["_xfToken"], "tokbump")
        # 站外地址拒绝
        r2 = ma.do_thread_item_action(cli, copy.deepcopy(ma.DEFAULT_CONFIG),
                                      "https://evil.example/x", kind="bump")
        self.assertFalse(r2["ok"])

    def test_do_transfer_confirm_and_post(self):
        posts = {}

        def post_handler(path, data, headers):
            posts["path"] = path
            posts["data"] = dict(data or {})
            return 200, "转账成功"

        cli = FakeClient(routes={"/credits/send-credit": (200, TRANSFER_HTML)},
                         posts=post_handler)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r0 = ma.do_transfer(cli, cfg, "bob", 50, confirm=False)
        self.assertFalse(r0["ok"])
        self.assertIn("未确认", r0["message"])
        self.assertNotIn("path", posts)
        r = ma.do_transfer(cli, cfg, "bob", 50, message="周末愉快", confirm=True)
        self.assertTrue(r["ok"])
        self.assertEqual(posts["path"], "/credits/send-credit")
        self.assertEqual(posts["data"]["username"], "bob")
        self.assertEqual(posts["data"]["amount"], "50")
        self.assertEqual(posts["data"]["message"], "周末愉快")
        with self.assertRaises(ValueError):
            ma.do_transfer(cli, cfg, "", 10)
        with self.assertRaises(ValueError):
            ma.do_transfer(cli, cfg, "bob", -1)

    def test_auto_transfer_daily_limit_and_rotation(self):
        cli = FakeClient(routes={"/credits/send-credit": (200, TRANSFER_HTML)},
                         posts={"/credits/send-credit": (200, "转账成功")})
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["transfer"].update({"auto_enabled": True, "recipients": ["bob", "alice"],
                                "amount": 50, "min_gold_reserve": 1000, "max_per_day": 1})
        state = {}
        r = ma.maybe_auto_transfer(cli, cfg, state, wallet=5000)
        self.assertTrue(r["ok"])
        self.assertEqual(r["to"], "bob")
        self.assertEqual(state["transfer_today"]["count"], 1)
        r2 = ma.maybe_auto_transfer(cli, cfg, state, wallet=5000)
        self.assertFalse(r2["ok"])
        self.assertIn("次数", r2["reason"])
        self.assertEqual(len(cli.post_calls), 1)
        # 时钟到第二天：次数清零、cursor 保留 → 轮到 alice
        state["transfer_today"]["date"] = "2000-01-01"
        r3 = ma.maybe_auto_transfer(cli, cfg, state, wallet=5000)
        self.assertTrue(r3["ok"])
        self.assertEqual(r3["to"], "alice")
        # 余额低于保留线：不提交
        r4 = ma.maybe_auto_transfer(cli, cfg, {}, wallet=500)
        self.assertFalse(r4["ok"])
        self.assertIn("不够", r4["reason"])

    def _shop_client(self, kind="bump", wallet=5000.0):
        item_id = 17 if kind == "bump" else 9
        thread = "/threads/demo.1/"
        form = THREAD_BUMP_FORM if kind == "bump" else THREAD_HIGHLIGHT_FORM
        post_ok = {"/threads/demo.1/bump": (200, "顶贴成功"),
                   "/threads/demo.1/highlight": (200, "高亮成功"),
                   "/tool-shop/%d/purchase" % item_id: (200, "购买成功")}
        st = {"thread_calls": 0, "bought": 0}

        def routes(path):
            if path == thread:
                st["thread_calls"] += 1
                # 第一次没用卡入口（模拟背包空），买完卡之后第二次出现入口
                return 200, (THREAD_NO_FORM if st["thread_calls"] == 1 else form)
            if path == "/tool-shop/%d/" % item_id:
                return 200, ITEM_DETAIL_HTML[item_id]
            if path == "/tool-shop/%d/purchase" % item_id:
                return 200, PURCHASE_HTML.replace("/tool-shop/17/purchase",
                                                  "/tool-shop/%d/purchase" % item_id)
            if path == "/tool-shop/inventory/":
                return 200, ("金粒顶贴卡" if kind == "bump" else "蓝色高亮卡")
            return 404, ""

        cli = FakeClient(routes=routes, posts=post_ok)
        self._fetch_home = ma.fetch_home
        ma.fetch_home = lambda c: ("", {"wallet": wallet})
        return cli

    def test_auto_shop_bump_buys_then_uses(self):
        cli = self._shop_client("bump")
        try:
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["shop"].update({
                "enabled": True, "auto_bump": True,
                "bump_threads": ["/threads/demo.1/"],
                "bump_budget_per_day": 100, "bump_item_cost": 100,
                "min_gold_reserve": 1000,
            })
            state = {}
            r = ma.maybe_auto_shop(cli, cfg, state)
            self.assertEqual(r["bought"], 1)
            self.assertEqual(r["bumped"], 1)
            self.assertEqual(state["shop_attempts"]["spent"]["bump"], 100.0)
            self.assertEqual(state["shop_attempts"]["items"]["bump:/threads/demo.1/"], "ok")
            # 同一天再跑：该主题标记 ok，不会重复买
            r2 = ma.maybe_auto_shop(cli, cfg, state)
            self.assertEqual(r2["bought"], 0)
            self.assertEqual(r2["bumped"], 0)
            # 钱包低于保留线：直接跳过不买
            cfg2 = copy.deepcopy(cfg)
            cfg2["shop"]["bump_threads"] = ["/threads/demo.2/"]
            r3 = ma.maybe_auto_shop(self._shop_client("bump", wallet=500), cfg2, {})
            self.assertEqual(r3["bought"], 0)
            self.assertTrue(any("余额" in x for x in r3["reasons"]))
        finally:
            ma.fetch_home = self._fetch_home

    def test_auto_shop_highlight_uses_its_own_budget(self):
        # 回归：旧版高亮误用了顶贴预算(100)，500 金粒的高亮卡永远买不了
        cli = self._shop_client("highlight", wallet=5000)
        try:
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["shop"].update({
                "enabled": True, "auto_bump": False, "auto_highlight": True,
                "highlight_threads": ["/threads/demo.1/"],
                "highlight_item_id": 9, "highlight_item_cost": 500,
                "highlight_budget_per_day": 500,
                "min_gold_reserve": 1000,
            })
            state = {}
            r = ma.maybe_auto_shop(cli, cfg, state)
            self.assertEqual(r["bought"], 1)
            self.assertEqual(r["highlighted"], 1)
            self.assertEqual(state["shop_attempts"]["spent"]["highlight"], 500.0)
            # 预算设成 400：买不起就不买
            cfg["shop"]["highlight_budget_per_day"] = 400
            r2 = ma.maybe_auto_shop(self._shop_client("highlight"), cfg, {})
            self.assertEqual(r2["bought"], 0)
            self.assertTrue(any("预算" in x for x in r2["reasons"]))
        finally:
            ma.fetch_home = self._fetch_home

    def test_auto_shop_over_budget_for_second_thread(self):
        cli = self._shop_client("bump")
        try:
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["shop"].update({
                "enabled": True, "auto_bump": True,
                "bump_threads": ["/threads/demo.1/", "/threads/demo.2/"],
                "bump_budget_per_day": 100, "bump_item_cost": 100,
                "min_gold_reserve": 1000,
            })
            r = ma.maybe_auto_shop(cli, cfg, {})
            self.assertEqual(r["bought"], 1)
            self.assertTrue(any("预算" in x for x in r["reasons"]))
            self.assertEqual(sum(1 for p in cli.post_calls if p[0].endswith("/purchase")), 1)
        finally:
            ma.fetch_home = self._fetch_home

    def test_auto_shop_disabled_by_default(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cli = FakeClient()
        r = ma.maybe_auto_shop(cli, cfg, {})
        self.assertEqual(r["bought"], 0)
        self.assertIn("未开启", r["reasons"][0])
        self.assertEqual(cli.post_calls, [])


# ---------------------------------------------------------------------------
# CLI / 配置 / Cookie 保存
# ---------------------------------------------------------------------------

class TestCliAndConfig(_Base):
    def test_config_set_types_and_validation(self):
        with tempfile.TemporaryDirectory() as d:
            old = ma.CONFIG_PATH
            ma.CONFIG_PATH = os.path.join(d, "config.json")
            try:
                ns = argparse.Namespace(json=False, set=[
                    "vip.auto_renew=true",
                    "bank.deposit_reserve=0",
                    "transfer.recipients=a,b",
                    "shop.bump_budget_per_day=250",
                ])
                self.assertEqual(ma.cmd_config(ns), 0)
                saved = json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                self.assertIs(saved["vip"]["auto_renew"], True)
                self.assertEqual(saved["bank"]["deposit_reserve"], 0.0)
                self.assertEqual(saved["transfer"]["recipients"], ["a", "b"])
                self.assertEqual(saved["shop"]["bump_budget_per_day"], 250)
                self.assertEqual(oct(os.stat(ma.CONFIG_PATH).st_mode & 0o777), "0o600")
                # 未知键拒绝
                self.assertEqual(ma.cmd_config(argparse.Namespace(
                    json=False, set=["no.such.key=1"])), 1)
                # 不允许改 Cookie
                self.assertEqual(ma.cmd_config(argparse.Namespace(
                    json=False, set=["cookies.xf_user=abc"])), 1)
                # 布尔值写错拒绝
                self.assertEqual(ma.cmd_config(argparse.Namespace(
                    json=False, set=["vip.auto_renew=maybe"])), 1)
                # 原配置不被错误覆盖
                self.assertIs(json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                              ["vip"]["auto_renew"], True)
            finally:
                ma.CONFIG_PATH = old

    def test_cmd_cookie_saves_even_if_sync_does_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            old_cfg, old_fetch = ma.CONFIG_PATH, ma.fetch_home
            ma.CONFIG_PATH = os.path.join(d, "config.json")
            old_app_dir = ma.APP_DIR
            ma.APP_DIR = d
            try:
                ma.fetch_home = lambda client: ("", {"username": "Tester", "wallet": 1,
                                                      "signed": False})
                args = argparse.Namespace(raw=["xf_user=136214%2Cnew; xf_session=newval"],
                                          check=False)
                self.assertEqual(ma.cmd_cookie(args), 0)
                saved = json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                self.assertEqual(saved["cookies"]["xf_user"], "136214%2Cnew")
                self.assertEqual(saved["cookies"]["xf_session"], "newval")
                self.assertEqual(oct(os.stat(ma.CONFIG_PATH).st_mode & 0o777), "0o600")
            finally:
                ma.CONFIG_PATH, ma.fetch_home = old_cfg, old_fetch
                ma.APP_DIR = old_app_dir

    def test_first_run_wizard_persists_new_cookie(self):
        with tempfile.TemporaryDirectory() as d:
            old_cfg, old_fetch, old_app_dir, old_spin = (
                ma.CONFIG_PATH, ma.fetch_home, ma.APP_DIR, ma.spin)
            ma.CONFIG_PATH = os.path.join(d, "config.json")
            ma.APP_DIR = d
            try:
                ma.fetch_home = lambda client: ("", {"username": "Tester", "wallet": 0,
                                                      "signed": False})
                ma.spin = lambda label, fn: fn()
                app = object.__new__(ma.App)
                app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
                app.state = {}
                app.client = None
                app.snap = None
                app.err = None
                inputs = iter([
                    "xf_user=136214%2Cwizard; xf_session=wiz; sl-session=sl",
                    "", "", "", "", "",  # 默认回答：银行/水楼/红包/时间/不启守护
                ])
                with mock.patch.object(builtins, "input", side_effect=lambda *a: next(inputs)):
                    ok = ma.first_run_wizard(app)
                self.assertTrue(ok)
                saved = json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                self.assertEqual(saved["cookies"]["xf_user"], "136214%2Cwizard")
                self.assertEqual(saved["cookies"]["xf_session"], "wiz")
                self.assertEqual(saved["cookies"]["sl-session"], "sl")
                self.assertTrue(app.err is None)
            finally:
                ma.CONFIG_PATH, ma.fetch_home = old_cfg, old_fetch
                ma.APP_DIR = old_app_dir
                ma.spin = old_spin

    def test_update_rejects_older_version_from_any_source(self):
        # 任何来源版本更低都必须拒绝，绝对不能“更新”成旧版
        payload = ('#!/usr/bin/env python3\n"""doc"""\nVERSION = "0.0.1"\n')

        def fake_get(url, timeout=20, limit=0):
            return payload.encode("utf-8")

        old = ma._http_get_bytes
        ma._http_get_bytes = fake_get
        old_apply = ma._apply_update
        applied = []
        ma._apply_update = lambda raw, path: applied.append(1)
        try:
            rc = ma.cmd_update(argparse.Namespace(force=True, check=False))
            self.assertEqual(rc, 1)
            self.assertEqual(applied, [])
        finally:
            ma._http_get_bytes = old
            ma._apply_update = old_apply

    def test_cli_parser_has_v26_commands(self):
        # 用 --help 抓输出，确认新子命令都注册上了
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run([sys.executable, os.path.join(root, "minebbs_auto.py"), "--help"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=20)
        self.assertEqual(p.returncode, 0)
        for cmd in ("withdraw", "ledger", "rank", "vip", "shop", "transfer",
                    "community", "report"):
            self.assertIn(cmd, p.stdout)

    def test_action_settings_toggles_and_validates(self):
        with tempfile.TemporaryDirectory() as d:
            old_cfg, old_app_dir = ma.CONFIG_PATH, ma.APP_DIR
            ma.CONFIG_PATH = os.path.join(d, "config.json")
            ma.APP_DIR = d
            try:
                app = object.__new__(ma.App)
                app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
                app._pause = lambda: None
                app._vip_auto_done = False
                # 13) 打开 VIP 自动续费（ask_yn 回答 y）
                ans = iter(["13", "y", ""])
                with mock.patch.object(builtins, "input", side_effect=lambda *a: next(ans)):
                    app.action_settings()
                self.assertTrue(app.cfg["vip"]["auto_renew"])
                saved = json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                self.assertTrue(saved["vip"]["auto_renew"])
                # 17) 账本页数改成 5
                ans = iter(["17", "5", ""])
                with mock.patch.object(builtins, "input", side_effect=lambda *a: next(ans)):
                    app.action_settings()
                self.assertEqual(app.cfg["ledger"]["max_pages"], 5)
                # 5) 非法时间不能被接受（99:99 88:88）
                old_ws = app.cfg["daemon"]["window_start"]
                ans = iter(["5", "99:99 88:88", ""])
                with mock.patch.object(builtins, "input", side_effect=lambda *a: next(ans)):
                    app.action_settings()
                self.assertEqual(app.cfg["daemon"]["window_start"], old_ws)
                # 12) 单轮巡检上限越界被钳到 600
                ans = iter(["12", "9999", ""])
                with mock.patch.object(builtins, "input", side_effect=lambda *a: next(ans)):
                    app.action_settings()
                self.assertEqual(app.cfg["red_packet"]["scan_timeout_seconds"], 600)
            finally:
                ma.CONFIG_PATH, ma.APP_DIR = old_cfg, old_app_dir

    def test_action_cookie_persists_and_clipboard_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            old_cfg, old_fetch, old_spin, old_clip, old_app = (
                ma.CONFIG_PATH, ma.fetch_home, ma.spin, ma.read_clipboard, ma.APP_DIR)
            ma.CONFIG_PATH = os.path.join(d, "config.json")
            ma.APP_DIR = d
            try:
                ma.fetch_home = lambda client: ("", {"username": "Tester", "wallet": 1,
                                                      "signed": False})
                ma.spin = lambda label, fn: fn()
                app = object.__new__(ma.App)
                app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
                app._pause = lambda: None
                # 直接贴一串
                with mock.patch.object(builtins, "input",
                                       side_effect=lambda *a: "xf_user=136214%2Cui; xf_session=s1"):
                    app.action_cookie()
                saved = json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                self.assertEqual(saved["cookies"]["xf_session"], "s1")
                # 输入看着是空的 → 从剪贴板读兜底
                ma.read_clipboard = lambda: "xf_user=136214%2Cui; xf_session=s2"
                with mock.patch.object(builtins, "input", side_effect=lambda *a: ""):
                    app.action_cookie()
                saved = json.load(open(ma.CONFIG_PATH, encoding="utf-8"))
                self.assertEqual(saved["cookies"]["xf_session"], "s2")
            finally:
                ma.CONFIG_PATH, ma.fetch_home, ma.spin = old_cfg, old_fetch, old_spin
                ma.read_clipboard, ma.APP_DIR = old_clip, old_app

    def test_cmd_withdraw_dry_run_and_yes(self):
        bank = {"deposit": 500.0, "wallet": 100.0}

        def get(path):
            if path == "/tool-shop/bank/":
                return 200, bank_html(bank["deposit"], bank["wallet"])
            if path == "/tool-shop/bank/1/withdraw":
                return 200, WITHDRAW_HTML
            return 404, ""

        def post(path, data, headers):
            amt = float(data.get("points") or 0)
            bank["deposit"] -= amt
            bank["wallet"] += amt
            return 200, "操作成功"

        cli = FakeClient(routes=get, posts=post)
        old_mb, old_spin = ma.MineBBS, ma.spin
        old_hist = ma.HISTORY_PATH
        ma.MineBBS = lambda cfg: cli
        ma.spin = lambda label, fn: fn()
        old_cfg = ma.CONFIG_PATH
        with tempfile.TemporaryDirectory() as d:
            ma.CONFIG_PATH = os.path.join(d, "config.json")
            ma.HISTORY_PATH = os.path.join(d, "history.jsonl")
            try:
                # 不带 --yes 且不是 dry-run：直接拒绝
                self.assertEqual(ma.cmd_withdraw(argparse.Namespace(
                    amount=100.0, all=False, dry_run=False, yes=False)), 1)
                self.assertEqual(cli.post_calls, [])
                # dry-run：只检查不提交
                self.assertEqual(ma.cmd_withdraw(argparse.Namespace(
                    amount=100.0, all=False, dry_run=True, yes=False)), 0)
                self.assertEqual(cli.post_calls, [])
                self.assertEqual(bank["deposit"], 500.0)
                # --yes：真正提交
                self.assertEqual(ma.cmd_withdraw(argparse.Namespace(
                    amount=100.0, all=False, dry_run=False, yes=True)), 0)
                self.assertEqual(len(cli.post_calls), 1)
                self.assertEqual(bank["deposit"], 400.0)
            finally:
                ma.MineBBS, ma.spin = old_mb, old_spin
                ma.CONFIG_PATH = old_cfg
                ma.HISTORY_PATH = old_hist

    def test_report_offline_runs_without_network(self):
        with tempfile.TemporaryDirectory() as d:
            old_hist, old_app = ma.HISTORY_PATH, ma.APP_DIR
            ma.HISTORY_PATH = os.path.join(d, "history.jsonl")
            ma.APP_DIR = d
            try:
                now = time.time()
                recs = [
                    {"ts": now - 3600, "date": time.strftime("%Y-%m-%d"),
                     "signed": True, "red_earned": 20.0,
                     "red_claimed": [{"amount": 20.0}], "deposited": 100.0,
                     "water": {"ok": True}, "vip_renewed": False, "transferred": False},
                    {"ts": now - 200000, "date": time.strftime("%Y-%m-%d"),
                     "signed": False, "red_earned": 0.0, "red_claimed": [],
                     "deposited": 0.0, "water": {}, "vip_renewed": False,
                     "transferred": False},
                ]
                with open(ma.HISTORY_PATH, "w", encoding="utf-8") as f:
                    for r in recs:
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
                rc = ma.cmd_report(argparse.Namespace(days=7, offline=True,
                                                      save=False, json=True))
                self.assertEqual(rc, 0)
            finally:
                ma.HISTORY_PATH, ma.APP_DIR = old_hist, old_app


# ---------------------------------------------------------------------------
# 随机脏输入：解析器不能崩
# ---------------------------------------------------------------------------

class TestUpdateMirrorTag(_Base):
    def test_jsdelivr_latest_tag_uses_exact_version_not_stale_float_tag(self):
        """jsDelivr 的 @2 浮动标签会缓存旧版；元数据拿到最新版后应走 @vX.Y.Z 精确地址。"""
        def payload(v):
            return ('#!/usr/bin/env python3\n# MineBBS minebbs_auto\nVERSION = "%s"\n' % v
                    + "#" * 21000).encode("utf-8")

        def fake_get(url, timeout=30, limit=4 * 1024 * 1024):
            if "data.jsdelivr.com" in url:
                return json.dumps({"versions": [
                    {"version": "2.5.3"}, {"version": "2.6.2"}, {"version": "2.6.0"}]}).encode("utf-8")
            if "github.com" in url:
                raise OSError("github 不通")
            if "@v2.6.2/" in url:
                return payload("2.6.2")
            if "@2/" in url:
                return payload("2.5.1")
            raise OSError("其他镜像超时")

        with mock.patch.object(ma, "_http_get_bytes", fake_get):
            self.assertEqual(ma._jsdelivr_latest_tag(), "v2.6.2")
            urls = [u for _, u in ma._update_candidates()]
            exact = next(i for i, u in enumerate(urls) if "@v2.6.2/" in u)
            floating = next(i for i, u in enumerate(urls) if "@2/" in u)
            self.assertLess(exact, floating)

        args = argparse.Namespace(force=False, check=True)
        buf = io.StringIO()
        with mock.patch.object(ma, "VERSION", "2.6.0"), \
                mock.patch.object(ma, "_http_get_bytes", fake_get), \
                mock.patch("sys.stdout", buf):
            rc = ma.cmd_update(args)
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("最新版本  v2.6.2", out)
        self.assertIn("v2.6.0 → v2.6.2", out)


class TestPlatformParity(_Base):
    def test_clipboard_commands_per_platform(self):
        """四个桌面/手机平台都能探测到剪贴板读取命令。"""
        def which(all_names):
            def fake(name):
                return "/bin/" + name if name in all_names else None
            return fake

        with mock.patch.object(ma.os, "name", "nt"), \
                mock.patch.object(ma.shutil, "which", which({"powershell"})):
            cmds = ma._clipboard_commands()
            self.assertEqual(len(cmds), 1)
            self.assertIn("Get-Clipboard", cmds[0][-1])

        with mock.patch.object(ma.sys, "platform", "darwin"), \
                mock.patch.object(ma.shutil, "which", which({"pbpaste"})):
            cmds = ma._clipboard_commands()
            self.assertEqual(cmds, [["/bin/pbpaste"]])

        with mock.patch.object(ma.sys, "platform", "linux"), \
                mock.patch.dict(ma.os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=False), \
                mock.patch.object(ma.shutil, "which", which({"termux-clipboard-get", "wl-paste", "xclip"})):
            cmds = ma._clipboard_commands()
            self.assertEqual([c[0] for c in cmds],
                             ["/bin/termux-clipboard-get", "/bin/wl-paste", "/bin/xclip"])
            self.assertEqual(cmds[1][1:], ["--no-newline"])
            self.assertEqual(cmds[2][1:], ["-selection", "clipboard", "-o"])

    def test_read_clipboard_falls_back_to_next_tool(self):
        calls = []

        def fake_check(cmd, timeout=3, stderr=None):
            calls.append(cmd)
            if len(calls) == 1:
                raise OSError("first tool failed")
            return "xf_user=136214%2Ctest; xf_session=abc".encode("utf-8")

        with mock.patch.object(ma, "_clipboard_commands", lambda: [["a"], ["b"]]), \
                mock.patch.object(ma.subprocess, "check_output", fake_check):
            out = ma.read_clipboard()
        self.assertIn("xf_user=136214", out)
        self.assertEqual(len(calls), 2)

    def test_autostart_kind_all_platforms(self):
        with mock.patch.object(ma.os, "name", "nt"):
            self.assertEqual(ma._autostart_kind(), "schtasks")
        with mock.patch.object(ma.os, "name", "posix"), \
                mock.patch.object(ma.sys, "platform", "linux"), \
                mock.patch.dict(ma.os.environ, {"TERMUX_VERSION": "0.118"}, clear=False):
            self.assertEqual(ma._autostart_kind(), "termux")
        with mock.patch.object(ma.os, "name", "posix"), \
                mock.patch.object(ma.sys, "platform", "linux"), \
                mock.patch.dict(ma.os.environ, {"TERMUX_VERSION": ""}, clear=False):
            self.assertEqual(ma._autostart_kind(), "systemd")
        with mock.patch.object(ma.os, "name", "posix"), \
                mock.patch.object(ma.sys, "platform", "darwin"):
            self.assertEqual(ma._autostart_kind(), "launchd")
        with mock.patch.object(ma.os, "name", "posix"), \
                mock.patch.object(ma.sys, "platform", "freebsd13"):
            self.assertEqual(ma._autostart_kind(), "unsupported")

    def test_windows_schtasks_command_and_enable(self):
        cmd = ma._windows_autostart_command(
            script_path="C:\\Tools\\minebbs auto\\minebbs_auto.py",
            python_exe="C:\\Python311\\python.exe")
        self.assertIn("python.exe", cmd)
        self.assertIn("minebbs_auto.py", cmd)
        self.assertIn("daemon run", cmd)
        self.assertTrue(cmd.startswith('"C:\\Python311\\python.exe" "C:\\Tools'))

        calls = []

        def fake_call(argv, stdout=None, stderr=None):
            calls.append(argv)
            return 0

        with mock.patch.object(ma.shutil, "which", lambda name: "schtasks" if name == "schtasks" else None), \
                mock.patch.object(ma.subprocess, "call", fake_call):
            ok = ma._schtasks_enable()
        self.assertTrue(ok)
        argv = calls[0]
        self.assertIn("/Create", argv)
        self.assertIn("/SC", argv)
        self.assertIn("ONLOGON", argv)
        self.assertIn(ma.AUTOSTART_TASK, argv)
        self.assertTrue(any("daemon run" in str(x) for x in argv))


class TestParserFuzz(_Base):
    def test_parsers_never_raise_on_garbage(self):
        import random
        rnd = random.Random(20261226)
        alphabet = (
            "<>/=\"'&;абв中文\x00\x1b[31m\n\tclass=\"alert is-unread\" "
            "formRow-label 已购买升级资格 memberOverviewBlock itemList-item "
            "dataList-row data-badge=\"1\" /credits/transactions/bonus.1 "
            "<a href=\"/threads/a.1/\">标题</a> +12.34 金粒"
        )
        for i in range(1200):
            s = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 120)))
            self.assertIsInstance(ma.parse_tx(s), list)
            self.assertIsInstance(ma.parse_alerts(s), list)
            self.assertIsInstance(ma.parse_dms(s), list)
            self.assertIsInstance(ma.parse_leaderboard(s), dict)
            self.assertIsInstance(ma.parse_my_resources(s), list)
            self.assertIsInstance(ma.parse_shop_items(s), list)
            self.assertIsInstance(ma.parse_inventory(s), list)
            self.assertIsInstance(ma.parse_vip(s), dict)
            self.assertIsInstance(ma.parse_bank(s), dict)
            self.assertIsInstance(ma.parse_home(s), dict)

    def test_ledger_random_invariants(self):
        """随机 500 组流水：净额、收支、事件汇总、销售汇总必须自洽。"""
        import random
        rnd = random.Random(777)
        now = time.time()
        names = ["红包", "每日签到", "存入银行", "出售资源", "其他"]
        for i in range(500):
            rows = []
            for j in range(rnd.randint(0, 30)):
                amt = round(rnd.uniform(-500, 500), 2)
                rows.append({"event": rnd.choice(names), "amount": amt,
                             "currency": "金粒" if rnd.random() < 0.85 else "钻石",
                             "time": "", "ts": now - rnd.randint(0, 10) * 86400,
                             "desc": ("出售了 资源%d" % rnd.randint(0, 3))
                             if rnd.random() < 0.2 else ""})
            s = ma.summarize_ledger(rows, {"ledger": {"resource_event": "出售资源"}})
            self.assertAlmostEqual(s["net"], round(s["total_in"] - s["total_out"], 2),
                                   places=2)
            self.assertGreaterEqual(s["total_in"], 0)
            self.assertGreaterEqual(s["total_out"], 0)
            for e in s["by_event"]:
                self.assertAlmostEqual(e["total"], e["income"] - e["expense"], places=2)
                self.assertGreaterEqual(e["income"], 0)
                self.assertGreaterEqual(e["expense"], 0)
            for sa in s["sales"]:
                self.assertGreater(sa["revenue"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)