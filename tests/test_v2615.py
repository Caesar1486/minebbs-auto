#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.15 单元测试：红包全搜索分页、持久候选队列与多表单领取。

覆盖：
1. 版本号、安装回退标签、文档与更新日志同步到当前版本 2.6.17；
2. find_bonus_forms 解析同帖多个 openBonus 表单；
3. parse_thread_links 兼容真实 data-tp-primary 标题锚点、嵌套标签与关键词过滤；
4. search_threads 翻完搜索结果分页并按 URL 去重；
5. search_threads 后续页遇到 WAF 抛 WafBlocked；
6. discover_red_threads(full=True) 遍历全部关键词与全部历史页且不动游标；
7. scan_red_packets 用 state["red_queue"] 保留本轮没轮到的候选；
8. full 模式跳过已检查过的帖子且不受帖数上限约束；
9. scan_red_packets 对同一帖的多个表单依次领取。

运行：python3 -m pytest -q tests/test_v2615.py
"""
import copy
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


BONUS_EMPTY = "<html><title>无红包</title><body>没有表单</body></html>"
BONUS_TWO = (
    '<html><title>多楼红包 | MineBBS 我的世界中文论坛</title><body>'
    '<form action="/posts/101/openBonus"><input name="_xfToken" value="t1"></form>'
    '<form action="/posts/102/openBonus"><input value="t2" name="_xfToken"></form>'
    '<form action="/posts/103/openBonus"><input name="_other" value="x"></form>'
    '</body></html>'
)


class FakeClient:
    """按路径返回固定响应并记录请求路径、POST 关键词的假会话。"""

    def __init__(self, routes=None, post_html=""):
        self.routes = routes or {}
        self.post_html = post_html
        self.paths = []
        self.posts = []

    def get(self, path, **kw):
        self.paths.append(path)
        val = self.routes.get(path, (404, ""))
        if callable(val):
            return val()
        return val

    def post(self, path, data=None, **kw):
        self.posts.append((path, dict(data or {})))
        return 200, self.post_html


class V2615Tests(unittest.TestCase):
    def test_version_and_docs_synced(self):
        self.assertEqual(ma.VERSION, "2.6.17")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.17"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.17"', _read("install.ps1"))
        self.assertIn("@v2.6.17/install.sh", _read("README.md"))
        self.assertIn("@v2.6.17/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.17]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.17）", _read("docs/方案与规范.md"))
        self.assertIn("v2.6.17", _read("docs/测试报告.md"))

    def test_find_bonus_forms_multiple(self):
        forms = ma.find_bonus_forms(BONUS_TWO)
        self.assertEqual([f["post_id"] for f in forms], ["101", "102"])
        self.assertEqual([f["action"] for f in forms],
                         ["/posts/101/openBonus", "/posts/102/openBonus"])
        self.assertEqual([f["token"] for f in forms], ["t1", "t2"])
        self.assertEqual(ma.find_bonus_form(BONUS_TWO)["post_id"], "101")
        self.assertIsNone(ma.find_bonus_form(BONUS_EMPTY))

    def test_parse_thread_links_nested_and_keywords(self):
        html = (
            '<a href="/threads/a.1/unread" data-tp-primary="on"><span>闲聊</span> '
            '&nbsp; 发个红包吧</a>'
            '<a href="/threads/a.1/" data-tp-primary="on">重复链接</a>'
            '<a href="/threads/b.2/" data-tp-primary="on"><em>普通</em>帖子</a>'
            '<a href="/threads/c.3/page-2">翻页</a>'
        )
        rows = ma.parse_thread_links(html, ["红包"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "https://www.minebbs.com/threads/a.1/")
        self.assertEqual(rows[0][1], "闲聊 发个红包吧")
        all_rows = ma.parse_thread_links(html)
        self.assertEqual([r[0] for r in all_rows], [
            "https://www.minebbs.com/threads/a.1/",
            "https://www.minebbs.com/threads/b.2/",
        ])

    def test_search_threads_paginates_all_pages(self):
        p1 = ('<a href="/search/777/?page=2&amp;q=x">下一页</a>'
              '<a href="/threads/a.1/"><span>闲聊</span> 红包一</a>'
              '<a href="/threads/a.1/">重复</a>')
        p2 = ('<a href="/search/777/?page=3&amp;q=x">下一页</a>'
              '<a href="/threads/b.2/">红包二</a>')
        p3 = '<a href="/threads/c.3/">红包三</a>'
        cli = FakeClient({
            "/search/": (200, '<input name="_xfToken" value="tok">'),
            "/search/777/?page=2&q=%E7%BA%A2%E5%8C%85&o=relevance": (200, p2),
            "/search/777/?page=3&q=%E7%BA%A2%E5%8C%85&o=relevance": (200, p3),
        }, post_html=p1)
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            urls = ma.search_threads(cli, "红包")
        finally:
            ma.human_pause = old_pause
        self.assertEqual(urls, [
            "https://www.minebbs.com/threads/a.1/",
            "https://www.minebbs.com/threads/b.2/",
            "https://www.minebbs.com/threads/c.3/",
        ])
        self.assertEqual(cli.posts[0][1]["keywords"], "红包")

    def test_search_threads_waf_on_later_page(self):
        p1 = ('<a href="/search/9/?page=2&amp;q=x">2</a>'
              '<a href="/threads/a.1/">红包</a>')
        cli = FakeClient({
            "/search/": (200, '<input name="_xfToken" value="tok">'),
            "/search/9/?page=2&q=%E7%BA%A2%E5%8C%85&o=relevance": (468, "blocked"),
        }, post_html=p1)
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            with self.assertRaises(ma.WafBlocked):
                ma.search_threads(cli, "红包")
        finally:
            ma.human_pause = old_pause

    def test_discover_full_uses_all_keywords_and_forum_pages(self):
        kw_pages = {}
        for kw in ma.DEFAULT_CONFIG["red_packet"]["keywords"]:
            kw_pages[kw] = '<a href="/threads/s.1/"><span>版</span> %s</a>' % kw
        routes = {
            "/search/": (200, '<input name="_xfToken" value="tok">'),
            "/whats-new/posts/": (200, '<a href="/threads/w.1/" data-tp-primary="on">最新 红包</a>'),
            "/whats-new/posts/2/": (200, ""),
            "/forums/water/": (200, '<a href="/threads/f.1/" data-tp-primary="on">水区 红包</a>'),
            "/forums/water/page-2/": (200, '<a href="/threads/f.2/" data-tp-primary="on">水区 福利</a>'),
            "/forums/water/page-3/": (200, '<a href="/threads/f.3/" data-tp-primary="on">水区 福利 二</a>'),
        }

        class KwClient(FakeClient):
            def post(self, path, data=None, **kw):
                kw = (data or {}).get("keywords", "")
                self.posts.append((path, dict(data or {})))
                return 200, kw_pages.get(kw, "")

        cli = KwClient(routes)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["red_packet"]["forum_total_pages"] = 3
        cfg["red_packet"]["forum_pages_per_scan"] = 1
        st = {"search_cursor": 2, "forum_cursor": 2}
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            cands = ma.discover_red_threads(cli, cfg, st, full=True)
        finally:
            ma.human_pause = old_pause
        self.assertEqual(st["search_cursor"], 2)
        self.assertEqual(st["forum_cursor"], 2)
        kw_list = ma.DEFAULT_CONFIG["red_packet"]["keywords"]
        self.assertEqual(len(cli.posts), len(kw_list))
        self.assertEqual({p[1]["keywords"] for p in cli.posts}, set(kw_list))
        self.assertTrue(all(p[1].get("c[title_only]") == "1" for p in cli.posts))
        # 四个关键词返回相同 URL s.1，去重后为 1 个；再加 whats_new 1 个、forum 3 个
        for key in ("w.1", "s.1", "f.1", "f.2", "f.3"):
            self.assertTrue(any(u.endswith("/threads/%s/" % key) for u in cands), key)

    def test_red_queue_persists_unscanned_candidates(self):
        cands = {
            "https://www.minebbs.com/threads/a.1/": "A",
            "https://www.minebbs.com/threads/b.2/": "B",
            "https://www.minebbs.com/threads/c.3/": "C",
        }
        old_disc = ma.discover_red_threads
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: dict(cands)
            cli = FakeClient()
            for key in cands:
                cli.routes[key] = (200, BONUS_EMPTY)
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0
            cfg["red_packet"]["max_threads_per_scan"] = 1
            cfg["red_packet"]["recheck_hours"] = 0
            st = {}
            r1 = ma.scan_red_packets(cli, cfg, st)
            self.assertEqual((r1["scanned"], r1["queued"]), (1, 2))
            self.assertEqual([x["url"] for x in st["red_queue"]],
                             [cands_url for cands_url in cands if cands_url != "https://www.minebbs.com/threads/a.1/"])
            r2 = ma.scan_red_packets(cli, cfg, st)
            self.assertEqual((r2["scanned"], r2["queued"]), (1, 1))
            r3 = ma.scan_red_packets(cli, cfg, st)
            self.assertEqual((r3["scanned"], r3["queued"]), (1, 0))
            self.assertEqual(len(st["red_checked"]), 3)
        finally:
            ma.discover_red_threads = old_disc

    def test_full_skips_checked_and_ignores_limits(self):
        url_a = "https://www.minebbs.com/threads/a.1/"
        url_b = "https://www.minebbs.com/threads/b.2/"
        old_disc = ma.discover_red_threads
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: {
                url_a: "A", url_b: "B"
            }
            cli = FakeClient({url_a: (200, BONUS_EMPTY), url_b: (200, BONUS_EMPTY)})
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0.001
            cfg["red_packet"]["max_threads_per_scan"] = 1
            cfg["red_packet"]["recheck_hours"] = 0
            old_ts = time.time()
            st = {"red_checked": {url_a: old_ts}}
            rr = ma.scan_red_packets(cli, cfg, st, full=True)
            self.assertFalse(rr["timed_out"])
            self.assertEqual(rr["scanned"], 1)
            self.assertEqual(rr["queued"], 0)
            self.assertEqual(st["red_checked"][url_a], old_ts)
            self.assertIn(url_b, st["red_checked"])
        finally:
            ma.discover_red_threads = old_disc

    def test_scan_claims_all_forms_in_thread(self):
        url = "https://www.minebbs.com/threads/a.1/"
        old_disc = ma.discover_red_threads
        old_claim = ma.claim_red_packet
        try:
            ma.discover_red_threads = lambda client, cfg, state, deadline=None, full=False, on_progress=None: {url: "A"}
            calls = []

            def fake_claim(client, claim, thread_url, msg):
                calls.append(claim["post_id"])
                return True, 1.5

            ma.claim_red_packet = fake_claim
            cli = FakeClient({url: (200, BONUS_TWO)})
            cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
            cfg["red_packet"]["scan_timeout_seconds"] = 0
            cfg["red_packet"]["recheck_hours"] = 0
            st = {}
            rr = ma.scan_red_packets(cli, cfg, st)
            self.assertEqual(calls, ["101", "102"])
            self.assertEqual(len(rr["claimed"]), 2)
            self.assertAlmostEqual(rr["earned"], 3.0)
            self.assertIn(url, st["red_checked"])
            self.assertEqual(len(st["red_claimed"]), 2)
        finally:
            ma.discover_red_threads = old_disc
            ma.claim_red_packet = old_claim


if __name__ == "__main__":
    unittest.main()
