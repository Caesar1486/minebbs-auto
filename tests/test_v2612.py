#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.12 单元测试：终端 raw 管理、输入恢复与排行榜缓存。

覆盖：
1. 当前版本号为 2.6.13；
2. raw_terminal 嵌套进入只在最外层恢复，异常时也退出 raw；
3. read_line 读取前临时退出 raw、完成后恢复，异常时也恢复；
4. fetch_leaderboard 传入 boards 且 search_rank=False 时不发请求；
5. fetch_leaderboard 用缓存榜单命中前 5 名时不发请求；
6. fetch_leaderboard 按需翻页查排名，仅请求成员列表页。

运行：python3 -m pytest -q tests/test_v2612.py
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


BOARDS = {
    "brcb": {"key": "brcb", "title": "金粒榜", "href": "/members/?key=brcb", "top": [
        {"rank": 1, "uid": 9, "name": "Alice", "value": "12,000 金粒"}]},
    "most_messages": {"key": "most_messages", "title": "发帖榜",
                      "href": "/members/?key=most_messages", "top": [
                          {"rank": 1, "uid": 2, "name": "Bob", "value": "300"}]},
}
MEMBERS_HTML = (
    '<ol class="memberOverviewBlock-list">'
    '<li><a class="username" href="/members/55/">Me</a>'
    '<div class="contentRow-extra">100 金粒</div></li>'
    '</ol>'
)


class FakeClient:
    """记录 GET 路径的假会话；成员列表请求返回带 UID 55 的页面。"""

    def __init__(self):
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        if path.startswith("/members/?key="):
            return 200, MEMBERS_HTML
        return 200, ""


class V2612Tests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(ma.VERSION, "2.6.13")

    def test_raw_terminal_nested_and_exception(self):
        state = {"on": False, "exits": 0}
        orig_enter, orig_exit = ma._term_raw_enter, ma._term_raw_exit

        def fake_enter():
            if state["on"]:
                return False
            state["on"] = True
            return True

        def fake_exit():
            state["on"] = False
            state["exits"] += 1

        ma._term_raw_enter, ma._term_raw_exit = fake_enter, fake_exit
        try:
            with ma.raw_terminal():
                self.assertTrue(state["on"])
                with ma.raw_terminal():
                    self.assertTrue(state["on"])
                self.assertTrue(state["on"])
            self.assertFalse(state["on"])
            self.assertEqual(state["exits"], 1)
            with self.assertRaises(RuntimeError):
                with ma.raw_terminal():
                    raise RuntimeError("boom")
            self.assertFalse(state["on"])
            self.assertEqual(state["exits"], 2)
        finally:
            ma._term_raw_enter, ma._term_raw_exit = orig_enter, orig_exit

    def test_read_line_pauses_and_resumes_raw(self):
        old_state = ma._RAW_STATE
        orig_enter, orig_exit = ma._term_raw_enter, ma._term_raw_exit
        events = []
        ma._RAW_STATE = (0, [])
        seen = []

        def fake_exit():
            events.append("exit")
            ma._RAW_STATE = None

        def fake_enter():
            events.append("enter")
            ma._RAW_STATE = (0, [])
            return True

        def fake_input(prompt=""):
            seen.append((prompt, ma._RAW_STATE))
            return "17"

        ma._term_raw_enter, ma._term_raw_exit = fake_enter, fake_exit
        try:
            with mock.patch("builtins.input", fake_input):
                self.assertEqual(ma.read_line("ID❯ "), "17")
            self.assertEqual(events, ["exit", "enter"])
            self.assertEqual(seen, [("ID❯ ", None)])
            self.assertIsNotNone(ma._RAW_STATE)
            events[:] = []
            with mock.patch("builtins.input", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    ma.read_line("x")
            self.assertEqual(events, ["exit", "enter"])
            self.assertIsNotNone(ma._RAW_STATE)
        finally:
            ma._term_raw_enter, ma._term_raw_exit = orig_enter, orig_exit
            ma._RAW_STATE = old_state

    def test_leaderboard_cached_boards_no_request(self):
        cli = FakeClient()
        cfg = {"community": {"members_path": "/members/", "rank_max_pages": 3}}
        res = ma.fetch_leaderboard(cli, cfg, rank_key="brcb", uid=55,
                                   boards=BOARDS, search_rank=False)
        self.assertEqual(cli.paths, [])
        self.assertIsNone(res["my_rank"])
        self.assertIn("按 m 查我的排名", res["reason"])

    def test_leaderboard_top5_hit_no_request(self):
        cli = FakeClient()
        cfg = {"community": {"members_path": "/members/", "rank_max_pages": 3}}
        res = ma.fetch_leaderboard(cli, cfg, rank_key="brcb", uid=9,
                                   boards=BOARDS, search_rank=False)
        self.assertEqual(cli.paths, [])
        self.assertEqual(res["my_rank"]["rank"], 1)
        self.assertEqual(res["my_rank"]["name"], "Alice")

    def test_leaderboard_search_paginates_only_on_demand(self):
        cli = FakeClient()
        cfg = {"community": {"members_path": "/members/", "rank_max_pages": 3}}
        res = ma.fetch_leaderboard(cli, cfg, rank_key="brcb", uid=55,
                                   boards=BOARDS, search_rank=True)
        self.assertEqual(cli.paths, ["/members/?key=brcb"])
        self.assertEqual(res["my_rank"]["rank"], 1)
        self.assertEqual(res["pages_checked"], 1)


if __name__ == "__main__":
    unittest.main()
