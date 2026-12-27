#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.16 单元测试：红包搜索扩围、仅标题检索、全量末页补查与零点前兜底签到。

覆盖：
1. 版本号、安装回退标签、文档与更新日志同步到 2.6.18；
2. 红包默认关键词 / 标题词 / 水区总页数 / search_title_only 与示例、Schema 一致；
3. migrate_config 只升级仍保持旧默认值的红包配置，保留自定义设置；
4. search_threads(title_only=True) 提交 c[title_only]=1，默认不附带；
5. discover_red_threads(full=True) 对全部关键词使用仅标题检索且不移动游标；
6. thread_last_page_url 从分页链接提取末页；
7. full 巡检首页无表单时补查末页并领取；
8. 无分页链接的主题返回 None；
9. 签到兜底配置、时间计算、启动排期、补签与已签跳过、run_daily 状态记录。

运行：python3 -m pytest -q tests/test_v2616.py
"""
import copy
import datetime
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


PAGE1_NO_FORM = (
    '<html><title>红包 测试帖 | MineBBS 我的世界中文论坛</title><body>'
    '<a href="/threads/test.1/page-2">2</a>'
    '</body></html>'
)
PAGE2_TWO_FORMS = (
    '<html><title>红包 测试帖 | MineBBS 我的世界中文论坛</title><body>'
    '<form action="/posts/201/openBonus"><input name="_xfToken" value="t1"></form>'
    '<form action="/posts/202/openBonus"><input name="_xfToken" value="t2"></form>'
    '</body></html>'
)
EMPTY_PAGE = "<html><body>没有表单</body></html>"


class FakeClient:
    def __init__(self, routes=None, post_html=""):
        self.routes = routes or {}
        self.post_html = post_html
        self.paths = []
        self.posts = []

    def get(self, path, **kw):
        self.paths.append(path)
        return self.routes.get(path, (404, ""))

    def post(self, path, data=None, **kw):
        self.posts.append((path, dict(data or {})))
        return 200, self.post_html


class V2616Tests(unittest.TestCase):
    def test_version_and_docs_synced(self):
        self.assertEqual(ma.VERSION, "2.6.18")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.18"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.18"', _read("install.ps1"))
        self.assertIn("@v2.6.18/install.sh", _read("README.md"))
        self.assertIn("@v2.6.18/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.18]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.18）", _read("docs/方案与规范.md"))
        self.assertIn("v2.6.18", _read("docs/测试报告.md"))
        self.assertIn("red_packet.search_title_only", _read("docs/配置说明.md"))

    def test_red_packet_defaults_and_schema(self):
        rp = ma.DEFAULT_CONFIG["red_packet"]
        self.assertEqual(rp["keywords"], ma.DEFAULT_CONFIG["red_packet"]["keywords"])
        self.assertEqual(len(rp["keywords"]), 24)
        self.assertEqual(rp["title_keywords"], ma.DEFAULT_CONFIG["red_packet"]["title_keywords"])
        self.assertEqual(len(rp["title_keywords"]), 21)
        self.assertEqual(rp["forum_total_pages"], 125)
        self.assertTrue(rp["search_title_only"])
        example = json.loads(_read("config.example.json"))
        example.pop("$schema", None)
        self.assertEqual(example, ma.DEFAULT_CONFIG)
        schema = json.loads(_read("config.schema.json"))
        prop = schema["properties"]["red_packet"]["properties"]
        self.assertEqual(prop["keywords"]["default"], rp["keywords"])
        self.assertEqual(prop["title_keywords"]["default"], rp["title_keywords"])
        self.assertEqual(prop["forum_total_pages"]["default"], 125)
        self.assertTrue(prop["search_title_only"]["default"])

    def test_migrate_config_upgrades_old_red_defaults(self):
        old = {"red_packet": {
            "keywords": ["红包", "发红包", "抢红包", "金粒红包"],
            "title_keywords": ["红包", "福利"],
            "forum_total_pages": 40,
        }}
        out = ma.migrate_config(copy.deepcopy(old))
        self.assertEqual(out["red_packet"]["keywords"], ma.DEFAULT_CONFIG["red_packet"]["keywords"])
        self.assertEqual(out["red_packet"]["title_keywords"],
                         ma.DEFAULT_CONFIG["red_packet"]["title_keywords"])
        self.assertEqual(out["red_packet"]["forum_total_pages"], 125)
        custom = {"red_packet": {
            "keywords": ["我的红包词"],
            "title_keywords": ["我的标题词"],
            "forum_total_pages": 20,
        }}
        out2 = ma.migrate_config(copy.deepcopy(custom))
        self.assertEqual(out2["red_packet"], custom["red_packet"])

    def test_search_threads_title_only_flag(self):
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            cli = FakeClient({
                "/search/": (200, '<input name="_xfToken" value="tok">'),
                "/search/88/?page=2&q=%E5%8F%91%E9%87%91%E7%B2%92&o=relevance": (200, ""),
            }, post_html='<a href="/threads/a.1/">发金粒</a>')
            urls = ma.search_threads(cli, "发金粒", title_only=True)
            self.assertEqual(urls, ["https://www.minebbs.com/threads/a.1/"])
            self.assertEqual(cli.posts[0][1].get("c[title_only]"), "1")
            self.assertEqual(cli.posts[0][1]["keywords"], "发金粒")
            cli2 = FakeClient({
                "/search/": (200, '<input name="_xfToken" value="tok">'),
            }, post_html='<a href="/threads/b.2/">发金粒</a>')
            ma.search_threads(cli2, "发金粒")
            self.assertNotIn("c[title_only]", cli2.posts[0][1])
        finally:
            ma.human_pause = old_pause

    def test_discover_full_uses_title_only_for_all_keywords(self):
        kw_pages = {}
        for kw in ma.DEFAULT_CONFIG["red_packet"]["keywords"]:
            kw_pages[kw] = '<a href="/threads/s.1/">%s</a>' % kw

        class KwClient(FakeClient):
            def post(self, path, data=None, **kw):
                kw = (data or {}).get("keywords", "")
                self.posts.append((path, dict(data or {})))
                return 200, kw_pages.get(kw, "")

        cli = KwClient({
            "/search/": (200, '<input name="_xfToken" value="tok">'),
            "/whats-new/posts/": (200, ""),
            "/whats-new/posts/2/": (200, ""),
            "/forums/water/": (200, ""),
        })
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["red_packet"]["forum_total_pages"] = 1
        st = {"search_cursor": 4, "forum_cursor": 2}
        cands = ma.discover_red_threads(cli, cfg, st, full=True)
        self.assertEqual(st["search_cursor"], 4)
        self.assertEqual(st["forum_cursor"], 2)
        self.assertEqual(len(cli.posts), len(ma.DEFAULT_CONFIG["red_packet"]["keywords"]))
        self.assertTrue(all(p[1].get("c[title_only]") == "1" for p in cli.posts))
        self.assertIn("https://www.minebbs.com/threads/s.1/", cands)

    def test_thread_last_page_url(self):
        html = ('<a href="/threads/a.1/page-2">2</a>'
                '<a href="/threads/a.1/page-12">12</a>'
                '<a href="/threads/b.2/page-99">other</a>')
        self.assertEqual(ma.thread_last_page_url("https://www.minebbs.com/threads/a.1/", html),
                         "https://www.minebbs.com/threads/a.1/page-12")
        self.assertIsNone(ma.thread_last_page_url("https://www.minebbs.com/threads/a.1/",
                                                  "<html>no pages</html>"))

    def test_full_scan_checks_last_page_for_forms(self):
        url = "https://www.minebbs.com/threads/test.1/"
        old_disc = ma.discover_red_threads
        old_claim = ma.claim_red_packet
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: {url: "红包 测试帖"}
            calls = []

            def fake_claim(client, claim, thread_url, msg):
                calls.append((claim["post_id"], thread_url))
                return True, 1.0

            ma.claim_red_packet = fake_claim
            cli = FakeClient({
                url: (200, PAGE1_NO_FORM),
                url.rstrip('/') + "/page-2": (200, PAGE2_TWO_FORMS),
            })
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0
            cfg["red_packet"]["recheck_hours"] = 0
            st = {}
            rr = ma.scan_red_packets(cli, cfg, st, full=True)
            self.assertEqual(rr["scanned"], 1)
            self.assertEqual(len(rr["claimed"]), 2)
            self.assertAlmostEqual(rr["earned"], 2.0)
            self.assertEqual(calls, [("201", url.rstrip('/') + "/page-2"),
                                     ("202", url.rstrip('/') + "/page-2")])
            self.assertIn(url, st["red_checked"])
        finally:
            ma.discover_red_threads = old_disc
            ma.claim_red_packet = old_claim

    def test_full_scan_no_form_last_page_marks_checked(self):
        url = "https://www.minebbs.com/threads/test.1/"
        old_disc = ma.discover_red_threads
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: {url: "测试"}
            cli = FakeClient({
                url: (200, PAGE1_NO_FORM),
                url.rstrip('/') + "/page-2": (200, EMPTY_PAGE),
            })
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0
            cfg["red_packet"]["recheck_hours"] = 0
            st = {}
            rr = ma.scan_red_packets(cli, cfg, st, full=True)
            self.assertEqual(rr["scanned"], 1)
            self.assertEqual(rr["claimed"], [])
            self.assertEqual(rr["queued"], 0)
            self.assertIn(url, st["red_checked"])
            self.assertIn(url.rstrip('/') + "/page-2", cli.paths)
        finally:
            ma.discover_red_threads = old_disc

    def test_signin_config_defaults_and_schema(self):
        sg = ma.DEFAULT_CONFIG["signin"]
        self.assertEqual(sg["reward"], 50)
        self.assertIs(sg["before_midnight"], True)
        self.assertEqual(sg["fallback_time"], "23:10")
        example = json.loads(_read("config.example.json"))["signin"]
        self.assertEqual(example, sg)
        schema = json.loads(_read("config.schema.json"))["properties"]["signin"]["properties"]
        self.assertEqual(schema["before_midnight"]["default"], True)
        self.assertEqual(schema["fallback_time"]["default"], "23:10")
        notes = ma.CONFIG_NOTES
        self.assertIn("signin.before_midnight", notes)
        self.assertIn("signin.fallback_time", notes)

    def test_next_signin_check_ts_schedule(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        base = datetime.datetime(2026, 12, 27, 10, 0, 0)
        ts = ma.next_signin_check_ts(cfg, base=base)
        got = datetime.datetime.fromtimestamp(ts)
        self.assertEqual((got.year, got.month, got.day), (2026, 12, 27))
        self.assertEqual((got.hour, got.minute), (23, 10))
        base2 = datetime.datetime(2026, 12, 27, 23, 30, 0)
        got2 = datetime.datetime.fromtimestamp(ma.next_signin_check_ts(cfg, base=base2))
        self.assertEqual((got2.year, got2.month, got2.day), (2026, 12, 28))
        self.assertEqual((got2.hour, got2.minute), (23, 10))
        cfg["signin"]["before_midnight"] = False
        self.assertEqual(ma.next_signin_check_ts(cfg, base=base), 0)
        cfg["signin"]["before_midnight"] = True
        cfg["signin"]["fallback_time"] = "bad"
        got3 = datetime.datetime.fromtimestamp(ma.next_signin_check_ts(cfg, base=base))
        self.assertEqual((got3.hour, got3.minute), (23, 10))

    def test_prepare_signin_check_startup(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        now = time.mktime(datetime.datetime(2026, 12, 27, 10, 0, 0).timetuple())
        st = {}
        nxt = ma.prepare_signin_check(cfg, st, now=now)
        self.assertGreaterEqual(nxt, now + 3)
        self.assertLessEqual(nxt, now + 8)
        st = {"last_signin_date": "2026-12-27"}
        nxt = ma.prepare_signin_check(cfg, st, now=now)
        got = datetime.datetime.fromtimestamp(nxt)
        self.assertEqual((got.hour, got.minute), (23, 10))
        cfg["signin"]["before_midnight"] = False
        st = {"last_signin_date": "2026-12-26"}
        self.assertEqual(ma.prepare_signin_check(cfg, st, now=now), 0)
        self.assertEqual(st["next_signin_check"], 0)

    def test_run_signin_catchup_signs_and_records(self):
        state = copy.deepcopy(ma.DEFAULT_STATE)
        snap1 = {"signed": False, "wallet": 100.0, "sign_count": 1}
        snap2 = {"signed": True, "wallet": 150.0, "sign_count": 2}
        msgs = []

        class FC:
            def sync_cookies(self):
                pass

        with mock.patch.object(ma, "MineBBS", lambda cfg: FC()), \
             mock.patch.object(ma, "fetch_home", return_value=(None, snap1)), \
             mock.patch.object(ma, "do_signin", return_value=(True, snap2)) as ds, \
             mock.patch.object(ma, "append_history") as ah:
            res = ma.run_signin_catchup(ma.DEFAULT_CONFIG, state, emit=msgs.append)
        self.assertTrue(ds.called)
        self.assertTrue(res["signed"])
        self.assertEqual(res["earned"], 50.0)
        self.assertEqual(state["last_signin_date"], time.strftime("%Y-%m-%d"))
        self.assertGreater(state["last_signin_ts"], 0)
        self.assertTrue(ah.called)
        self.assertTrue(ah.call_args[0][0].get("catchup"))
        self.assertTrue(any("补签成功" in m for m in msgs))

    def test_run_signin_catchup_already_signed(self):
        state = copy.deepcopy(ma.DEFAULT_STATE)
        snap = {"signed": True, "wallet": 150.0, "sign_count": 2}
        msgs = []

        class FC:
            def sync_cookies(self):
                pass

        with mock.patch.object(ma, "MineBBS", lambda cfg: FC()), \
             mock.patch.object(ma, "fetch_home", return_value=(None, snap)), \
             mock.patch.object(ma, "do_signin") as ds, \
             mock.patch.object(ma, "append_history") as ah:
            res = ma.run_signin_catchup(ma.DEFAULT_CONFIG, state, emit=msgs.append)
        self.assertFalse(ds.called)
        self.assertFalse(ah.called)
        self.assertTrue(res["already"])
        self.assertEqual(res["earned"], 0.0)
        self.assertEqual(state["last_signin_date"], time.strftime("%Y-%m-%d"))

    def test_run_daily_records_signin_state(self):
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["red_packet"]["enabled"] = False
        cfg["water_reply"]["enabled"] = False
        cfg["bank"]["auto_deposit"] = False
        cfg["online"]["enabled"] = False
        cfg["vip"]["auto_renew"] = False
        cfg["transfer"]["auto_enabled"] = False
        cfg["shop"]["enabled"] = False
        state = copy.deepcopy(ma.DEFAULT_STATE)
        snap1 = {"username": "u", "signed": False, "wallet": 100.0}
        snap2 = {"username": "u", "signed": True, "wallet": 150.0, "sign_count": 2}

        class FC:
            def sync_cookies(self):
                pass

        with mock.patch.object(ma, "MineBBS", lambda cfg: FC()), \
             mock.patch.object(ma, "fetch_home", return_value=(None, snap1)), \
             mock.patch.object(ma, "do_signin", return_value=(True, snap2)), \
             mock.patch.object(ma, "append_history"):
            rep = ma.run_daily(cfg, state)
        self.assertTrue(rep["signed"])
        self.assertEqual(state["last_signin_date"], rep["date"])
        self.assertGreater(state["last_signin_ts"], 0)
        self.assertGreater(state["next_signin_check"], time.time() - 60)

    def test_signin_catchup_docs_synced(self):
        self.assertIn("signin.before_midnight", _read("docs/配置说明.md"))
        self.assertIn("signin.fallback_time", _read("docs/配置说明.md"))
        self.assertIn("兜底签到", _read("README.md"))
        self.assertIn("兜底签到", _read("docs/使用说明.md"))
        self.assertIn("AE 零点前兜底签到", _read("docs/方案与规范.md"))
        self.assertIn("零点前兜底签到", _read("CHANGELOG.md"))


if __name__ == "__main__":
    unittest.main()
