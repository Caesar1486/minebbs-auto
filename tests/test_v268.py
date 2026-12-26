#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.8 商店交互完善测试：数量输入、权限/限购提示、清空购物车与 CLI 数量校验。

覆盖：
1. `parse_shop_buy_input()` 对 `17`、`17x2`、`17*2`、`17×2`、`17 2` 的解析与非法输入；
2. `shop buy` 预览输出权限组与限购提示；
3. `shop buy --quantity 0`、负数和非数字在操作前被拒绝，不发出任何请求。

运行：python3 -m pytest -q tests/test_v268.py
"""
import argparse
import contextlib
import copy
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402
from test_v266 import SimShopClient  # noqa: E402


class TestParseShopBuyInput(unittest.TestCase):
    """商店页购买输入解析。"""

    def test_single_id_and_common_quantity_separators(self):
        cases = {
            "17": (17, 1),
            "17x2": (17, 2),
            "17X2": (17, 2),
            "17*2": (17, 2),
            "17×2": (17, 2),
            "17 2": (17, 2),
            " 17 x 2 ": (17, 2),
        }
        for raw, want in cases.items():
            self.assertEqual(ma.parse_shop_buy_input(raw), want, raw)

    def test_invalid_formats_are_rejected(self):
        for raw in ("", "  ", "abc", "0", "0x2", "17x0", "-1", "17x-2",
                    "17x", "17 2 3", "17x2x3", "17个"):
            self.assertIsNone(ma.parse_shop_buy_input(raw), raw)


class _GroupClient(SimShopClient):
    """在普通模拟站点基础上，把 17 号商品改成仅限宣传权限组购买。"""

    def get(self, path):
        code, html = super().get(path)
        if path == "/tool-shop/17/" and code == 200:
            html = html.replace("无限制", "服务器宣传权限组")
        return code, html


class TestShopBuyCliV268(unittest.TestCase):
    """命令行 shop buy 的校验与预览提示。"""

    def _run(self, client, **kw):
        old_cfg, old_cli = ma.load_config, ma.MineBBS
        ma.load_config = lambda: copy.deepcopy(ma.DEFAULT_CONFIG)
        ma.MineBBS = lambda cfg: client
        args = argparse.Namespace(action="buy", item_id=kw.get("item_id", 17),
                                  quantity=kw.get("quantity", 1),
                                  yes=kw.get("yes", False), json=False)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = ma.cmd_shop(args)
        finally:
            ma.load_config, ma.MineBBS = old_cfg, old_cli
        return rc, buf.getvalue()

    def test_preview_shows_group_and_limit_warnings(self):
        cli = _GroupClient(wallet=500)
        rc, out = self._run(cli, item_id=17, quantity=1)
        self.assertEqual(rc, 1)
        self.assertIn("仅限「服务器宣传权限组」购买", out)
        self.assertIn("限购：每 1 天最多购买 1 次", out)
        self.assertEqual(cli.posts, [])

    def test_non_positive_or_invalid_quantity_rejected_before_network(self):
        for qty, word in ((0, "大于等于 1"), (-3, "大于等于 1"), ("abc", "正整数")):
            cli = SimShopClient(wallet=500)
            rc, out = self._run(cli, item_id=17, quantity=qty)
            self.assertEqual(rc, 1, qty)
            self.assertIn(word, out, qty)
            self.assertEqual(cli.paths, [], qty)
            self.assertEqual(cli.posts, [], qty)


if __name__ == "__main__":
    unittest.main()