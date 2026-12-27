#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.18 单元测试：红包巡检补充版块（你问我答 / 服主直聘 / 服务器宣传）。

覆盖：
1. 版本号、安装回退标签、文档与更新日志同步到 2.6.18；
2. 配置新增 extra_forums、extra_forums_pages_per_scan、extra_forums_total_pages，示例与 Schema 一致；
3. load_config 为旧配置补齐额外版块默认值，自定义值保留；
4. section_threads 支持 /forums/questions/、/employ/、/servers/ 等路径与标题过滤；
5. discover_red_threads 全量模式扫描额外版块全部页并在空页停止，不按标题过滤；
6. 普通模式按版块轮转翻页，状态记录游标与下一版块索引，空页后游标回到第 1 页；
7. forum_pages 关闭时额外版块也不请求；进度回调包含补充版块说明。

运行：python3 -m pytest -q tests/test_v2618.py
"""
import copy
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


def _anchor(url, title):
    return '<a href="%s" data-tp-primary="on">%s</a>' % (url, title)


class FakeClient:
    def __init__(self, routes=None):
        self.routes = routes or {}
        self.paths = []

    def get(self, path, **kw):
        self.paths.append(path)
        return self.routes.get(path, (200, ""))


class V2618Tests(unittest.TestCase):
    def test_version_and_docs_synced(self):
        self.assertEqual(ma.VERSION, "2.6.18")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.18"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.18"', _read("install.ps1"))
        self.assertIn("@v2.6.18/install.sh", _read("README.md"))
        self.assertIn("@v2.6.18/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.18]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.18）", _read("docs/方案与规范.md"))
        self.assertIn("v2.6.18", _read("docs/测试报告.md"))
        self.assertIn("118 项行为参数", _read("README.md"))
        self.assertIn("extra_forums", _read("docs/配置说明.md"))

    def test_extra_forums_config_and_schema(self):
        rp = ma.DEFAULT_CONFIG["red_packet"]
        self.assertEqual(rp["extra_forums"], ["/forums/questions/", "/employ/", "/servers/"])
        self.assertEqual(rp["extra_forums_pages_per_scan"], 1)
        self.assertEqual(rp["extra_forums_total_pages"], 140)
        self.assertEqual(ma.CONFIG_NOTES["red_packet.extra_forums"],
                         ma.CONFIG_NOTES.get("red_packet.extra_forums"))
        self.assertTrue(ma.CONFIG_NOTES["red_packet.extra_forums"])
        example = json.loads(_read("config.example.json"))
        example.pop("$schema", None)
        self.assertEqual(example, ma.DEFAULT_CONFIG)
        schema = json.loads(_read("config.schema.json"))
        prop = schema["properties"]["red_packet"]["properties"]
        self.assertEqual(prop["extra_forums"]["default"], rp["extra_forums"])
        self.assertEqual(prop["extra_forums_pages_per_scan"]["default"], 1)
        self.assertEqual(prop["extra_forums_total_pages"]["default"], 140)

    def test_load_config_fills_extra_forums_default(self):
        td = tempfile.TemporaryDirectory()
        old_path = ma.CONFIG_PATH
        try:
            path = os.path.join(td.name, "config.json")
            ma.CONFIG_PATH = path
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"red_packet": {"enabled": True, "forum": "water"}}, f)
            cfg = ma.load_config(quiet=True)
            self.assertEqual(cfg["red_packet"]["extra_forums"],
                             ["/forums/questions/", "/employ/", "/servers/"])
            self.assertEqual(cfg["red_packet"]["extra_forums_total_pages"], 140)
            # 用户自定义的额外版块列表保留，不用默认值覆盖
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"red_packet": {"extra_forums": ["/forums/questions/"]}}, f)
            cfg2 = ma.load_config(quiet=True)
            self.assertEqual(cfg2["red_packet"]["extra_forums"], ["/forums/questions/"])
        finally:
            ma.CONFIG_PATH = old_path
            td.cleanup()

    def test_section_threads_paths_and_filter(self):
        cli = FakeClient({
            "/forums/questions/": (200, _anchor("/threads/1/", "萌新求助")),
            "/forums/questions/page-2/": (200, _anchor("/threads/2/", "已解决 问题")),
            "/employ/page-2/": (200, _anchor("/threads/3/", "招募 建模")),
            "/servers/page-3/": (200, _anchor("/threads/4/", "Java服 生存")),
        })
        got = ma.section_threads(cli, "/forums/questions/", 1, 2, None)
        self.assertEqual([u for u, _ in got], [
            "https://www.minebbs.com/threads/1/",
            "https://www.minebbs.com/threads/2/",
        ])
        got2 = ma.section_threads(cli, "employ/", 2, 2, ["招募"])
        self.assertEqual([t for _, t in got2], ["招募 建模"])
        got3 = ma.section_threads(cli, "/servers/", 3, 3, ["红包"])
        self.assertEqual(got3, [])
        self.assertIn("/servers/page-3/", cli.paths)

    def test_discover_extra_forums_full_unfiltered(self):
        routes = {
            "/forums/water/": (200, ""),
            "/forums/questions/": (200, _anchor("/threads/q.1/", "萌新求助，配置报错")),
            "/forums/questions/page-2/": (200, _anchor("/threads/q.2/", "求助 启动失败")),
            "/forums/questions/page-3/": (200, ""),
            "/employ/": (200, _anchor("/threads/e.1/", "招募 建模")),
            "/employ/page-2/": (200, ""),
        }
        cli = FakeClient(routes)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["red_packet"]["sources"] = {"whats_new": False, "search": False, "forum_pages": True}
        cfg["red_packet"]["forum_total_pages"] = 1
        cfg["red_packet"]["extra_forums"] = ["/forums/questions/", "/employ/"]
        cfg["red_packet"]["extra_forums_total_pages"] = 20
        msgs = []
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            cands = ma.discover_red_threads(cli, cfg, {}, full=True, on_progress=msgs.append)
        finally:
            ma.human_pause = old_pause
        self.assertIn("https://www.minebbs.com/threads/q.1/", cands)
        self.assertIn("https://www.minebbs.com/threads/q.2/", cands)
        self.assertIn("https://www.minebbs.com/threads/e.1/", cands)
        self.assertNotIn("/forums/questions/page-3/", cli.paths[2:3])
        self.assertIn("/forums/questions/page-3/", cli.paths)
        self.assertNotIn("/employ/page-3/", cli.paths)
        self.assertTrue(any("补充版块 1/2" in m for m in msgs))

    def test_discover_extra_forums_rotation(self):
        routes = {
            "/forums/water/": (200, ""),
            "/forums/questions/": (200, _anchor("/threads/q.1/", "求助 一")),
            "/forums/questions/page-2/": (200, _anchor("/threads/q.2/", "求助 二")),
            "/forums/questions/page-3/": (200, ""),
            "/employ/": (200, _anchor("/threads/e.1/", "招募 一")),
            "/employ/page-2/": (200, ""),
        }
        cli = FakeClient(routes)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["red_packet"]["sources"] = {"whats_new": False, "search": False, "forum_pages": True}
        cfg["red_packet"]["forum_total_pages"] = 1
        cfg["red_packet"]["extra_forums"] = ["/forums/questions/", "/employ/"]
        cfg["red_packet"]["extra_forums_pages_per_scan"] = 1
        st = {}
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            c1 = ma.discover_red_threads(cli, cfg, st)
            c2 = ma.discover_red_threads(cli, cfg, st)
            c3 = ma.discover_red_threads(cli, cfg, st)
            c4 = ma.discover_red_threads(cli, cfg, st)
        finally:
            ma.human_pause = old_pause
        self.assertIn("https://www.minebbs.com/threads/q.1/", c1)
        self.assertIn("https://www.minebbs.com/threads/e.1/", c2)
        self.assertIn("https://www.minebbs.com/threads/q.2/", c3)
        self.assertEqual(c4, {})        # employ 第 2 页没有主题：空页
        self.assertEqual(st["extra_forum_cursors"]["/forums/questions/"], 3)
        self.assertEqual(st["extra_forum_cursors"]["/employ/"], 1)  # 空页后回到第 1 页
        self.assertEqual(st["extra_forum_index"], 0)
        # 关闭 forum_pages 时不再请求任何额外版块
        cli2 = FakeClient(routes)
        cfg2 = copy.deepcopy(cfg)
        cfg2["red_packet"]["sources"]["forum_pages"] = False
        old_pause = ma.human_pause
        try:
            ma.human_pause = lambda a, b: None
            ma.discover_red_threads(cli2, cfg2, {})
        finally:
            ma.human_pause = old_pause
        self.assertFalse(any(p.startswith(("/forums/questions/", "/employ/")) for p in cli2.paths))


if __name__ == "__main__":
    unittest.main()
