#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.15 单元测试：真实成员列表解析、数值格式化与排行滚动。

覆盖：
1. 版本号、安装回退标签、文档与更新日志同步到 2.6.15；
2. format_rank_value 对长小数、整数、时间与带单位文本的格式化；
3. parse_member_list 兼容真实 /members/?key= 页面的 block-body 结构与嵌套 li；
4. fetch_rank_rows 为成员补名次并原样传回数值，WAF 响应抛 WafBlocked；
5. 排行页滚动排名的代码契约（5 行窗口、↑↓ 看排名、数字+回车换榜）。

运行：python3 -m pytest -q tests/test_v2614.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


REAL_MEMBER_HTML = (
    '<div class="p-body-pageContent"><section class="block"><div class="block-container">'
    '<ol class="block-body">'
    '<li class="block-row block-row--separated"><div class="contentRow">'
    '<div class="contentRow-figure"><a href="/members/yyt.1/" class="avatar" data-user-id="1">'
    '<img alt="YYT" /></a></div><div class="contentRow-main">'
    '<div class="contentRow-extra contentRow-extra--largest">1186826.64439290</div>'
    '<h3 class="contentRow-header"><a href="/members/yyt.1/" class="username " dir="auto" '
    'data-user-id="1"><span class="username--staff username--admin">YYT</span></a></h3>'
    '<div class="contentRow-minor"><ul class="listInline"><li>资料一</li>'
    '<li>资料二</li></ul></div></div></div></li>'
    '<li class="block-row block-row--separated"><div class="contentRow">'
    '<div class="contentRow-figure"><a href="/members/sbaoor.7769/" class="avatar" '
    'data-user-id="7769"><img alt="Sbaoor" /></a></div><div class="contentRow-main">'
    '<div class="contentRow-extra contentRow-extra--largest">713476.44240735</div>'
    '<h3 class="contentRow-header"><a href="/members/sbaoor.7769/" class="username " '
    'dir="auto" data-user-id="7769">Sbaoor</a></h3></div></div></li>'
    '</ol></div></section></div>'
)


class FakeClient:
    """按路径返回固定响应并记录请求路径的假会话。"""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.paths = []

    def get(self, path, **kw):
        self.paths.append(path)
        return self.routes.get(path, (404, ""))


class V2614Tests(unittest.TestCase):
    def test_version_and_docs_synced(self):
        self.assertEqual(ma.VERSION, "2.6.15")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.15"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.15"', _read("install.ps1"))
        self.assertIn("@v2.6.15/install.sh", _read("README.md"))
        self.assertIn("@v2.6.15/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.15]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.15）", _read("docs/方案与规范.md"))
        self.assertIn("v2.6.15", _read("docs/测试报告.md"))

    def test_format_rank_value(self):
        self.assertEqual(ma.format_rank_value("1186826.64439290"), "1,186,826.64")
        self.assertEqual(ma.format_rank_value("713476.44240735"), "713,476.44")
        self.assertEqual(ma.format_rank_value("35.00000000"), "35")
        self.assertEqual(ma.format_rank_value("4168"), "4,168")
        self.assertEqual(ma.format_rank_value("2379:48"), "2379:48")
        self.assertEqual(ma.format_rank_value("12,000 金粒"), "12,000 金粒")
        self.assertEqual(ma.format_rank_value(""), "")
        self.assertEqual(ma.format_rank_value("—"), "—")

    def test_parse_real_member_list_block_body(self):
        rows, has_next = ma.parse_member_list(REAL_MEMBER_HTML)
        self.assertEqual(len(rows), 2)
        self.assertFalse(has_next)
        self.assertEqual(rows[0], {"uid": 1, "name": "YYT",
                                   "value": "1186826.64439290"})
        self.assertEqual(rows[1], {"uid": 7769, "name": "Sbaoor",
                                   "value": "713476.44240735"})

    def test_fetch_rank_rows_adds_rank_and_waf(self):
        cli = FakeClient({"/members/?key=brcb": (200, REAL_MEMBER_HTML)})
        cfg = {"community": {"members_path": "/members/"}}
        res = ma.fetch_rank_rows(cli, cfg, "brcb")
        self.assertEqual(cli.paths, ["/members/?key=brcb"])
        self.assertEqual(res["pages_checked"], 1)
        self.assertFalse(res["has_next"])
        self.assertEqual([r["rank"] for r in res["rows"]], [1, 2])
        self.assertEqual(res["rows"][0]["name"], "YYT")
        waf_cli = FakeClient({"/members/?key=brcb": (468, "blocked")})
        with self.assertRaises(ma.WafBlocked):
            ma.fetch_rank_rows(waf_cli, cfg, "brcb")

    def test_rank_scroll_ui_contract(self):
        src = _read("minebbs_auto.py")
        self.assertIn("RANK_WINDOW = 5", src)
        self.assertIn('meta["rank_pos"]', src)
        self.assertIn("排行榜 · %d-%d/%d", src)
        self.assertIn("↑↓ 看排名", src)
        self.assertIn("↑↓看排名", src)
        self.assertIn("换榜改由", src)
        self.assertIn("已经是最后一名", src)
        self.assertIn("fetch_rank_rows", src)
        self.assertIn("format_rank_value", src)
        self.assertNotIn("（共 %d 个，用 ↑↓ 换榜）", src)
        self.assertNotIn("另有 %d 个，用 ↑↓ 换榜", src)


if __name__ == "__main__":
    unittest.main()
