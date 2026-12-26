#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.5 新功能离线测试：VIP 有效期内补齐官方公告套餐目录。

背景：会员有效期内 /account/upgrades 只渲染「已购买升级资格」，其他档位不在
HTML 里。官方 2021-02-18 公告《增加半年、年度VIP套餐》截图列出：
  兑换月度会员 1000金粒/月
  兑换半年会员 5000金粒/半年
  兑换年度会员 10000金粒/年
并注明「需等现有套餐过期后才能兑换新套餐」。本文件覆盖目录补齐、合并与安全边界。

运行：python3 -m pytest -q tests/test_v265.py
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ACTIVE_ONLY = (
    '<h2 class="block-header">已购买升级资格</h2>'
    '<ul class="block-body listPlain"><li><div><dl class="formRow"><dt>'
    '<div class="formRow-labelWrapper">'
    '<label class="formRow-label">兑换月度会员</label>'
    '<dfn class="formRow-hint">1000金粒 / 月</dfn></div></dt><dd>'
    '过期：<time class="u-dt" data-timestamp="1798459386">2026/12/28， 20:03</time>'
    '</dd></dl></div></li></ul>'
)


def plan_block(name, price, period, uid=None, expired_ts=None):
    form = ''
    if uid is not None:
        form = ('<form action="/account/upgrades/%d/purchase" method="post">'
                '<input type="hidden" name="_xfToken" value="tok"><button>购买</button></form>' % uid)
    exp = ''
    if expired_ts is not None:
        exp = '过期：<time data-timestamp="%d">2026/12/20</time>' % int(expired_ts)
    return (
        '<li><div><dl class="formRow"><dt><div class="formRow-labelWrapper">'
        '<label class="formRow-label">%s</label>'
        '<dfn class="formRow-hint">%s金粒 / %s</dfn></div></dt><dd>%s%s</dd></dl></div></li>'
        % (name, price, period, exp, form)
    )


class TestVipCatalogV265(unittest.TestCase):
    def test_active_only_page_fills_three_official_plans(self):
        now = 1798280000
        v = ma.parse_vip(ACTIVE_ONLY, now=now)
        self.assertTrue(v["active"])
        self.assertEqual(v["name"], "兑换月度会员")
        self.assertIsNone(v["purchase_url"])
        self.assertFalse(v["renewable"])
        opts = v["options"]
        self.assertEqual([o["name"] for o in opts],
                         ["兑换月度会员", "兑换半年会员", "兑换年度会员"])
        self.assertEqual([o["cost"] for o in opts], [1000.0, 5000.0, 10000.0])
        self.assertEqual([o["period"] for o in opts], ["月", "半年", "年"])
        self.assertFalse(opts[0].get("catalog"))
        for o in opts[1:]:
            self.assertTrue(o.get("catalog"))
            self.assertEqual(o.get("source"), "official_announcement")
            self.assertFalse(o.get("available"))
            self.assertIsNone(o.get("purchase_url"))
            self.assertIsNone(o.get("expires_ts"))
            self.assertFalse(o.get("purchased"))
        # 默认仍选当前月度，不因为目录里出现别的档位就改变
        self.assertEqual(ma.pick_vip_option(v, None)["name"], "兑换月度会员")
        self.assertIsNone(ma.pick_vip_option(v, None, require_purchase=True))
        half = ma.pick_vip_option(v, "兑换半年会员")
        self.assertEqual(half["cost"], 5000.0)
        self.assertIsNone(ma.pick_vip_option(v, "兑换半年会员", require_purchase=True))
        # 公告目录项没有真实升级 ID，按数字 ID 查找不能误命中
        self.assertIsNone(ma.pick_vip_option(v, "2"))

    def test_expired_page_uses_live_plans_and_no_catalog_duplicates(self):
        now = 1_800_000_000
        html = (
            '<h2 class="block-header">已购买升级资格</h2><ul class="block-body listPlain">'
            + plan_block("兑换月度会员", "1000", "月", expired_ts=now - 100)
            + '</ul><h2 class="block-header">可用升级</h2><ul class="block-body listPlain">'
            + plan_block("兑换月度会员", "1,200", "月", uid=1)
            + plan_block("兑换半年会员", "5,500", "半年", uid=2)
            + plan_block("兑换年度会员", "10,800", "年", uid=3)
            + '</ul>'
        )
        v = ma.parse_vip(html, now=now)
        self.assertTrue(v["expired"])
        self.assertTrue(v["renewable"])
        self.assertEqual(len(v["options"]), 3)
        self.assertEqual([o["cost"] for o in v["options"]], [1200.0, 5500.0, 10800.0])
        self.assertEqual([o["purchase_url"] for o in v["options"]],
                         ["/account/upgrades/1/purchase",
                          "/account/upgrades/2/purchase",
                          "/account/upgrades/3/purchase"])
        for o in v["options"]:
            self.assertFalse(o.get("catalog"))
            self.assertTrue(o.get("available"))
        self.assertEqual(ma.pick_vip_option(v, None, require_purchase=True)["name"],
                         "兑换月度会员")
        self.assertEqual(ma.pick_vip_option(v, "兑换年度会员", require_purchase=True)["cost"],
                         10800.0)

    def test_live_page_with_multiple_options_does_not_inject_catalog(self):
        now = int(__import__("time").time())
        html = (
            '<h2 class="block-header">已购买升级资格</h2><ul class="block-body listPlain">'
            + plan_block("兑换月度会员", "1000", "月", expired_ts=now + 2 * 86400)
            + '</ul><h2 class="block-header">可用升级</h2><ul class="block-body listPlain">'
            + plan_block("兑换季度会员", "2800", "季", uid=2)
            + plan_block("兑换年度会员", "9800", "年", uid=3)
            + '</ul>'
        )
        v = ma.parse_vip(html, now=now)
        self.assertEqual(len(v["options"]), 3)
        self.assertEqual([o["name"] for o in v["options"]],
                         ["兑换月度会员", "兑换季度会员", "兑换年度会员"])
        self.assertFalse(any(o.get("catalog") for o in v["options"]))
        # 当前月度有效且无入口时不自动换档
        self.assertIsNone(ma.pick_vip_option(v, None, require_purchase=True))

    def test_catalog_only_added_when_active_option_has_no_entry(self):
        now = 1_800_000_000
        # 已购有效 + 全局购买链接：页面已给出入口，不再补目录
        html = (ACTIVE_ONLY.replace('data-timestamp="1798459386"', 'data-timestamp="%d"' % (now + 3600))
                + '<a href="/account/upgrades/1/purchase">续费</a>')
        v = ma.parse_vip(html, now=now)
        self.assertEqual(len(v["options"]), 1)
        self.assertTrue(v["renewable"])
        self.assertFalse(v["options"][0].get("catalog"))

    def test_do_vip_renew_catalog_plan_skips_without_post(self):
        class FakeClient:
            def __init__(self):
                self.post_calls = []
            def get(self, path):
                assert path == "/account/upgrades"
                return 200, ACTIVE_ONLY
            def post(self, *a, **k):
                self.post_calls.append((a, k))
                return 200, ""
        now = int(__import__("time").time())
        html = ACTIVE_ONLY.replace('data-timestamp="1798459386"', 'data-timestamp="%d"' % (now + 2 * 86400))
        cli = FakeClient()
        cli.get = lambda path: (200, html)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_vip_renew(cli, cfg, force=True, option="兑换半年会员")
        self.assertFalse(r["renewed"])
        self.assertTrue(r["skipped"])
        self.assertIn("没有购买入口", r["reason"])
        self.assertEqual(r["plan"], "兑换半年会员")
        self.assertEqual(r["cost"], 5000.0)
        self.assertEqual(cli.post_calls, [])


if __name__ == "__main__":
    unittest.main()


# ---- v2.6.5 商店购买前置检查与真实错误提示 -----------------------------------

DETAIL_17 = '''
<meta property="og:title" content="金粒顶贴卡">
<dl class="pairs pairs--justified"><dt>可购买用户组</dt><dd> 服务器宣传权限组 </dd></dl>
<dl class="pairs pairs--justified"><dt>限购</dt><dd>每 1 天最多购买 1 次</dd></dl>
<div class="block"><h3 class="block-minorHeader">价格信息</h3>
<dl class="pairs pairs--justified"><dt>库存</dt><dd> 不限 </dd></dl>
<dl class="pairs pairs--justified pairs--price"><dt>价格</dt><dd> 100 金粒 </dd></dl>
<a href="/tool-shop/17/purchase" class="button button--purchase">兑换</a></div>
<div class="block wallet"><div class="block-body block-row">
<dl class="pairs pairs--justified"><dt>金粒</dt><dd>50</dd></dl>
<dl class="pairs pairs--justified"><dt>钻石</dt><dd>0</dd></dl>
<dl class="pairs pairs--justified"><dt>紫水晶</dt><dd>15</dd></dl>
</div></div>
<div class="bbWrapper">请注意，购买本道具需要【服务器宣传权限】。</div>
'''

DETAIL_17_RICH = DETAIL_17.replace('<dt>金粒</dt><dd>50</dd>', '<dt>金粒</dt><dd>500</dd>')

PURCHASE_FORM = (
    '<form action="/tool-shop/17/purchase" method="post">'
    '<input type="hidden" name="_xfToken" value="tok">'
    '<input type="text" name="quantity" value=""><button>确认</button></form>'
)


class FakeShopClient:
    def __init__(self, detail, purchase_html=None, post_resp='', inventory_html='',
                 inventory_status=200):
        self.detail = detail
        self.purchase_html = purchase_html
        self.post_resp = post_resp
        self.inventory_html = inventory_html
        self.inventory_status = inventory_status
        self.paths = []
        self.posts = []

    def get(self, path):
        self.paths.append(path)
        if path == "/tool-shop/17/":
            return 200, self.detail
        if path == "/tool-shop/17/purchase":
            return 200, (self.purchase_html if self.purchase_html is not None else PURCHASE_FORM)
        if path == "/tool-shop/inventory/":
            return self.inventory_status, self.inventory_html
        return 404, ""

    def post(self, path, data=None, headers=None):
        self.posts.append((path, dict(data or {}), dict(headers or {})))
        return 200, self.post_resp


class TestShopBuyPrecheckV265(unittest.TestCase):
    def test_parse_shop_item_detail_reads_real_page_fields(self):
        d = ma.parse_shop_item_detail(DETAIL_17)
        self.assertEqual(d["group"], "服务器宣传权限组")
        self.assertEqual(d["limit"], "每 1 天最多购买 1 次")
        self.assertEqual(d["stock"], "不限")
        self.assertEqual(d["wallet"], {"金粒": 50.0, "钻石": 0.0, "紫水晶": 15.0})
        self.assertIn("服务器宣传权限", d["notice"])

    def test_insufficient_balance_stops_before_purchase_page_and_post(self):
        cli = FakeShopClient(DETAIL_17)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertFalse(r["ok"])
        self.assertFalse(r["balance_ok"])
        self.assertIn("余额不足", r["message"])
        self.assertIn("需要 100.00 金粒", r["message"])
        self.assertIn("当前只有 50.00 金粒", r["message"])
        self.assertIn("差 50.00", r["message"])
        self.assertEqual(cli.paths, ["/tool-shop/17/"])   # 没打开购买页
        self.assertEqual(cli.posts, [])                   # 更没提交表单
        self.assertEqual(r["price"], 100.0)
        self.assertEqual(r["group"], "服务器宣传权限组")

    def test_dry_run_warns_group_restriction_when_balance_enough(self):
        cli = FakeShopClient(DETAIL_17_RICH)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=False)
        self.assertFalse(r["ok"])
        self.assertTrue(r["balance_ok"])
        self.assertIn("仅限「服务器宣传权限组」购买", r["message"])
        self.assertEqual(cli.paths, ["/tool-shop/17/"])
        self.assertEqual(cli.posts, [])

    def test_json_error_from_xenforo_is_shown_verbatim(self):
        cli = FakeShopClient(DETAIL_17_RICH, post_resp='{"error":"您没有权限购买此道具"}')
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "购买失败：您没有权限购买此道具")
        self.assertEqual(len(cli.posts), 1)
        path, data, headers = cli.posts[0]
        self.assertEqual(path, "/tool-shop/17/purchase")
        self.assertEqual(data.get("quantity"), "1")
        self.assertEqual(headers.get("X-Requested-With"), "XMLHttpRequest")
        self.assertEqual(cli.paths, ["/tool-shop/17/", "/tool-shop/17/purchase"])

    def test_json_success_and_inventory_confirmation(self):
        cli = FakeShopClient(
            DETAIL_17_RICH,
            post_resp='{"status":"ok","_redirect":"/tool-shop/inventory/"}',
            inventory_html='<div class="item">金粒顶贴卡 x1</div>')
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "购买成功")
        self.assertEqual(cli.paths, ["/tool-shop/17/", "/tool-shop/17/purchase",
                                     "/tool-shop/inventory/"])

    def test_json_success_without_inventory_refresh_still_counts_as_success(self):
        cli = FakeShopClient(DETAIL_17_RICH,
                             post_resp='{"status":"ok","_redirect":"/tool-shop/inventory/"}',
                             inventory_html='')
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertIn("背包页暂时没刷新出来", r["message"])

    def test_xf_response_error_variants(self):
        self.assertEqual(ma._xf_response_error('{"error":"余额不足"}'), "余额不足")
        self.assertEqual(ma._xf_response_error('{"errors":[{"message":"没有权限"}]}'), "没有权限")
        self.assertEqual(ma._xf_response_error('{"status":"ok","message":"已提交"}'), "")
        self.assertEqual(ma._xf_response_error(
            '<div class="blockMessage blockMessage--error">购买失败原因</div>'), "购买失败原因")
        self.assertEqual(ma._xf_response_error("plain text"), "")
