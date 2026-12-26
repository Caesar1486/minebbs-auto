#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""不联网的单元测试：python3 -m unittest discover -s tests -v"""
import argparse
import copy
import http.server
import io
import json
import os
import re
import sys
import threading
import time
import unittest
from unittest import mock
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


HOME_HTML = """<!DOCTYPE html><html data-logged-in="true">
<span class="p-navgroup-linkText">Tester</span>
今日签到已完成
今日已有 <strong>263</strong> 人签到
签到次数</span><span class="mjc-stat-value"> 7 </span>
本月奖励</span><span class="mjc-stat-value"> 350.00 金粒 </span>
<dl><dt> 金粒 </dt><dd> 196.92 金粒</dd></dl>
</html>"""

BANK_HTML = """<dl><label>当前存款</label></dt><dd>4,967.00 金粒</dd>
<label>每日利息</label><dd>0.05%</dd>
上次收取：<time title="2026/12/26， 11:44">今天</time>
<dt> 金粒 </dt><dd> 196.92 </dd></dl>"""

TX_HTML = """<table>
<tr class="dataList-row dataList-row--header"><td>标题</td></tr>
<tr class="dataList-row"><td><a href="/credits/transactions/4034460">红包</a>
<span class="dataList-secondRow"> 2026/12/26， 12:14 </span></td><td>+98.74 金粒</td></tr>
<tr class="dataList-row"><td><a href="/credits/transactions/4034409">存入银行</a>
<span class="dataList-secondRow"> 2026/12/26， 11:44 </span></td><td>-146.00 金粒</td></tr>
</table>"""

BONUS_HTML_OPEN = """<div class="bonus_message">
<form action="/posts/234703/openBonus" method="post" class=""
      data-xf-init="ajax-submit" data-skip-overlay-redirect="true">
<input type="hidden" name="_xfToken" value="1700000000,0123456789abcdef0123456789abcdef" />
<div class="red-packet"><main><button class="open">开</button></main></div>
<input name="bonus_message" type="text" value="感谢楼主的红包！">
</form>
</div>"""

BONUS_HTML_EMPTY = """<div class="bonus_message"> </div>
<div class="purchaser"><div class="purchaser-title"> 领取红包用户 </div></div>"""

WATER_HTML = """<form action="/threads/minebbs.1632/add-reply" method="post" class="js-reply">
<input type="hidden" name="_xfToken" value="tok123" />
<input type="hidden" name="attachment_hash" value="h1" />
<input type="hidden" name="attachment_hash_combined" value='{"type":"post","context":{},"hash":"h2"}' />
<input type="hidden" name="last_date" value="1798260000" />
<input type="hidden" name="last_known_date" value="1798260000" />
<input type="hidden" name="parent_id" value="0" />
<input type="hidden" name="load_extra" value="1" />
<textarea name="message" class="input"></textarea>
<button type="submit" class="button">回复</button>
</form>"""

DEPOSIT_HTML = """<form action="/tool-shop/bank/1/deposit" method="post" class="form--ajax">
<input type="hidden" name="_xfToken" value="tokdep" />
<input type="number" name="points" value="0" />
<button type="submit" class="button">存入</button>
</form>"""


class TestParsers(unittest.TestCase):
    def test_parse_home(self):
        d = ma.parse_home(HOME_HTML)
        self.assertTrue(d["logged_in"])
        self.assertEqual(d["username"], "Tester")
        self.assertTrue(d["signed"])
        self.assertEqual(d["signed_count"], 263)
        self.assertEqual(d["sign_count"], 7)
        self.assertAlmostEqual(d["month_reward"], 350.0)
        self.assertAlmostEqual(d["wallet"], 196.92)

    def test_parse_home_not_logged(self):
        d = ma.parse_home('<html data-logged-in="false"></html>')
        self.assertFalse(d["logged_in"])
        self.assertFalse(d["signed"])
        self.assertIsNone(d["wallet"])

    def test_parse_bank(self):
        b = ma.parse_bank(BANK_HTML)
        self.assertAlmostEqual(b["deposit"], 4967.0)
        self.assertAlmostEqual(b["rate"], 0.05)
        self.assertEqual(b["last_interest"], "2026/12/26， 11:44")
        self.assertAlmostEqual(b["wallet"], 196.92)

    def test_parse_tx(self):
        tx = ma.parse_tx(TX_HTML)
        self.assertEqual(len(tx), 2)
        self.assertEqual(tx[0]["event"], "红包")
        self.assertAlmostEqual(tx[0]["amount"], 98.74)
        self.assertIn("12:14", tx[0]["time"])
        self.assertAlmostEqual(tx[1]["amount"], -146.0)

    def test_find_bonus_form(self):
        c = ma.find_bonus_form(BONUS_HTML_OPEN)
        self.assertIsNotNone(c)
        self.assertEqual(c["action"], "/posts/234703/openBonus")
        self.assertEqual(c["post_id"], "234703")
        self.assertTrue(c["token"].startswith("1700000000"))
        self.assertIsNone(ma.find_bonus_form(BONUS_HTML_EMPTY))

    def test_thread_title_cleanup(self):
        mk = lambda t: "<title>%s</title>" % t
        self.assertEqual(ma._thread_title(mk("闲聊 - MineBBS好久不见,来发个红包吧！ | MineBBS 我的世界中文论坛")),
                         "MineBBS好久不见,来发个红包吧！")
        self.assertEqual(ma._thread_title(mk("闲聊 - 发个红包捏 | MineBBS 我的世界中文论坛")), "发个红包捏")
        self.assertEqual(ma._thread_title(mk("闲聊 - 超&quot;大&quot;红包 | MineBBS 我的世界中文论坛")), '超"大"红包')

    def test_water_reply_form_fields(self):
        import re
        m = re.search(r'<form[^>]+action="([^"]+/add-reply)"[^>]*>', WATER_HTML)
        self.assertTrue(m)
        self.assertEqual(m.group(1), "/threads/minebbs.1632/add-reply")
        end = WATER_HTML.find("</form>", m.end())
        fields = dict(ma._form_fields(WATER_HTML[m.end():end]))
        self.assertEqual(fields["_xfToken"], "tok123")
        self.assertEqual(fields["last_date"], "1798260000")
        self.assertIn("attachment_hash_combined", fields)

    def test_deposit_form(self):
        f = ma.find_form(DEPOSIT_HTML, action_keyword="/tool-shop/bank/1/deposit")
        self.assertIsNotNone(f)
        action, fields = f
        self.assertEqual(action, "/tool-shop/bank/1/deposit")
        self.assertIn(("_xfToken", "tokdep"), fields)

    def test_norm_thread(self):
        self.assertEqual(ma._norm_thread("/threads/50550/"), "https://www.minebbs.com/threads/50550/")
        self.assertEqual(ma._norm_thread("/threads/minebbs.1632/post-238265"),
                         "https://www.minebbs.com/threads/minebbs.1632/")
        self.assertIsNone(ma._norm_thread("/forums/water/"))

    def test_waf_detect(self):
        self.assertTrue(ma.is_waf(468, ""))
        self.assertTrue(ma.is_waf(200, "<title class='slg-title'>"))
        self.assertFalse(ma.is_waf(200, "<html>ok</html>"))


class TestHelpers(unittest.TestCase):
    def test_clip_and_pad(self):
        self.assertEqual(ma.clip("一二三四五六", 6), "一二…")
        self.assertEqual(ma.clip("abc", 10), "abc")
        self.assertEqual(ma.dw("中文ab"), 6)
        self.assertEqual(ma.dw(ma.pad("中文", 10)), 10)

    def test_short_time(self):
        self.assertEqual(ma.short_time("2026/12/26， 11:44"), "12/26 11:44")
        self.assertEqual(ma.short_time("2026/1/2, 09:05"), "1/2 09:05")

    def test_fmt_ts(self):
        self.assertEqual(ma.fmt_ts(0), "—")
        now = time.time()
        self.assertTrue(ma.fmt_ts(now).startswith("今天"))

    def test_fmt_money(self):
        self.assertEqual(ma.fmt_money(None), "—")
        self.assertEqual(ma.fmt_money(4967), "4,967.00")


class TestSchedule(unittest.TestCase):
    def test_next_daily_within_window(self):
        cfg = {"daemon": {"window_start": "07:30", "window_end": "11:30"}}
        for _ in range(300):
            ts = ma.next_daily_ts(cfg)
            dt = datetime.fromtimestamp(ts)
            minutes = dt.hour * 60 + dt.minute
            self.assertGreaterEqual(minutes, 7 * 60 + 30)
            self.assertLessEqual(minutes, 11 * 60 + 30)
            self.assertGreater(ts, time.time())

    def test_next_scan_not_quiet(self):
        cfg = {"daemon": {"scan_min_minutes": 45, "scan_max_minutes": 110,
                          "quiet_start": "00:30", "quiet_end": "07:00"}}
        for _ in range(300):
            ts = ma.next_scan_ts(cfg)
            dt = datetime.fromtimestamp(ts)
            minutes = dt.hour * 60 + dt.minute
            self.assertFalse(30 <= minutes < 7 * 60, dt)
            self.assertGreater(ts, time.time())
            self.assertLess(ts, time.time() + 30 * 3600)

    def test_deep_merge_keeps_defaults(self):
        m = ma._deep_merge(ma.DEFAULT_CONFIG, {"red_packet": {"enabled": False}})
        self.assertFalse(m["red_packet"]["enabled"])
        self.assertIn("claim_message", m["red_packet"])
        self.assertIn("daemon", m)

    def test_next_daily_reads_configured_center(self):
        # daily_center=0 / 1 时，抽出的时刻应该贴着窗口两端
        lo_cfg = {"daemon": {"window_start": "08:00", "window_end": "12:00",
                             "daily_center": 0.0, "daily_sigma_ratio": 0.01}}
        hi_cfg = {"daemon": {"window_start": "08:00", "window_end": "12:00",
                             "daily_center": 1.0, "daily_sigma_ratio": 0.01}}
        base = datetime(2026, 1, 1, 0, 0, 0)
        for _ in range(50):
            d1 = datetime.fromtimestamp(ma.next_daily_ts(lo_cfg, base=base))
            d2 = datetime.fromtimestamp(ma.next_daily_ts(hi_cfg, base=base))
            # sigma 下限 10 分钟，6σ 以外才算异常（3σ 会偶发越界导致测试抖动）
            self.assertLess(d1.hour * 60 + d1.minute, 9 * 60)
            self.assertGreater(d2.hour * 60 + d2.minute, 11 * 60)
            self.assertLessEqual(d2.hour * 60 + d2.minute, 12 * 60)

    def test_next_scan_reads_configured_range(self):
        cfg = {"daemon": {"scan_min_minutes": 5, "scan_max_minutes": 6,
                          "quiet_start": "00:00", "quiet_end": "00:00"}}
        base = datetime(2026, 1, 1, 12, 0, 0)
        for _ in range(30):
            ts = ma.next_scan_ts(cfg, base=base)
            self.assertGreaterEqual(ts, base.timestamp() + 5 * 60)
            self.assertLessEqual(ts, base.timestamp() + 6 * 60 + 1)


class _FakeClient:
    """给在线心跳用的假 client：按路径返回预设的 (status, html)，并记下访问顺序。"""

    def __init__(self, responses):
        self.responses = responses
        self.asked = []

    def get(self, path, **kw):
        self.asked.append(path)
        return self.responses.get(path, (200, '<html data-logged-in="true"></html>'))


def _online_cfg(**over):
    on = {"enabled": True, "mode": "schedule", "start_time": "08:00",
          "online_minutes": 120, "offline_minutes": 30, "repeat": True,
          "heartbeat_min": 3, "heartbeat_max": 6, "jitter_seconds": 0,
          "paths": ["/", "/whats-new/"], "retry_minutes": 10}
    on.update(over)
    cfg = ma._deep_merge(ma.DEFAULT_CONFIG, {"online": on})
    return cfg


def _at(h, m, d=1, month=1, year=2026):
    return datetime(year, month, d, h, m, 0).timestamp()


class TestOnline(unittest.TestCase):
    """在线挂机：上下线计划、心跳调度与心跳动作。"""

    def test_online_mode(self):
        self.assertEqual(ma.online_mode({"online": {"mode": "always"}}), "always")
        self.assertEqual(ma.online_mode({"online": {"mode": "schedule"}}), "schedule")
        self.assertEqual(ma.online_mode({"online": {"mode": "SCHEDULE"}}), "schedule")
        self.assertEqual(ma.online_mode({"online": {"mode": "什么鬼"}}), "always")
        self.assertEqual(ma.online_mode({}), "always")

    def test_window_always(self):
        w = ma.online_window(ma.DEFAULT_CONFIG, _at(10, 0))
        self.assertTrue(w["online"])
        self.assertIsNone(w["phase_end"])
        self.assertIsNone(w["next_online"])

    def test_window_schedule_repeat(self):
        cfg = _online_cfg()
        # 08:30：在线中，10:00 下线
        w = ma.online_window(cfg, _at(8, 30))
        self.assertTrue(w["online"])
        self.assertAlmostEqual(w["phase_end"], _at(10, 0), delta=1)
        # 10:10：下线休息中，10:30 再上线
        w = ma.online_window(cfg, _at(10, 10))
        self.assertFalse(w["online"])
        self.assertAlmostEqual(w["next_online"], _at(10, 30), delta=1)
        # 10:31：第二轮在线中，12:30 下线
        w = ma.online_window(cfg, _at(10, 31))
        self.assertTrue(w["online"])
        self.assertAlmostEqual(w["phase_end"], _at(12, 30), delta=1)
        # 跨过午夜也接着循环（23:00 → 01:00 在线）
        w = ma.online_window(cfg, _at(23, 0))
        self.assertTrue(w["online"])

    def test_window_schedule_no_repeat(self):
        cfg = _online_cfg(repeat=False)
        # 还没到上线时间：今天 08:00 再上线
        w = ma.online_window(cfg, _at(7, 0))
        self.assertFalse(w["online"])
        self.assertAlmostEqual(w["next_online"], _at(8, 0), delta=1)
        # 09:00：在线中，10:00 下线
        w = ma.online_window(cfg, _at(9, 0))
        self.assertTrue(w["online"])
        self.assertAlmostEqual(w["phase_end"], _at(10, 0), delta=1)
        # 10:01：今天已经下线，明天 08:00 再上线
        w = ma.online_window(cfg, _at(10, 1))
        self.assertFalse(w["online"])
        self.assertAlmostEqual(w["next_online"], _at(8, 0, d=2), delta=1)

    def test_window_repeat_zero_offline_is_always(self):
        cfg = _online_cfg(offline_minutes=0, repeat=True)
        self.assertTrue(ma.online_window(cfg, _at(3, 0))["online"])

    def test_online_due(self):
        cfg = _online_cfg()
        st = {"online_next": 0}
        self.assertTrue(ma.online_due(cfg, st, _at(9, 0)))
        st = {"online_next": _at(9, 30)}
        self.assertFalse(ma.online_due(cfg, st, _at(9, 0)))
        self.assertTrue(ma.online_due(cfg, st, _at(9, 30)))
        # 下线休息阶段：就算 online_next 已过也不发心跳
        self.assertFalse(ma.online_due(cfg, {"online_next": 0}, _at(10, 10)))
        # 总开关关掉
        cfg_off = _online_cfg(enabled=False)
        self.assertFalse(ma.online_due(cfg_off, {"online_next": 0}, _at(9, 0)))

    def test_next_online_beat_range(self):
        cfg = _online_cfg(heartbeat_min=3, heartbeat_max=6, jitter_seconds=0)
        now = _at(9, 0)
        for _ in range(50):
            ts = ma.next_online_beat(cfg, now)
            self.assertGreaterEqual(ts, now + 180)
            self.assertLessEqual(ts, now + 360)
        # 最小值不能低于 15 秒
        cfg2 = _online_cfg(heartbeat_min=0.5, heartbeat_max=0.5, jitter_seconds=0)
        self.assertGreaterEqual(ma.next_online_beat(cfg2, now), now + 15)

    def test_beat_ok_rotates_paths(self):
        cfg = _online_cfg()
        import copy
        st = copy.deepcopy(ma.DEFAULT_STATE)
        st.update({"online_cursor": 0, "online_beats": 0, "online_next": 0})
        fc = _FakeClient({})
        now = _at(9, 0)
        bt = ma.do_online_beat(fc, cfg, st, now=now)
        self.assertTrue(bt["ok"])
        self.assertEqual(bt["path"], "/")
        self.assertEqual(st["online_beats"], 1)
        self.assertEqual(st["online_cursor"], 1)
        self.assertEqual(st["online_last"], now)
        self.assertGreaterEqual(st["online_next"], now + 180)
        self.assertLessEqual(st["online_next"], now + 360)
        # 下一次轮到 /whats-new/
        bt2 = ma.do_online_beat(fc, cfg, st, now=now + 240)
        self.assertEqual(bt2["path"], "/whats-new/")
        self.assertEqual(st["online_cursor"], 0)
        self.assertEqual(st["online_beats"], 2)
        self.assertEqual(fc.asked, ["/", "/whats-new/"])
        self.assertEqual(bt2["next_beat"], st["online_next"])

    def test_beat_waf(self):
        cfg = _online_cfg()
        st = {}
        fc = _FakeClient({"/": (468, "")})
        with self.assertRaises(ma.WafBlocked):
            ma.do_online_beat(fc, cfg, st, now=_at(9, 0))
        fc = _FakeClient({"/": (200, "<title class='slg-title'>安全验证</title>")})
        with self.assertRaises(ma.WafBlocked):
            ma.do_online_beat(fc, cfg, st, now=_at(9, 0))

    def test_beat_not_logged_in(self):
        cfg = _online_cfg()
        st = {}
        fc = _FakeClient({"/": (200, '<html data-logged-in="false"></html>')})
        with self.assertRaises(ma.NotLoggedIn):
            ma.do_online_beat(fc, cfg, st, now=_at(9, 0))

    def test_beat_non_200_sets_retry(self):
        cfg = _online_cfg(retry_minutes=10)
        st = {"online_beats": 5, "online_cursor": 1}
        fc = _FakeClient({"/whats-new/": (502, "bad gateway")})
        now = _at(9, 0)
        bt = ma.do_online_beat(fc, cfg, st, now=now)
        self.assertFalse(bt["ok"])
        self.assertEqual(bt["status"], 502)
        self.assertEqual(bt["beats"], 5)                 # 失败不涨次数
        self.assertEqual(st["online_cursor"], 1)         # 游标不动
        self.assertEqual(st["online_next"], now + 600)   # 按 retry_minutes 退避

    def test_beat_empty_paths_falls_back(self):
        cfg = _online_cfg(paths=[])
        st = {}
        fc = _FakeClient({})
        bt = ma.do_online_beat(fc, cfg, st, now=_at(9, 0))
        self.assertTrue(bt["ok"])
        self.assertEqual(bt["path"], "/")

    def test_fmt_span_and_clock(self):
        self.assertEqual(ma._fmt_span(30), "30 秒")
        self.assertEqual(ma._fmt_span(60), "1 分钟")
        self.assertEqual(ma._fmt_span(3600), "1 小时")
        self.assertEqual(ma._fmt_span(9000), "2 小时 30 分")
        now = _at(9, 0)
        self.assertEqual(ma._fmt_clock(_at(10, 5), now), "10:05")
        self.assertEqual(ma._fmt_clock(_at(8, 0, d=2), now), "明天 08:00")
        self.assertEqual(ma._fmt_clock(_at(8, 0, d=5), now), "01-05 08:00")
        self.assertEqual(ma._fmt_clock(0, now), "—")


class TestConfig(unittest.TestCase):
    """配置体系：默认值、说明、迁移、示例文件、schema 是否互相对得上。"""

    @staticmethod
    def _leaf_paths(node, prefix=""):
        out = []
        for k, v in node.items():
            path = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict) and path != "cookies":
                out.extend(TestConfig._leaf_paths(v, path))
            else:
                out.append(path)
        return out

    @staticmethod
    def _schema_leaves(node, prefix=""):
        out = {}
        for k, p in node.get("properties", {}).items():
            path = f"{prefix}.{k}" if prefix else k
            if isinstance(p, dict) and "properties" in p:
                out.update(TestConfig._schema_leaves(p, path))
            else:
                out[path] = p
        return out

    def test_config_notes_cover_every_default_leaf(self):
        leaves = self._leaf_paths(ma.DEFAULT_CONFIG)
        self.assertEqual(sorted(leaves), sorted(ma.CONFIG_NOTES.keys()))
        for path in leaves:
            self.assertTrue(str(ma.CONFIG_NOTES[path]).strip(), path)

    def test_migrate_legacy_top_level_keys(self):
        old = {"auto_deposit": False, "deposit_reserve": 12.5, "cookies": {"a": "b"}}
        got = ma.migrate_config(old)
        self.assertNotIn("auto_deposit", got)
        self.assertNotIn("deposit_reserve", got)
        self.assertFalse(got["bank"]["auto_deposit"])
        self.assertEqual(got["bank"]["deposit_reserve"], 12.5)
        self.assertEqual(got["cookies"], {"a": "b"})

    def test_migrate_keeps_new_bank_values(self):
        # 新结构里已经写了 bank 分组时，以新值为准，不被旧顶层键盖掉
        data = {"auto_deposit": False, "bank": {"auto_deposit": True}}
        got = ma.migrate_config(data)
        self.assertTrue(got["bank"]["auto_deposit"])
        self.assertNotIn("auto_deposit", got)

    def test_migrate_non_dict(self):
        self.assertEqual(ma.migrate_config(None), {})
        self.assertEqual(ma.migrate_config([1]), {})

    def test_bank_page_path(self):
        self.assertEqual(ma.bank_page_path({}), "/tool-shop/bank/")
        self.assertEqual(ma.bank_page_path({"bank": {"page_path": "/x/bank/"}}), "/x/bank/")
        self.assertEqual(ma.bank_page_path({"bank": {"page_path": ""}}), "/tool-shop/bank/")

    def test_mask_config_hides_cookies(self):
        cfg = ma._deep_merge(ma.DEFAULT_CONFIG, {"cookies": {"xf_user": "secret", "xf_session": "s"}})
        masked = ma._mask_config(cfg)
        self.assertNotIn("secret", repr(masked))
        self.assertEqual(masked["cookies"], "<已配置 2 项>")
        # 原对象不能被改
        self.assertEqual(cfg["cookies"]["xf_user"], "secret")
        # 没配 cookie 时保持原样
        empty = ma._mask_config(ma._deep_merge(ma.DEFAULT_CONFIG, {"cookies": {}}))
        self.assertEqual(empty["cookies"], {})

    def test_apply_runtime_config(self):
        old = dict(ma._RUNTIME)
        try:
            ma.apply_runtime_config(ma._deep_merge(ma.DEFAULT_CONFIG, {
                "human": {"pause_scale": 2.5, "typing_min": 0.1},
                "logging": {"max_bytes": 1024, "history_max_lines": 10},
            }))
            self.assertAlmostEqual(ma._RUNTIME["pause_scale"], 2.5)
            self.assertAlmostEqual(ma._RUNTIME["typing_min"], 0.1)
            self.assertEqual(ma._RUNTIME["log_max_bytes"], 1024)
            self.assertEqual(ma._RUNTIME["history_max_lines"], 10)
            # 负数 / 越界被钳到合法范围
            ma.apply_runtime_config(ma._deep_merge(ma.DEFAULT_CONFIG, {
                "human": {"pause_scale": -3, "typing_cap": 0},
                "logging": {"max_bytes": -1},
            }))
            self.assertEqual(ma._RUNTIME["pause_scale"], 0.0)
            self.assertEqual(ma._RUNTIME["typing_cap"], 1.0)
            self.assertEqual(ma._RUNTIME["log_max_bytes"], 0)
        finally:
            ma._RUNTIME.update(old)

    def test_load_config_missing_file_uses_defaults(self):
        import tempfile
        old_path = ma.CONFIG_PATH
        try:
            with tempfile.TemporaryDirectory() as d:
                ma.CONFIG_PATH = os.path.join(d, "config.json")
                cfg = ma.load_config()
                self.assertEqual(cfg["daemon"]["tick_seconds"], ma.DEFAULT_CONFIG["daemon"]["tick_seconds"])
                self.assertEqual(cfg["cookies"], {})
                # 只写一部分键：缺的用默认值，旧顶层键迁移
                with open(ma.CONFIG_PATH, "w", encoding="utf-8") as f:
                    f.write('{"auto_deposit": false, "deposit_reserve": 5, "water_reply": {"enabled": false}}')
                cfg = ma.load_config()
                self.assertFalse(cfg["water_reply"]["enabled"])
                self.assertFalse(cfg["bank"]["auto_deposit"])
                self.assertEqual(cfg["bank"]["deposit_reserve"], 5)
                self.assertTrue(cfg["red_packet"]["enabled"])
                self.assertEqual(len(cfg["water_reply"]["messages"]), len(ma.WATER_REPLIES))
        finally:
            ma.CONFIG_PATH = old_path

    def test_example_config_matches_defaults(self):
        import json
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "config.example.json"), encoding="utf-8") as f:
            ex = json.load(f)
        self.assertEqual(ex.pop("$schema", None), "./config.schema.json")
        self.assertEqual(ex, ma.DEFAULT_CONFIG)

    def test_schema_matches_defaults(self):
        import json
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "config.schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        leaves = self._schema_leaves(schema)
        self.assertEqual(sorted(leaves.keys()), sorted(self._leaf_paths(ma.DEFAULT_CONFIG)))
        for path, p in leaves.items():
            self.assertTrue(str(p.get("description", "")).strip(), path)
            self.assertIn("default", p, path)
        # 只读一个键并做严格校验（未装 jsonschema 就跳过）
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema 未安装")
        with open(os.path.join(root, "config.example.json"), encoding="utf-8") as f:
            ex = json.load(f)
        jsonschema.validate(ex, schema)
        jsonschema.validate({"$schema": "./config.schema.json", "bank": {"deposit_reserve": 3},
                             "daemon": {"window_start": "08:00"}}, schema)


class _EchoHandler(http.server.BaseHTTPRequestHandler):
    """本地测试用小服务器：回显请求、发 Cookie、重定向、返回 468。"""

    def log_message(self, *args):
        """测试时不往终端打访问日志。"""
        pass

    def _send(self, code, body, extra=None):
        """发一个 UTF-8 文本响应，extra 是额外响应头列表。"""
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        """按路径给不同响应。"""
        if self.path == "/setcookie":
            self._send(200, "set", [("Set-Cookie", "sid=abc; Path=/")])
        elif self.path == "/redirect":
            self._send(302, "go", [("Location", "/hello")])
        elif self.path == "/waf":
            self._send(468, "<div class=\"slg-title\">challenge</div>")
        elif self.path == "/echo":
            self._send(200, "|".join([
                self.headers.get("Cookie", ""),
                self.headers.get("User-Agent", ""),
                self.headers.get("X-Test", ""),
            ]))
        else:
            self._send(200, "hello")

    def do_POST(self):
        """回显 POST 正文和 Content-Type。"""
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8")
        self._send(200, raw + "|" + self.headers.get("Content-Type", ""))


class TestUrllibBackend(unittest.TestCase):
    """标准库 urllib 会话：不装 requests 也能跑。"""

    @classmethod
    def setUpClass(cls):
        """起一个本地 HTTP 服务。"""
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), _EchoHandler)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever)
        cls.thread.daemon = True
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        """关掉本地服务。"""
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=5)

    def test_get_and_headers(self):
        """GET 返回正文，自定义 UA 和请求头都会带过去。"""
        s = ma._UrllibSession()
        s.headers.update({"User-Agent": "UA-test"})
        r = s.request("GET", self.base + "/echo", headers={"X-Test": "1"}, timeout=5)
        self.assertEqual(r.status_code, 200)
        parts = r.text.split("|")
        self.assertEqual(parts[1], "UA-test")
        self.assertEqual(parts[2], "1")

    def test_cookie_set_and_sent(self):
        """手动写入的 Cookie 会随请求发出；服务端 Set-Cookie 也会被记住。"""
        s = ma._UrllibSession()
        s.cookies.set("xf_user", "42", domain="127.0.0.1", path="/")
        r = s.request("GET", self.base + "/echo", timeout=5)
        self.assertIn("xf_user=42", r.text)
        s.request("GET", self.base + "/setcookie", timeout=5)
        names = {c.name: c.value for c in s.cookies}
        self.assertEqual(names.get("sid"), "abc")
        r2 = s.request("GET", self.base + "/echo", timeout=5)
        self.assertIn("sid=abc", r2.text)

    def test_redirect_followed(self):
        """302 自动跟随到目标页。"""
        s = ma._UrllibSession()
        r = s.request("GET", self.base + "/redirect", timeout=5)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.text, "hello")

    def test_http_error_status_returned(self):
        """非 2xx（含 WAF 的 468）当普通响应返回，不抛异常。"""
        s = ma._UrllibSession()
        r = s.request("GET", self.base + "/waf", timeout=5)
        self.assertEqual(r.status_code, 468)
        self.assertIn("slg-title", r.text)

    def test_post_form_encoded(self):
        """POST 字典会按表单编码，并带上 Content-Type。"""
        s = ma._UrllibSession()
        r = s.request("POST", self.base + "/echo", data={"a": "1", "b": "中文"}, timeout=5)
        self.assertIn("a=1&b=%E4%B8%AD%E6%96%87", r.text)
        self.assertIn("application/x-www-form-urlencoded", r.text)

    def test_minebbs_client_uses_urllib_without_requests(self):
        """MINEBBS_HTTP=urllib 时客户端走标准库会话。"""
        old = os.environ.get("MINEBBS_HTTP")
        os.environ["MINEBBS_HTTP"] = "urllib"
        try:
            client = ma.MineBBS(copy.deepcopy(ma.DEFAULT_CONFIG))
            self.assertEqual(client.backend, "urllib")
            self.assertIsInstance(client.s, ma._UrllibSession)
        finally:
            if old is None:
                os.environ.pop("MINEBBS_HTTP", None)
            else:
                os.environ["MINEBBS_HTTP"] = old


class TestHistoryUpdateAutostart(unittest.TestCase):
    """history / update / autostart / cookie --check 的离线测试。"""

    def test_ver_tuple_and_compare(self):
        self.assertEqual(ma._ver_tuple("v2.4.0"), (2, 4, 0))
        self.assertEqual(ma._ver_tuple("2.4"), (2, 4, 0))
        self.assertGreater(ma._ver_tuple("v2.4.0"), ma._ver_tuple("v2.3.7"))
        self.assertFalse(ma._ver_tuple("v2.4.0") > ma._ver_tuple("2.4.0"))

    def test_check_update_payload(self):
        with open(ma.__file__, encoding="utf-8") as f:
            src = f.read()
        fake = re.sub(r'^VERSION = "[^"]+"', 'VERSION = "9.9.9"', src, count=1, flags=re.M)
        self.assertEqual(ma._check_update_payload(fake.encode("utf-8"), "v9.9.9"), "9.9.9")
        with self.assertRaises(ValueError):
            ma._check_update_payload(fake.encode("utf-8"), "v9.9.8")
        with self.assertRaises(ValueError):
            ma._check_update_payload(b"too small", "v9.9.9")

    def test_update_picks_highest_mirror(self):
        def payload(v):
            return ('#!/usr/bin/env python3\n# MineBBS minebbs_auto\nVERSION = "%s"\n' % v + "#" * 21000).encode("utf-8")

        class Resp:
            def __init__(self, data):
                self.data = data

        def fake_get(url, timeout=30, limit=4 * 1024 * 1024):
            if "github.com" in url:
                raise OSError("github 不通")
            if "cdn.jsdelivr.net" in url:
                return payload("2.5.1")
            if "gcore.jsdelivr.net" in url:
                return payload("2.5.2")
            if "fastly.jsdelivr.net" in url:
                return payload("2.5.0")
            raise OSError("testingcf 超时")

        args = argparse.Namespace(force=False, check=True)
        buf = io.StringIO()
        with mock.patch.object(ma, "VERSION", "2.5.0"), \
                mock.patch.object(ma, "_http_get_bytes", fake_get), \
                mock.patch("sys.stdout", buf):
            rc = ma.cmd_update(args)
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("最新版本  v2.5.2", out)
        self.assertIn("v2.5.0 → v2.5.2", out)
        self.assertNotIn("已经是最新版", out)

    def test_update_rejects_downgrade_from_mirror(self):
        def payload(v):
            return ('#!/usr/bin/env python3\n# MineBBS minebbs_auto\nVERSION = "%s"\n' % v + "#" * 21000).encode("utf-8")

        def fake_get(url, timeout=30, limit=4 * 1024 * 1024):
            if "github.com" in url:
                raise OSError("github 不通")
            return payload("2.5.0")

        args = argparse.Namespace(force=True, check=False)
        buf = io.StringIO()
        with mock.patch.object(ma, "_http_get_bytes", fake_get), \
                mock.patch("sys.stdout", buf):
            rc = ma.cmd_update(args)
        out = buf.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("查不到最新版本", out)

    def test_apply_update_replaces_atomically(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "minebbs_auto.py")
            with open(path, "w", encoding="utf-8") as f:
                f.write("old")
            os.chmod(path, 0o755)
            ma._apply_update(b"new-content", path)
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"new-content")
            self.assertFalse(os.path.exists(path + ".update"))
            self.assertTrue(os.stat(path).st_mode & 0o100)

    def test_history_records(self):
        import tempfile
        old = ma.HISTORY_PATH
        try:
            with tempfile.TemporaryDirectory() as d:
                ma.HISTORY_PATH = os.path.join(d, "history.jsonl")
                with open(ma.HISTORY_PATH, "w", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "ts": 1798256685, "date": "2026-12-26", "signed": True,
                        "red_earned": 3.2, "deposited": 146.0, "deposit_after": 4967.0,
                        "water": True,
                    }, ensure_ascii=False) + "\n")
                self.assertEqual(ma.cmd_history(argparse.Namespace(limit=5, json=True)), 0)
                self.assertEqual(ma.cmd_history(argparse.Namespace(limit=5, json=False)), 0)
                self.assertEqual(ma.load_history(5)[0]["signed"], True)
        finally:
            ma.HISTORY_PATH = old

    def test_history_empty(self):
        import tempfile
        old = ma.HISTORY_PATH
        try:
            with tempfile.TemporaryDirectory() as d:
                ma.HISTORY_PATH = os.path.join(d, "history.jsonl")
                self.assertEqual(ma.cmd_history(argparse.Namespace(limit=5, json=False)), 0)
        finally:
            ma.HISTORY_PATH = old

    def test_cookie_check_without_config(self):
        import tempfile
        old = ma.CONFIG_PATH
        try:
            with tempfile.TemporaryDirectory() as d:
                ma.CONFIG_PATH = os.path.join(d, "config.json")
                rc = ma.cmd_cookie(argparse.Namespace(check=True, raw=[]))
                self.assertEqual(rc, 3)
        finally:
            ma.CONFIG_PATH = old

    def test_termux_boot_script(self):
        text = ma._termux_boot_script("/data/data/com.termux/files/home/minebbs-auto")
        self.assertTrue(text.startswith("#!/data/data/com.termux/files/usr/bin/sh\n"))
        self.assertIn("termux-wake-lock", text)
        self.assertIn("cd /data/data/com.termux/files/home/minebbs-auto || exit 1", text)
        self.assertIn("python3 minebbs_auto.py daemon start", text)
        spaced = ma._termux_boot_script("/tmp/my app/minebbs-auto")
        self.assertIn("cd '/tmp/my app/minebbs-auto'", spaced)

    def test_systemd_unit(self):
        unit = ma._systemd_unit("/home/u/minebbs-auto", "/usr/bin/python3",
                                "/home/u/minebbs-auto/minebbs_auto.py")
        self.assertIn('ExecStart="/usr/bin/python3" "/home/u/minebbs-auto/minebbs_auto.py" daemon run', unit)
        self.assertIn("Restart=on-failure", unit)
        self.assertIn("WantedBy=default.target", unit)

    def test_launchd_plist(self):
        import plistlib
        data = ma._launchd_plist("/x/minebbs_auto.py", "/usr/bin/python3")
        d = plistlib.loads(data)
        self.assertEqual(d["Label"], "com.minebbs-auto")
        self.assertEqual(d["ProgramArguments"][-2:], ["daemon", "run"])
        self.assertTrue(d["RunAtLoad"])

    def test_autostart_paths(self):
        import tempfile
        old = os.environ.get("HOME")
        with tempfile.TemporaryDirectory() as d:
            os.environ["HOME"] = d
            try:
                self.assertEqual(ma._autostart_path("termux"),
                                 os.path.join(d, ".termux", "boot", "minebbs-auto.sh"))
                self.assertEqual(ma._autostart_path("systemd"),
                                 os.path.join(d, ".config", "systemd", "user", "minebbs-auto.service"))
                self.assertEqual(ma._autostart_path("launchd"),
                                 os.path.join(d, "Library", "LaunchAgents", "com.minebbs-auto.plist"))
                self.assertEqual(ma._autostart_path("unsupported"), "")
            finally:
                if old is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old


class TestDynamicPanelAndScanLimit(unittest.TestCase):
    """v2.5.0 新增：Cookie 回显、巡检时限、动态资料解析、状态卡排版。"""

    def test_cookie_uid(self):
        cfg = {"cookies": {"xf_user": "136214%2CXJ26I7lv6GmJmxVCn2G"}}
        self.assertEqual(ma.cookie_uid(cfg), 136214)
        self.assertEqual(ma.cookie_uid({"cookies": {"xf_user": "42,abc"}}), 42)
        self.assertIsNone(ma.cookie_uid({"cookies": {}}))
        self.assertIsNone(ma.cookie_uid({}))

    def test_parse_member(self):
        html = """<html><h1 class="username"><span>忧渊(老婆控)</span></h1>
        <dl><dt>在线时长</dt><dd>12 日 3 时 4 分 5 秒</dd>
        <dt>注册时间</dt><dd>2021/08/16， 14:20</dd>
        <dt>消息</dt><dd>1,234</dd></dl></html>"""
        p = ma.parse_member(html)
        self.assertEqual(p.get("online"), "12 日 3 时 4 分 5 秒")
        self.assertEqual(p.get("joined"), "2021/08/16， 14:20")
        self.assertEqual(p.get("messages"), "1,234")
        self.assertTrue(any(k == "在线时长" for k, _ in p["fields"]))

    def test_fetch_profile_without_uid(self):
        self.assertEqual(ma.fetch_profile(None, {"cookies": {}}), {})

    def test_cookie_input_is_visible(self):
        self.assertFalse(hasattr(ma, "getpass"))
        self.assertNotIn("不回显", open(ma.__file__, encoding="utf-8").read())

    def test_defaults_for_new_keys(self):
        self.assertEqual(ma.DEFAULT_CONFIG["red_packet"]["scan_timeout_seconds"], 60)
        self.assertEqual(ma.DEFAULT_CONFIG["ui"]["live_refresh_seconds"], 60)
        self.assertIn("red_packet.scan_timeout_seconds", ma.CONFIG_NOTES)
        self.assertIn("ui.live_refresh_seconds", ma.CONFIG_NOTES)

    def test_scan_timeout_stops_early(self):
        old_disc = ma.discover_red_threads
        old_pause = ma.human_pause
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: {
                "https://x/t%d" % i: "t" for i in range(10)
            }
            ma.human_pause = lambda a, b: None

            class SlowClient:
                def __init__(self):
                    self.calls = 0

                def get(self, url):
                    self.calls += 1
                    time.sleep(0.08)
                    return 200, BONUS_HTML_EMPTY

            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0.2
            cfg["red_packet"]["recheck_hours"] = 0
            st = {}
            cli = SlowClient()
            rr = ma.scan_red_packets(cli, cfg, st)
            self.assertTrue(rr["timed_out"])
            self.assertLessEqual(rr["scanned"], 3)
            self.assertLess(cli.calls, 10)
            self.assertGreaterEqual(rr["elapsed"], 0.15)
        finally:
            ma.discover_red_threads = old_disc
            ma.human_pause = old_pause

    def test_scan_without_timeout_finishes(self):
        old_disc = ma.discover_red_threads
        old_pause = ma.human_pause
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: {
                "https://x/t1": "t"
            }
            ma.human_pause = lambda a, b: None

            class FastClient:
                def get(self, url):
                    return 200, BONUS_HTML_EMPTY

            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0
            cfg["red_packet"]["recheck_hours"] = 0
            rr = ma.scan_red_packets(FastClient(), cfg, {})
            self.assertFalse(rr["timed_out"])
            self.assertEqual(rr["scanned"], 1)
            self.assertIn("elapsed", rr)
        finally:
            ma.discover_red_threads = old_disc
            ma.human_pause = old_pause

    def test_status_box_lines_fit(self):
        app = object.__new__(ma.App)
        app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        app.cfg["cookies"] = {"xf_user": "136214%2Cabc"}
        app.snap = {
            "username": "忧渊(老婆控)", "signed": True, "signed_count": 339,
            "sign_count": 128, "month_reward": 350.0, "wallet": 196.92,
        }
        app.bank = {"deposit": 4967.0, "rate": 0.05, "last_interest": "2026/12/26， 11:44"}
        app.profile = {"online": "12 日 3 时 4 分 5 秒", "joined": "2021/08/16， 14:20"}
        app.state = {}
        app.err = None
        app.last_live = time.time()
        box = app._status_box(42)
        lines = re.sub(r"\x1b\[[0-9;]*m", "", box).splitlines()
        self.assertTrue(lines)
        for ln in lines:
            if ln.strip():
                self.assertEqual(ma.dw(ln), 44, ln)

    # ---- v2.5.1：小终端自适应 / 整帧输出 / 主循环按键回归 ---------------

    def _view_app(self, rows=27, cols=44):
        app = object.__new__(ma.App)
        app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        app.cfg["cookies"] = {"xf_user": "136214%2Cabc"}
        app.snap = {
            "username": "忧渊(老婆控)", "signed": True, "signed_count": 349,
            "sign_count": 7, "month_reward": 350.0, "wallet": 196.92,
        }
        app.bank = {"deposit": 4967.0, "rate": 0.05, "last_interest": "2026/12/26， 11:44"}
        app.profile = {"online": "2 日 6 时 34 分 32 秒", "joined": "2021/08/16， 14:20",
                       "messages": "65", "resources": "12", "likes": "7"}
        app.state = {}
        app.err = None
        app.last_live = time.time()
        return app

    def test_scan_spin_label(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        self.assertIn("60", ma.scan_spin_label(cfg))
        cfg["red_packet"]["scan_timeout_seconds"] = 0
        self.assertIn("不限时", ma.scan_spin_label(cfg))

    def test_compact_status_box_fits(self):
        app = self._view_app()
        box = app._status_box(42, compact=True)
        clean = re.sub(r"\x1b\[[0-9;]*m", "", box)
        lines = clean.splitlines()
        self.assertLessEqual(len(lines), 8)
        self.assertIn("钱包 196.92", clean)
        self.assertIn("银行 4,967.00", clean)
        self.assertIn("今日已签", clean)
        for ln in lines:
            if ln.strip():
                self.assertLessEqual(ma.dw(ln), 44, ln)

    def test_draw_adapts_to_terminal_rows(self):
        app = self._view_app()
        with mock.patch.object(ma, "load_history", return_value=[]), \
                mock.patch.object(ma, "daemon_status", return_value={"running": False}):
            for rows, cols, want_compact in ((27, 44, True), (24, 40, True), (42, 46, False)):
                buf = io.StringIO()
                with mock.patch.object(ma, "term_rows", lambda r=rows: r), \
                        mock.patch.object(ma, "term_cols", lambda c=cols: c), \
                        mock.patch("sys.stdout", buf):
                    app.draw(0)
                text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.getvalue())
                lines = text.splitlines()
                self.assertTrue(buf.getvalue().startswith("\033[3J\033[2J\033[H"))
                self.assertLessEqual(len(lines), rows, (rows, len(lines)))
                if want_compact:
                    self.assertIn("今日状态", text)
                    self.assertNotIn("自动运行", text)
                else:
                    self.assertIn("自动运行", text)
                for ln in lines:
                    if ln.strip():
                        self.assertLessEqual(ma.dw(ln), cols, ln)

    def test_full_frame_falls_back_when_too_tall(self):
        app = self._view_app()
        orig = app._status_box

        def big_box(W, compact=False):
            if compact:
                return orig(W, compact=True)
            return orig(W) + "\n" + "\n".join(["  │ 占位 │"] * 15)

        app._status_box = big_box
        hist = [{"date": "2026-12-26", "signed": True, "red_earned": 3.2, "deposited": 146.0}]
        buf = io.StringIO()
        with mock.patch.object(ma, "term_rows", lambda: 38), \
                mock.patch.object(ma, "term_cols", lambda: 46), \
                mock.patch.object(ma, "load_history", return_value=hist), \
                mock.patch.object(ma, "daemon_status", return_value={"running": True}), \
                mock.patch("sys.stdout", buf):
            app.draw(0)
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.getvalue())
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 38)
        self.assertIn("今日状态", text)
        self.assertNotIn("自动运行", text)

    def test_tight_compact_fits_20_rows(self):
        app = self._view_app()
        buf = io.StringIO()
        with mock.patch.object(ma, "term_rows", lambda: 20), \
                mock.patch.object(ma, "term_cols", lambda: 40), \
                mock.patch.object(ma, "daemon_status", return_value={"running": False}), \
                mock.patch("sys.stdout", buf):
            app.draw(0)
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.getvalue())
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 20)
        self.assertIn("09  退出", text)
        self.assertIn("q 退出", text)

    def test_draw_compact_handles_errors_and_long_values(self):
        cases = [("waf", "安全盾"), ("login", "登录态失效"), ("no_cookie", "还没配置 Cookie")]
        for err, needle in cases:
            app = self._view_app()
            app.err = err
            buf = io.StringIO()
            with mock.patch.object(ma, "term_rows", lambda: 20), \
                    mock.patch.object(ma, "term_cols", lambda: 40), \
                    mock.patch("sys.stdout", buf):
                app.draw(0)
            text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.getvalue())
            self.assertLessEqual(len(text.splitlines()), 20)
            self.assertTrue(needle in text, err)
        app = self._view_app()
        app.snap.update({"username": "超长用户名" * 20, "wallet": 123456789012345.67})
        app.bank["deposit"] = 987654321098765.43
        app.profile["online"] = "99 日 23 时 59 分 59 秒（很长很长）" * 4
        buf = io.StringIO()
        with mock.patch.object(ma, "term_rows", lambda: 24), \
                mock.patch.object(ma, "term_cols", lambda: 40), \
                mock.patch.object(ma, "daemon_status", return_value={"running": True}), \
                mock.patch("sys.stdout", buf):
            app.draw(0)
        clean = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", buf.getvalue())
        self.assertLessEqual(len(clean.splitlines()), 24)
        for ln in clean.splitlines():
            if ln.strip():
                self.assertLessEqual(ma.dw(ln), 40, ln)

    def test_loop_keys_and_refresh(self):
        app = self._view_app()
        keys = ["down", "down", "up", "k", "j", "x", "r", "9"]
        drawn = []
        calls = {"boot": 0}

        def boot():
            calls["boot"] += 1
            app.err = None

        app.bootstrap = boot
        app.draw = lambda idx: drawn.append(idx)
        seq = list(keys)

        def fake_key(timeout=None):
            return seq.pop(0) if seq else "q"

        buf = io.StringIO()
        with mock.patch.object(ma, "read_key", fake_key), \
                mock.patch.object(ma, "screen_clear", lambda: None), \
                mock.patch("sys.stdout", buf):
            app.loop()
        self.assertEqual(calls["boot"], 2)
        self.assertEqual(drawn[0], 0)
        self.assertEqual(drawn[-1], 1)  # 数字 9 直达退出，不再等回车
        self.assertIn("下次见", buf.getvalue())
        self.assertEqual(seq, [])

    def test_draw_frame_clears_scrollback(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            ma.draw_frame(["\033[32mhi\033[0m", "x"])
        self.assertEqual(buf.getvalue(), "\033[3J\033[2J\033[H\033[32mhi\033[0m\nx\n")


class TestAutoDeposit(unittest.TestCase):
    """自动存银行：保留零钱、开关、面板余额同步与刷新时顺手结算。"""

    @staticmethod
    def _bank_page(wallet, deposit):
        return (
            '<dl><dt><label>当前存款</label></dt><dd>%s 金粒</dd></dl>'
            '<dl><dt><label>每日利息</label></dt><dd>0.05%%</dd></dl>'
            '上次收取：<time title="2026/12/26， 11:44">今天</time>'
            '<dl><dt>金粒</dt><dd>%s</dd></dl>'
        ) % (f"{deposit:,.2f}", f"{wallet:.2f}")

    FORM = ('<form action="/tool-shop/bank/1/deposit" method="post">'
            '<input type="hidden" name="_xfToken" value="tok">'
            '<input type="text" name="points" value="">'
            '<button type="submit" name="_xfConfirm" value="1">存</button></form>')

    def _client(self, wallet, deposit=4967.0):
        page = "/tool-shop/bank/"
        dep = "/tool-shop/bank/1/deposit"

        class BankClient:
            def __init__(self):
                self.wallet = wallet
                self.deposit = deposit
                self.posts = []
                self.synced = 0

            def get(self, path, **kw):
                if path == page:
                    return 200, TestAutoDeposit._bank_page(self.wallet, self.deposit)
                if path == dep:
                    return 200, TestAutoDeposit.FORM
                return 404, ""

            def post(self, path, data, **kw):
                self.posts.append((path, dict(data)))
                amt = float(data["points"])
                self.wallet = round(self.wallet - amt, 2)
                self.deposit = round(self.deposit + amt, 2)
                return 200, "{}"

            def sync_cookies(self):
                self.synced += 1

        return BankClient()

    def test_deposit_keeps_zero_reserve(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cli = self._client(196.92)
        bk = ma.do_deposit(cli, cfg)
        self.assertEqual(bk["deposited"], 196.0)
        self.assertAlmostEqual(bk["wallet_after"], 0.92)
        self.assertAlmostEqual(bk["deposit_after"], 5163.0)
        self.assertEqual(cli.posts[0][1]["points"], "196.00")

    def test_deposit_respects_reserve(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["bank"]["deposit_reserve"] = 10
        cli = self._client(196.92)
        bk = ma.do_deposit(cli, cfg)
        self.assertEqual(bk["deposited"], 186.0)
        self.assertAlmostEqual(bk["wallet_after"], 10.92)

    def test_deposit_under_one_skips_post(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cli = self._client(0.92)
        bk = ma.do_deposit(cli, cfg)
        self.assertTrue(bk["skipped"])
        self.assertEqual(bk["deposited"], 0.0)
        self.assertEqual(cli.posts, [])

    def test_deposit_switch_and_force(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["bank"]["auto_deposit"] = False
        cli = self._client(50.0)
        bk = ma.do_deposit(cli, cfg)
        self.assertTrue(bk["skipped"])
        self.assertEqual(cli.posts, [])
        bk2 = ma.do_deposit(cli, cfg, force=True)
        self.assertEqual(bk2["deposited"], 50.0)
        self.assertEqual(len(cli.posts), 1)

    def test_apply_bank_result_updates_panel_cache(self):
        app = object.__new__(ma.App)
        app.snap = {"wallet": 196.92}
        app.bank = {"deposit": 4967.0, "rate": 0.05, "last_interest": "2026/12/26， 11:44"}
        app._apply_bank_result({"deposited": 196.0, "wallet_after": 0.92,
                                "deposit_after": 5163.0, "rate": 0.05})
        self.assertAlmostEqual(app.snap["wallet"], 0.92)
        self.assertAlmostEqual(app.bank["deposit"], 5163.0)
        self.assertAlmostEqual(app.bank["wallet"], 0.92)
        self.assertEqual(app.bank["last_interest"], "2026/12/26， 11:44")

    def test_auto_sweep_only_when_balance_above_reserve(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        calls = []

        def fake_deposit(client, cfg, force=False):
            calls.append(force)
            return {"deposited": 196.0, "wallet_after": 0.92, "deposit_after": 5163.0, "rate": 0.05}

        app = object.__new__(ma.App)
        app.cfg = cfg
        app.snap = {"wallet": 196.92}
        app.bank = {"deposit": 4967.0, "rate": 0.05, "wallet": 196.92}
        app.client = mock.Mock()
        with mock.patch.object(ma, "do_deposit", fake_deposit):
            bk = app._auto_sweep_bank()
            self.assertEqual(bk["deposited"], 196.0)
            self.assertEqual(calls, [False])
            # 同步后钱包只剩 0.92，再刷不会重复 POST
            self.assertIsNone(app._auto_sweep_bank())
            self.assertEqual(len(calls), 1)
            # 开关关掉就不动
            cfg["bank"]["auto_deposit"] = False
            app.bank["wallet"] = 999.0
            self.assertIsNone(app._auto_sweep_bank())
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)