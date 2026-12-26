#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.9 测试：购买数量/库存兜底与 doctor 自检增强。

覆盖：
1. `_shop_stock_limit()` 解析常见库存文本；
2. `do_buy_item()` 对非法数量直接返回错误且不发请求；
3. 库存不足在详情预检阶段拦下，库存足够正常购买，不限库存不拦截；
4. `doctor_report()` 检查配置/状态 JSON、权限、残留 PID、上次错误与 `--online`。

运行：python3 -m pytest -q tests/test_v269.py
"""
import argparse
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402
from test_v266 import SimShopClient  # noqa: E402


class _StockClient(SimShopClient):
    """在普通模拟站点基础上给 17 号商品详情页注入指定库存文本。"""

    def __init__(self, stock="3 / 5", **kw):
        super().__init__(**kw)
        self.stock = stock

    def get(self, path):
        code, html = super().get(path)
        if path == "/tool-shop/17/" and code == 200 and self.stock is not None:
            html = html.replace(
                '<dl class="pairs pairs--justified"><dt>限购</dt>',
                '<dl class="pairs pairs--justified"><dt>库存</dt><dd>%s</dd></dl>'
                '<dl class="pairs pairs--justified"><dt>限购</dt>' % self.stock,
                1)
        return code, html


class TestShopStockLimit(unittest.TestCase):
    """库存文本解析。"""

    def test_numeric_stock_forms(self):
        cases = {
            "10 / 10": 10,
            "库存 9 / 10": 9,
            "0 / 10": 0,
            "5": 5,
            "1,200": 1200,
        }
        for text, want in cases.items():
            self.assertEqual(ma._shop_stock_limit(text), want, text)

    def test_unlimited_or_unknown_returns_none(self):
        for text in ("", "不限", "无限", "充足", "∞", "没有数字"):
            self.assertIsNone(ma._shop_stock_limit(text), text)


class TestBuyItemValidationV269(unittest.TestCase):
    """do_buy_item() 数量校验与库存预检。"""

    def test_invalid_quantity_rejected_without_network(self):
        for bad in (0, -3, 2.5, "abc", "", True):
            cli = SimShopClient(wallet=500)
            r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                               confirm=False, quantity=bad)
            self.assertFalse(r["ok"], bad)
            self.assertIsNone(r["quantity"], bad)
            self.assertIn("购买数量要是大于等于 1 的整数", r["message"], bad)
            self.assertEqual(cli.paths, [], bad)
            self.assertEqual(cli.posts, [], bad)

    def test_numeric_string_quantity_accepted(self):
        cli = SimShopClient(wallet=500)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                           confirm=False, quantity="2")
        self.assertEqual(r["quantity"], 2)
        self.assertEqual(r["cost"], 200.0)
        self.assertEqual(cli.paths, ["/tool-shop/17/"])
        self.assertEqual(cli.posts, [])

    def test_stock_insufficient_blocks_before_purchase_page(self):
        for confirm in (False, True):
            cli = _StockClient(wallet=500, stock="3 / 5")
            r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                               confirm=confirm, quantity=4)
            self.assertFalse(r["ok"], confirm)
            self.assertFalse(r["stock_ok"], confirm)
            self.assertTrue(r["available"], confirm)
            self.assertEqual(r["stock"], "3 / 5")
            self.assertEqual(r["stock_limit"], 3)
            self.assertIn("库存不足：当前可买 3 件，想买 4 件", r["message"])
            self.assertEqual(cli.paths, ["/tool-shop/17/"])
            self.assertEqual(cli.posts, [])

    def test_stock_zero_blocks_single_item(self):
        cli = _StockClient(wallet=500, stock="0 / 10")
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                           confirm=False, quantity=1)
        self.assertFalse(r["stock_ok"])
        self.assertEqual(r["stock_limit"], 0)
        self.assertIn("当前可买 0 件，想买 1 件", r["message"])

    def test_stock_enough_and_unlimited_allow_preview_and_purchase(self):
        cli = _StockClient(wallet=500, stock="3 / 5")
        pre = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                             confirm=False, quantity=3)
        self.assertTrue(pre["stock_ok"])
        self.assertTrue(pre["balance_ok"])
        self.assertEqual(pre["stock_limit"], 3)
        self.assertEqual(cli.paths, ["/tool-shop/17/"])
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                           confirm=True, quantity=3)
        self.assertTrue(r["ok"])
        self.assertTrue(r["delivered"])
        self.assertEqual(cli.gold, 200.0)
        self.assertEqual(cli.inv, 3)

        cli2 = _StockClient(wallet=500, stock="不限")
        pre2 = ma.do_buy_item(cli2, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                              confirm=False, quantity=2)
        self.assertIsNone(pre2["stock_limit"])
        self.assertTrue(pre2["stock_ok"])
        self.assertTrue(pre2["balance_ok"])
        self.assertEqual(cli2.posts, [])

    def test_cli_preview_reports_stock_and_blocks_insufficient(self):
        cli = _StockClient(wallet=500, stock="1 / 5")
        old_cfg, old_cli = ma.load_config, ma.MineBBS
        ma.load_config = lambda: copy.deepcopy(ma.DEFAULT_CONFIG)
        ma.MineBBS = lambda cfg: cli
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = ma.cmd_shop(argparse.Namespace(
                    action="buy", item_id=17, quantity=2, yes=False, json=False))
        finally:
            ma.load_config, ma.MineBBS = old_cfg, old_cli
        out = buf.getvalue()
        self.assertEqual(rc, 1)
        self.assertIn("库存：1 / 5", out)
        self.assertIn("库存不足：当前可买 1 件，想买 2 件", out)
        self.assertEqual(cli.posts, [])


class TestDoctorV269(unittest.TestCase):
    """doctor 自检在隔离临时目录中的各项分支。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.patches = [
            mock.patch.object(ma, "APP_DIR", d),
            mock.patch.object(ma, "CONFIG_PATH", os.path.join(d, "config.json")),
            mock.patch.object(ma, "STATE_PATH", os.path.join(d, "state.json")),
            mock.patch.object(ma, "PID_PATH", os.path.join(d, "daemon.pid")),
            mock.patch.object(ma, "LOG_PATH", os.path.join(d, "daemon.log")),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    @staticmethod
    def _write(path, data, mode=0o600):
        with open(path, "w", encoding="utf-8") as f:
            if isinstance(data, str):
                f.write(data)
            else:
                json.dump(data, f, ensure_ascii=False)
        os.chmod(path, mode)

    def test_healthy_setup_passes(self):
        self._write(ma.CONFIG_PATH, {"cookies": {"xf_user": "136214%2Cabc"}})
        self._write(ma.STATE_PATH, {})
        ok, lines = ma.doctor_report()
        text = "\n".join(lines)
        self.assertTrue(ok, text)
        self.assertIn("config.json 可解析", text)
        self.assertIn("state.json 可解析", text)
        self.assertIn("未启动", text)

    def test_corrupt_config_backed_up_and_fails(self):
        self._write(ma.CONFIG_PATH, "{broken")
        ok, lines = ma.doctor_report()
        text = "\n".join(lines)
        self.assertFalse(ok)
        self.assertIn("config.json 解析失败", text)
        self.assertIn("config.json.bak", text)
        self.assertTrue(os.path.exists(ma.CONFIG_PATH + ".bak"))
        with open(ma.CONFIG_PATH + ".bak", "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "{broken")

    def test_corrupt_state_fails(self):
        self._write(ma.CONFIG_PATH, {})
        self._write(ma.STATE_PATH, "{bad")
        ok, lines = ma.doctor_report()
        text = "\n".join(lines)
        self.assertFalse(ok)
        self.assertIn("state.json 解析失败", text)

    def test_wide_config_permission_auto_tightened_and_wide_state_fails(self):
        self._write(ma.CONFIG_PATH, {}, mode=0o644)
        ok, lines = ma.doctor_report()
        text = "\n".join(lines)
        self.assertTrue(ok, text)
        self.assertIn("已自动收紧为 600", text)
        self.assertEqual(ma._file_mode(ma.CONFIG_PATH), "600")

        self._write(ma.STATE_PATH, {}, mode=0o644)
        ok2, lines2 = ma.doctor_report()
        self.assertFalse(ok2)
        self.assertIn("state.json 权限 644 过宽", "\n".join(lines2))

    def test_stale_pid_warns_and_live_pid_passes(self):
        self._write(ma.CONFIG_PATH, {})
        self._write(ma.PID_PATH, "9999999")
        with mock.patch.object(ma, "_pid_ok", lambda pid: False):
            ok, lines = ma.doctor_report()
        self.assertTrue(ok, "\n".join(lines))
        self.assertIn("残留 daemon.pid", "\n".join(lines))
        self.assertIn("自动覆盖", "\n".join(lines))
        with mock.patch.object(ma, "_pid_ok", lambda pid: True):
            ok2, lines2 = ma.doctor_report()
        self.assertTrue(ok2, "\n".join(lines2))
        self.assertIn("运行中（PID 9999999）", "\n".join(lines2))

    def test_last_error_waf_and_non_auth_are_warnings(self):
        self._write(ma.CONFIG_PATH, {})
        self._write(ma.STATE_PATH, {"last_error": "waf：Cookie 里的 sl_* 过期"})
        ok, lines = ma.doctor_report()
        self.assertTrue(ok, "\n".join(lines))
        text = "\n".join(lines)
        self.assertIn("WAF/登录线索", text)
        self.assertIn("doctor --online", text)

        self._write(ma.STATE_PATH, {"last_error": "网络错误：timeout"})
        ok2, lines2 = ma.doctor_report()
        self.assertTrue(ok2, "\n".join(lines2))
        self.assertIn("仅供参考", "\n".join(lines2))

    def test_daemon_log_hint_when_no_last_error(self):
        self._write(ma.CONFIG_PATH, {})
        self._write(ma.STATE_PATH, {})
        self._write(ma.LOG_PATH, "普通日志\n2026-12-26 巡检失败：网络错误\n")
        ok, lines = ma.doctor_report()
        self.assertTrue(ok, "\n".join(lines))
        self.assertIn("日志线索", "\n".join(lines))

    def test_online_check_success_waf_login_and_network_error(self):
        self._write(ma.CONFIG_PATH, {"cookies": {"xf_user": "136214%2Cabc"}})
        self._write(ma.STATE_PATH, {})
        with mock.patch.object(ma, "fetch_home",
                               lambda cli: ("", {"username": "忧渊", "wallet": 123.4})):
            ok, lines = ma.doctor_report(online=True)
        self.assertTrue(ok, "\n".join(lines))
        self.assertIn("在线检查 ✓ 登录有效", "\n".join(lines))
        self.assertIn("123.40 金粒", "\n".join(lines))

        def _waf(cli):
            raise ma.WafBlocked()
        with mock.patch.object(ma, "fetch_home", _waf):
            ok, lines = ma.doctor_report(online=True)
        self.assertFalse(ok)
        self.assertIn("被 WAF 拦截", "\n".join(lines))

        def _login(cli):
            raise ma.NotLoggedIn()
        with mock.patch.object(ma, "fetch_home", _login):
            ok, lines = ma.doctor_report(online=True)
        self.assertFalse(ok)
        self.assertIn("登录失效", "\n".join(lines))

        def _net(cli):
            raise RuntimeError("网络错误：timeout")
        with mock.patch.object(ma, "fetch_home", _net):
            ok, lines = ma.doctor_report(online=True)
        self.assertFalse(ok)
        self.assertIn("请求失败", "\n".join(lines))

    def test_online_without_cookie_fails(self):
        self._write(ma.CONFIG_PATH, {})
        ok, lines = ma.doctor_report(online=True)
        self.assertFalse(ok)
        self.assertIn("未配置 Cookie", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()