#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.10 测试：手动操作历史与周报统计。

覆盖：
1. record_shop_buy / record_vip_renew / record_transfer / record_withdraw
   写入 history.jsonl 的字段、摘要、成功与失败结果；
2. shop buy / vip --renew / transfer / withdraw 命令行在真实写操作后
   追加手动记录，dry-run 不写记录；
3. report 将每日流程与手动操作分开统计，按币种汇总购物/续费/转账金额；
4. history 文本输出能标出手动操作类型、成功标记和失败原因。

运行：python3 -m pytest -q tests/test_v2610.py
"""
import argparse
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


class _FakeClient:
    """最小客户端桩：只提供 sync_cookies 和只读 GET。"""

    def __init__(self):
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        if path == "/account/upgrades":
            return 200, "<html><body></body></html>"
        return 200, ""

    def sync_cookies(self):
        pass


class _HistoryCase(unittest.TestCase):
    """每个用例使用独立临时 history.jsonl，不碰用户真实历史。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._old_hist = ma.HISTORY_PATH
        ma.HISTORY_PATH = os.path.join(self._td.name, "history.jsonl")
        self._patches = []

    def tearDown(self):
        for attr, old in reversed(self._patches):
            setattr(ma, attr, old)
        ma.HISTORY_PATH = self._old_hist
        self._td.cleanup()

    def _patch(self, attr, value):
        self._patches.append((attr, getattr(ma, attr)))
        setattr(ma, attr, value)

    def _read_history(self):
        return ma.load_history(100)


class TestManualHistoryHelpers(_HistoryCase):
    """手动操作记录辅助函数。"""

    def test_shop_buy_success_and_failure_fields(self):
        ma.record_shop_buy({
            "ok": True, "item": "金粒顶贴卡", "cost": 200.0,
            "currency": "金粒", "message": "已到背包",
        }, 17, 2)
        ma.record_shop_buy({
            "ok": False, "item": "金粒顶贴卡", "price": 100.0,
            "currency": "金粒", "message": "余额不足",
        }, 17, 1)
        recs = self._read_history()
        self.assertEqual(len(recs), 2)
        r0, r1 = recs
        self.assertEqual(r0["kind"], "manual")
        self.assertEqual(r0["action"], "shop_buy")
        self.assertTrue(r0["ok"])
        self.assertEqual(r0["item_id"], 17)
        self.assertEqual(r0["quantity"], 2)
        self.assertEqual(r0["cost"], 200.0)
        self.assertEqual(r0["currency"], "金粒")
        self.assertEqual(r0["summary"], "金粒顶贴卡 × 2，200.00 金粒")
        self.assertIn("ts", r0)
        self.assertIn("date", r0)
        self.assertFalse(r1["ok"])
        self.assertEqual(r1["message"], "余额不足")
        self.assertEqual(r1["cost"], 100.0)

    def test_vip_transfer_withdraw_records(self):
        ma.record_vip_renew({"renewed": True, "plan": "月度会员",
                             "cost": 1000.0, "reason": "续费成功"}, "", None)
        ma.record_transfer("Alice", 50.0, {"ok": True, "message": "转账成功"})
        ma.record_withdraw(100.0, {
            "withdrawn": 100.0, "wallet_after": 260.0,
            "deposit_after": 400.0,
        })
        ma.record_withdraw(20.0, {"skipped": True, "reason": "存款不足"})
        recs = self._read_history()
        self.assertEqual([r["action"] for r in recs],
                         ["vip_renew", "transfer", "withdraw", "withdraw"])
        self.assertTrue(recs[0]["ok"])
        self.assertEqual(recs[0]["summary"], "续费 月度会员，1,000.00 金粒")
        self.assertEqual(recs[0]["plan"], "月度会员")
        self.assertEqual(recs[1]["summary"], "给 Alice 转账 50.00 金粒")
        self.assertEqual(recs[1]["to"], "Alice")
        self.assertEqual(recs[1]["amount"], 50.0)
        self.assertTrue(recs[2]["ok"])
        self.assertEqual(recs[2]["summary"], "取款 100.00 金粒")
        self.assertEqual(recs[2]["withdrawn"], 100.0)
        self.assertFalse(recs[3]["ok"])
        self.assertEqual(recs[3]["message"], "存款不足")


class TestCliManualHistory(_HistoryCase):
    """命令行手动写操作落 history.jsonl。"""

    def setUp(self):
        super().setUp()
        self.cli = _FakeClient()
        self._patch("load_config", lambda: copy.deepcopy(ma.DEFAULT_CONFIG))
        self._patch("MineBBS", lambda cfg: self.cli)
        self._patch("spin", lambda label, fn: fn())

    def test_shop_buy_yes_records_record(self):
        self._patch("do_buy_item", lambda client, cfg, item_id, confirm=False, quantity=1: {
            "ok": True, "item": "金粒顶贴卡", "cost": 200.0,
            "currency": "金粒", "message": "购买成功",
        })
        args = argparse.Namespace(action="buy", item_id=17, quantity=2,
                                  yes=True, json=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ma.cmd_shop(args)
        self.assertEqual(rc, 0)
        recs = self._read_history()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["action"], "shop_buy")
        self.assertTrue(recs[0]["ok"])
        self.assertEqual(recs[0]["quantity"], 2)
        self.assertEqual(recs[0]["cost"], 200.0)
        self.assertIn("购买成功", recs[0]["message"])

    def test_vip_renew_yes_records_but_dry_run_does_not(self):
        self._patch("do_vip_renew", lambda client, cfg, force=False, dry_run=False, option=None: (
            {"would_renew": True, "purchase_url": "/tool-shop/1/purchase",
             "plan": "月度会员", "cost": 1000.0}
            if dry_run else
            {"renewed": True, "plan": "月度会员", "cost": 1000.0,
             "reason": "续费成功，新到期时间 2027/01/28"}
        ))
        dry = argparse.Namespace(auto=None, json=False, renew=True, force=False,
                                 dry_run=True, yes=False, plan=None)
        with contextlib.redirect_stdout(io.StringIO()):
            rc_dry = ma.cmd_vip(dry)
        self.assertEqual(rc_dry, 0)
        self.assertEqual(self._read_history(), [])
        yes = argparse.Namespace(auto=None, json=False, renew=True, force=True,
                                 dry_run=False, yes=True, plan=None)
        with contextlib.redirect_stdout(io.StringIO()):
            rc_yes = ma.cmd_vip(yes)
        self.assertEqual(rc_yes, 0)
        recs = self._read_history()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["action"], "vip_renew")
        self.assertTrue(recs[0]["ok"])
        self.assertEqual(recs[0]["cost"], 1000.0)
        self.assertEqual(recs[0]["currency"], "金粒")

    def test_transfer_records_failure(self):
        self._patch("do_transfer", lambda client, cfg, user, amount, message=None, confirm=False: {
            "ok": False, "message": "余额不足",
        })
        args = argparse.Namespace(user="Alice", amount=50.0, message="",
                                  yes=True, json=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ma.cmd_transfer(args)
        self.assertEqual(rc, 1)
        recs = self._read_history()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["action"], "transfer")
        self.assertFalse(recs[0]["ok"])
        self.assertEqual(recs[0]["to"], "Alice")
        self.assertEqual(recs[0]["amount"], 50.0)
        self.assertEqual(recs[0]["message"], "余额不足")

    def test_withdraw_records_only_when_not_dry_run(self):
        self._patch("do_withdraw", lambda client, cfg, amount, check_only=False: (
            {"reason": "检查通过"}
            if check_only else
            {"withdrawn": 100.0, "deposit_before": 500.0,
             "deposit_after": 400.0, "wallet_after": 260.0}
        ))
        dry = argparse.Namespace(amount=100.0, all=False, dry_run=True, yes=False)
        with contextlib.redirect_stdout(io.StringIO()):
            rc_dry = ma.cmd_withdraw(dry)
        self.assertEqual(rc_dry, 0)
        self.assertEqual(self._read_history(), [])
        yes = argparse.Namespace(amount=100.0, all=False, dry_run=False, yes=True)
        with contextlib.redirect_stdout(io.StringIO()):
            rc_yes = ma.cmd_withdraw(yes)
        self.assertEqual(rc_yes, 0)
        recs = self._read_history()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["action"], "withdraw")
        self.assertTrue(recs[0]["ok"])
        self.assertEqual(recs[0]["amount"], 100.0)
        self.assertEqual(recs[0]["withdrawn"], 100.0)


class TestManualReport(_HistoryCase):
    """report 手动统计与 history 展示。"""

    def _seed_records(self):
        now = time.time()
        daily = [
            {"ts": now - 100, "date": "2026-12-26", "signed": True,
             "red_earned": 20.0, "red_claimed": [{"amount": 20.0}],
             "deposited": 100.0, "water": {"ok": True}},
            {"ts": now - 200, "date": "2026-12-26", "signed": False,
             "red_earned": 0.0, "red_claimed": [], "deposited": 0.0,
             "water": {}},
        ]
        manual = [
            {"ts": now - 300, "kind": "manual", "action": "shop_buy", "ok": True,
             "summary": "金粒顶贴卡 × 1，100.00 金粒", "cost": 100.0,
             "currency": "金粒", "item": "金粒顶贴卡", "quantity": 1,
             "item_id": 17, "message": "购买成功"},
            {"ts": now - 400, "kind": "manual", "action": "shop_buy", "ok": True,
             "summary": "紫晶顶贴卡 × 3，3.00 紫水晶", "cost": 3.0,
             "currency": "紫水晶", "item": "紫晶顶贴卡", "quantity": 3,
             "item_id": 18, "message": "购买成功"},
            {"ts": now - 500, "kind": "manual", "action": "shop_buy", "ok": False,
             "summary": "兴趣小组创建卡 × 1，888.00 金粒", "cost": 888.0,
             "currency": "金粒", "message": "余额不足"},
            {"ts": now - 600, "kind": "manual", "action": "vip_renew", "ok": True,
             "summary": "续费 月度会员，1,000.00 金粒", "cost": 1000.0,
             "currency": "金粒", "message": "续费成功"},
            {"ts": now - 700, "kind": "manual", "action": "transfer", "ok": True,
             "summary": "给 Alice 转账 50.00 金粒", "amount": 50.0,
             "currency": "金粒", "to": "Alice", "message": "转账成功"},
            {"ts": now - 800, "kind": "manual", "action": "withdraw", "ok": True,
             "summary": "取款 20.00 金粒", "amount": 20.0,
             "currency": "金粒", "message": ""},
            {"ts": now - 8 * 86400, "kind": "manual", "action": "shop_buy", "ok": True,
             "summary": "旧记录", "cost": 999.0, "currency": "金粒"},
        ]
        with open(ma.HISTORY_PATH, "w", encoding="utf-8") as f:
            for r in daily + manual:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def test_report_json_and_text_separate_manual_from_daily(self):
        self._seed_records()
        self._patch("load_config", lambda: copy.deepcopy(ma.DEFAULT_CONFIG))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ma.cmd_report(argparse.Namespace(days=7, offline=True,
                                                  save=False, json=True))
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["runs"], 2)
        self.assertEqual(data["manual"], {
            "count": 6, "ok": 5, "failed": 1,
            "shop_buy": 2, "vip_renew": 1, "transfer": 1, "withdraw": 1,
        })
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = ma.cmd_report(argparse.Namespace(days=7, offline=True,
                                                   save=False, json=False))
        text = buf2.getvalue()
        self.assertEqual(rc2, 0)
        self.assertIn("每日流程：执行 2 次", text)
        self.assertIn("手动操作：共 6 次（成功 5 · 失败 1）", text)
        self.assertIn("购物 2 次（100.00 金粒 · 3.00 紫水晶）", text)
        self.assertIn("VIP 续费 1 次（1,000.00 金粒）", text)
        self.assertIn("转账 1 次（50.00 金粒）", text)
        self.assertIn("取款 1 次（合计 20.00 金粒）", text)

    def test_history_text_marks_manual_records(self):
        now = time.time()
        with open(ma.HISTORY_PATH, "w", encoding="utf-8") as f:
            for r in [
                {"ts": now - 300, "kind": "manual", "action": "shop_buy", "ok": True,
                 "summary": "金粒顶贴卡 × 2，200.00 金粒", "message": "购买成功"},
                {"ts": now - 200, "kind": "manual", "action": "transfer", "ok": False,
                 "summary": "给 Bob 转账 50.00 金粒", "message": "余额不足"},
                {"ts": now - 100, "date": "2026-12-26", "signed": True},
            ]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ma.cmd_history(argparse.Namespace(limit=5, json=False))
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("手动 买商品 ✓ 金粒顶贴卡 × 2，200.00 金粒", out)
        self.assertIn("手动 转账 ✗ 给 Bob 转账 50.00 金粒：余额不足", out)
        self.assertIn("签到 ✓", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
