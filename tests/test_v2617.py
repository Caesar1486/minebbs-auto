#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.17 单元测试：红包关键词再扩围、领取统计与扫描实时进度。

覆盖：
1. 版本号、安装回退标签、文档与更新日志同步到 2.6.17；
2. 红包默认关键词 24 个 / 标题词 21 个与示例、Schema 一致，旧 4/2 与 9/6 默认值都能迁移，自定义保留；
3. load_state 把 red_claimed 旧记录里的 time 补成 ts；
4. red_claim_summary 统计今日与近 7 天红包，兼容 ts 与旧 time 字段；
5. discover_red_threads 通过 on_progress 汇报关键词与水区页进度，回调异常不中断发现；
6. scan_red_packets 把 on_progress 传给发现阶段并汇报检查候选进度。

运行：python3 -m pytest -q tests/test_v2617.py
"""
import copy
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


class FakeClient:
    def __init__(self, routes=None, post_html=""):
        self.routes = routes or {}
        self.post_html = post_html
        self.paths = []
        self.posts = []

    def get(self, path, **kw):
        self.paths.append(path)
        return self.routes.get(path, (200, ""))

    def post(self, path, data=None, **kw):
        self.posts.append((path, dict(data or {})))
        return 200, self.post_html


class V2617Tests(unittest.TestCase):
    def test_version_and_docs_synced(self):
        self.assertEqual(ma.VERSION, "2.6.17")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.17"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.17"', _read("install.ps1"))
        self.assertIn("@v2.6.17/install.sh", _read("README.md"))
        self.assertIn("@v2.6.17/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.17]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.17）", _read("docs/方案与规范.md"))
        self.assertIn("v2.6.17", _read("docs/测试报告.md"))
        self.assertIn("115 项行为参数", _read("README.md"))
        self.assertIn("24 词", _read("docs/配置说明.md"))

    def test_red_packet_defaults_and_migration(self):
        rp = ma.DEFAULT_CONFIG["red_packet"]
        self.assertEqual(len(rp["keywords"]), 24)
        self.assertEqual(len(rp["title_keywords"]), 21)
        for w in ("回帖奖励", "白嫖", "回馈", "庆祝", "送钱", "送钻石"):
            self.assertIn(w, rp["keywords"])
            self.assertIn(w, rp["title_keywords"])
        example = json.loads(_read("config.example.json"))
        example.pop("$schema", None)
        self.assertEqual(example, ma.DEFAULT_CONFIG)
        schema = json.loads(_read("config.schema.json"))
        prop = schema["properties"]["red_packet"]["properties"]
        self.assertEqual(prop["keywords"]["default"], rp["keywords"])
        self.assertEqual(prop["title_keywords"]["default"], rp["title_keywords"])
        # v2.6.15 的 4/2 词与 v2.6.16 的 9/6 词都迁到新默认
        old4 = {"red_packet": {"keywords": ["红包", "发红包", "抢红包", "金粒红包"],
                               "title_keywords": ["红包", "福利"], "forum_total_pages": 40}}
        out4 = ma.migrate_config(copy.deepcopy(old4))
        self.assertEqual(out4["red_packet"]["keywords"], rp["keywords"])
        self.assertEqual(out4["red_packet"]["title_keywords"], rp["title_keywords"])
        old9 = {"red_packet": {"keywords": ["红包", "发红包", "抢红包", "金粒红包",
                                            "发金粒", "送金粒", "领金粒", "金粒", "福利"],
                               "title_keywords": ["红包", "福利", "金粒", "发金粒", "送金粒", "领金粒"]}}
        out9 = ma.migrate_config(copy.deepcopy(old9))
        self.assertEqual(out9["red_packet"]["keywords"], rp["keywords"])
        self.assertEqual(out9["red_packet"]["title_keywords"], rp["title_keywords"])
        # 只迁移旧默认的那一项，用户改过的另一项保留
        mixed = {"red_packet": {"keywords": rp["keywords"], "title_keywords": ["我的标题词"]}}
        out_mix = ma.migrate_config(copy.deepcopy(mixed))
        self.assertEqual(out_mix["red_packet"]["title_keywords"], ["我的标题词"])

    def test_load_state_normalizes_time_to_ts(self):
        td = tempfile.TemporaryDirectory()
        old_path = ma.STATE_PATH
        try:
            path = os.path.join(td.name, "state.json")
            ma.STATE_PATH = path
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"red_claimed": [
                    {"time": 1798301716.34, "url": "a", "amount": 0.01},
                    {"ts": 1798302874, "url": "b", "amount": 1.69},
                    {"url": "c", "amount": 2.0},
                ]}, f)
            st = ma.load_state()
            self.assertEqual(st["red_claimed"][0]["ts"], 1798301716.34)
            self.assertEqual(st["red_claimed"][1]["ts"], 1798302874)
            self.assertNotIn("ts", st["red_claimed"][2])
        finally:
            ma.STATE_PATH = old_path
            td.cleanup()

    def test_red_claim_summary_today_and_week(self):
        now = time.time()
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        # 用今天中午的时间戳，避免跨日边界
        noon = time.mktime(time.strptime(today + " 12:00:00", "%Y-%m-%d %H:%M:%S"))
        st = {"red_claimed": [
            {"ts": noon, "amount": 1.69},
            {"time": noon + 60, "amount": 0.74},          # 旧字段 time 也计入今日
            {"ts": now - 3 * 86400, "amount": 10.0},
            {"ts": now - 10 * 86400, "amount": 20.0},
            "bad",
        ]}
        r = ma.red_claim_summary(st, now=now)
        self.assertEqual(r["today_count"], 2)
        self.assertAlmostEqual(r["today_amount"], 2.43, places=2)
        self.assertEqual(r["week_count"], 3)
        self.assertAlmostEqual(r["week_amount"], 12.43, places=2)
        self.assertEqual(r["total_count"], 4)
        self.assertAlmostEqual(r["total_amount"], 32.43, places=2)

    def test_discover_progress_messages(self):
        class KwClient(FakeClient):
            def post(self, path, data=None, **kw):
                kw = (data or {}).get("keywords", "")
                self.posts.append((path, dict(data or {})))
                return 200, '<a href="/threads/s.%s/">%s</a>' % (kw, kw)

        routes = {
            "/search/": (200, '<input name="_xfToken" value="tok">'),
            "/whats-new/posts/": (200, ""),
            "/whats-new/posts/2/": (200, ""),
            "/forums/water/": (200, '<a href="/threads/f.1/" data-tp-primary="on">水区 红包</a>'),
            "/forums/water/page-2/": (200, '<a href="/threads/f.2/" data-tp-primary="on">水区 福利</a>'),
        }
        cli = KwClient(routes)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["red_packet"]["keywords"] = ["红包", "福利"]
        cfg["red_packet"]["title_keywords"] = ["红包", "福利"]
        cfg["red_packet"]["forum_total_pages"] = 2
        msgs = []
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            cands = ma.discover_red_threads(cli, cfg, {}, full=True, on_progress=msgs.append)
        finally:
            ma.human_pause = old_pause
        self.assertTrue(any("关键词 1/2" in m for m in msgs))
        self.assertTrue(any("关键词 2/2：福利" in m for m in msgs))
        self.assertTrue(any("水区历史页 2/2" in m for m in msgs))
        self.assertIn("https://www.minebbs.com/threads/s.红包/", cands)

        # 回调异常时仍返回完整候选
        def boom(_msg):
            raise RuntimeError("boom")

        try:
            ma.human_pause = lambda a, b: None
            cands2 = ma.discover_red_threads(cli, cfg, {}, full=True, on_progress=boom)
        finally:
            ma.human_pause = old_pause
        self.assertEqual(set(cands2), set(cands))

    def test_scan_progress_callback(self):
        url = "https://www.minebbs.com/threads/p.1/"
        seen = {}

        def fake_discover(client, cfg, state, deadline=None, full=False, on_progress=None):
            seen["progress"] = on_progress
            if on_progress:
                on_progress("关键词 1/1：红包 · 候选 1")
            return {url: "红包 测试"}

        old_disc = ma.discover_red_threads
        try:
            ma.discover_red_threads = fake_discover
            cli = FakeClient({url: (200, "<html><body>没有表单</body></html>")})
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["sources"] = {"whats_new": False, "search": False, "forum_pages": False}
            cfg["red_packet"]["scan_timeout_seconds"] = 0
            cfg["red_packet"]["recheck_hours"] = 0
            msgs = []
            st = {}
            rr = ma.scan_red_packets(cli, cfg, st, full=True, on_progress=msgs.append)
            self.assertEqual(rr["scanned"], 1)
            self.assertEqual(seen["progress"], msgs.append)
            self.assertTrue(any("关键词 1/1" in m for m in msgs))
            self.assertTrue(any("检查候选 0/1" in m for m in msgs))
            self.assertTrue(any("检查候选 1/1" in m for m in msgs))
        finally:
            ma.discover_red_threads = old_disc


if __name__ == "__main__":
    unittest.main()
