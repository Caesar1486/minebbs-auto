#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.6 新功能离线测试：工具商店真实购买闭环（加购 → 付款台 → 扣款 → 到背包）。

真实站点（DBTech Shop 2.x）的 /tool-shop/<id>/purchase 表单按钮是「加入
购物车」，POST 只加购；真正结算在 /tool-shop/checkout 的「购买」按钮：
POST /tool-shop/checkout/update，字段 cart_keys[]、quantity[<key>]、purchase。
本文件覆盖付款台解析、按钮识别、加购→结算→到货核验、数量、失败清理、
已加购不重复加购、背包解析与 CLI 输出。

运行：python3 -m pytest -q tests/test_v266.py
"""
import argparse
import contextlib
import copy
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


# ---- 真实页面结构夹具（按 2026-12-26 实际站点 HTML 简化） --------------------

CHECKOUT_FILLED = '''
<div class="p-body-pageContent">
<form action="/tool-shop/checkout/update" method="post" class="block" data-xf-init="ajax-submit" data-force-flash-message="true">
  <input type="hidden" name="_xfToken" value="1798283564,tok">
  <table class="dataList-table"><tbody class="dataList-rowGroup" id="js-cartItems">
  <tr class="dataList-row prefixGroup">
    <td><label class="iconic"><input type="checkbox" name="cart_keys[]" value="136214-9-0"><i aria-hidden="true"></i></label></td>
    <td><div class="dataList-mainRow"><a href="/tool-shop/9/"> 主题高亮卡（蓝）</a>
      <span class="dataList-hint" dir="auto">主题高亮 （预定义）</span></div></td>
    <td><div class="inputGroup"><input type="number" class="input" value="1" min="1" required="required" name="quantity[136214-9-0]"></div></td>
    <td>500 金粒</td>
  </tr>
  </tbody></table>
  <span class="block-footer-counter"><button type="submit" name="delete" value="1">删除所选</button></span>
  <b>总金额：</b><ul class="listInline"><li>500 金粒</li></ul>
  <button type="submit" name="purchase"><span class="button-text">购买</span></button>
</form>
<div class="block wallet" data-widget-definition="dbtech_shop_wallet"><dl class="pairs"><dt>金粒</dt><dd>197</dd></dl></div>
</div>
'''

CHECKOUT_EMPTY = '''
<div class="p-body-pageContent">
<form action="/tool-shop/checkout/update" method="post" class="block">
  <input type="hidden" name="_xfToken" value="1798283666,tok2">
  <table><tbody></tbody></table>
  <b>总金额：</b>
  <button type="submit" name="purchase">购买</button>
</form>
<div class="block wallet" data-widget-definition="dbtech_shop_wallet">
  <dl><dt>金粒</dt><dd>197</dd></dl><dl><dt>钻石</dt><dd>0</dd></dl><dl><dt>紫水晶</dt><dd>15</dd></dl>
</div>
</div>
'''

PURCHASE_CART = '''
<div class="p-body-pageContent">
<form action="/tool-shop/17/purchase" method="post" class="block" data-xf-init="ajax-submit" data-force-flash-message="true">
  <input type="hidden" name="_xfToken" value="1798283392,tokbuy">
  <dl class="formRow"><dt><label>价格</label></dt><dd>100 金粒</dd></dl>
  <div class="formInfoRow">每 1 天最多购买 1 次</div>
  <input type="number" name="quantity" value="1" min="1" required="required">
  <button type="submit"><i class="fa"></i><span class="button-text">加入购物车</span></button>
  <input type="hidden" name="_xfRedirect" value="https://www.minebbs.com/tool-shop/17/purchase">
</form>
</div>
'''

PURCHASE_LIMIT = PURCHASE_CART.replace(
    '<div class="formInfoRow">每 1 天最多购买 1 次</div>',
    '<div class="formInfoRow">已达限额（1/1）。请从购物车中移除物品后再购买。</div>')

PURCHASE_DIRECT = (
    '<form action="/tool-shop/17/purchase" method="post">'
    '<input type="hidden" name="_xfToken" value="tokdirect">'
    '<input name="quantity" value="">'
    '<button type="submit">购买</button></form>'
)

SHOP_LIST_17 = (
    '<div class="itemList-item structItem">'
    '<div class="structItem-cell structItem-cell--icon">'
    '<a href="/tool-shop/17/" class="avatar"><img src="/x.png" alt="金粒顶贴卡"></a></div>'
    '<div class="structItem-cell structItem-cell--main"><div class="structItem-title">'
    '<a href="/tool-shop/17/" data-tp-primary="on">金粒顶贴卡</a>'
    '<span class="label"><a href="/tool-shop/17/purchase">100 金粒</a></span></div>'
    '<dl><dt>库存</dt><dd>10 / 10</dd></dl></div></div>'
)

INVENTORY_EMPTY = (
    '<div class="p-body-pageContent"><div class="block"><div class="block-container">'
    '<div class="block-body block-row">没有要显示的项目</div></div></div></div>'
)
INVENTORY_ONE = (
    '<div class="p-body-pageContent"><table><tr>'
    '<td><a href="/tool-shop/17/">金粒顶贴卡</a></td>'
    '<td>数量：1</td><td>到期：2027/01/02</td>'
    '</tr></table></div>'
)
INVENTORY_TWO = INVENTORY_ONE.replace('数量：1', '数量：2')


DETAIL_TEMPLATE = '''<meta property="og:title" content="金粒顶贴卡">
<dl class="pairs pairs--justified"><dt>可购买用户组</dt><dd>无限制</dd></dl>
<dl class="pairs pairs--justified"><dt>限购</dt><dd>每 1 天最多购买 1 次</dd></dl>
<dl class="pairs pairs--justified pairs--price"><dt>价格</dt><dd> 100 金粒 </dd></dl>
<a href="/tool-shop/17/purchase" class="button button--purchase">兑换</a>
<div class="block wallet" data-widget-definition="dbtech_shop_wallet">
<dl class="pairs"><dt>金粒</dt><dd>%s</dd></dl>
<dl class="pairs"><dt>钻石</dt><dd>0</dd></dl>
<dl class="pairs"><dt>紫水晶</dt><dd>15</dd></dl>
</div>'''


def _checkout_page(in_cart, gold):
    if not in_cart:
        return CHECKOUT_EMPTY.replace('<dd>197</dd>', '<dd>%g</dd>' % gold)
    html = CHECKOUT_FILLED
    html = html.replace('value="1798283564,tok"', 'value="1798283564,tok%d"' % int(gold))
    html = html.replace('value="136214-9-0"', 'value="136214-17-0"')
    html = html.replace('href="/tool-shop/9/"', 'href="/tool-shop/17/"')
    html = html.replace('主题高亮卡（蓝）', '金粒顶贴卡')
    html = html.replace('主题高亮 （预定义）', '')
    html = html.replace('quantity[136214-9-0]', 'quantity[136214-17-0]')
    html = html.replace('500 金粒', '100 金粒')
    html = html.replace('<dt>金粒</dt><dd>197</dd>', '<dt>金粒</dt><dd>%g</dd>' % gold)
    return html


class SimShopClient:
    """动态模拟站点：状态随 POST 变化，用于验证完整购买闭环。

    支持：加购、付款台提交 purchase、扣款、发到背包、结算报错后删除购物车、
    加购报错、背包刷新延迟（扣款但暂时看不到道具）等分支。
    """

    def __init__(self, wallet=500.0, inv=0, in_cart=False, checkout_error="",
                 add_error="", purchase_resp="", deduct=True, deliver=True,
                 blocked_limit=False, inventory_delay_empty=False):
        self.gold = float(wallet)
        self.inv = int(inv)
        self.in_cart = bool(in_cart)
        self.checkout_error = checkout_error
        self.add_error = add_error
        self.purchase_resp = purchase_resp
        self.deduct = deduct
        self.deliver = deliver
        self.blocked_limit = blocked_limit
        self.inventory_delay_empty = inventory_delay_empty
        self.posts = []
        self.paths = []
        self.deleted = []

    def get(self, path):
        self.paths.append(path)
        if path == "/tool-shop/":
            return 200, SHOP_LIST_17
        if path == "/tool-shop/17/":
            return 200, DETAIL_TEMPLATE % ("%g" % self.gold)
        if path == "/tool-shop/17/purchase":
            return 200, (PURCHASE_LIMIT if self.blocked_limit else PURCHASE_CART)
        if path == "/tool-shop/checkout":
            return 200, _checkout_page(self.in_cart, self.gold)
        if path == "/tool-shop/inventory/":
            if self.inventory_delay_empty:
                return 200, INVENTORY_EMPTY
            if self.inv <= 0:
                return 200, INVENTORY_EMPTY
            if self.inv == 1:
                return 200, INVENTORY_ONE
            return 200, INVENTORY_ONE.replace('数量：1', '数量：%d' % self.inv)
        return 404, ""

    def post(self, path, data=None, headers=None):
        self.posts.append({"path": path, "data": data, "headers": dict(headers or {})})
        pairs = list(data or []) if isinstance(data, (list, tuple)) else list((data or {}).items())
        d = dict(pairs)
        if path == "/tool-shop/17/purchase":
            if self.add_error:
                return 200, self.add_error
            self.in_cart = True
            return 200, '<div class="blockMessage blockMessage--success">已加入购物车</div>'
        if path == "/tool-shop/checkout/update":
            if "delete" in d:
                keys = [v for k, v in pairs if k == "cart_keys[]"]
                self.deleted.extend(keys)
                if "136214-17-0" in keys:
                    self.in_cart = False
                return 200, "已删除"
            if "purchase" in d:
                if self.checkout_error:
                    return 200, self.checkout_error
                if not self.in_cart:
                    return 200, '<div class="blockMessage blockMessage--error">购物车是空的</div>'
                if self.add_error:
                    return 200, self.add_error
                qty = int(d.get("quantity[136214-17-0]") or 1)
                need = 100 * qty
                if self.gold < need:
                    return 200, '<div class="blockMessage blockMessage--error">余额不足</div>'
                self.in_cart = False
                if self.deduct:
                    self.gold -= need
                if self.deliver:
                    self.inv += qty
                return 200, self.purchase_resp
        return 404, ""

    def sync_cookies(self):
        pass


class _Base(unittest.TestCase):
    """统一屏蔽 human_pause 的随机等待，避免测试被停顿拖慢。"""

    def setUp(self):
        self._pause = ma.human_pause
        ma.human_pause = lambda *a, **k: None

    def tearDown(self):
        ma.human_pause = self._pause


class TestCheckoutParsingV266(unittest.TestCase):
    """解析层：付款台条目 / 合计 / 钱包、购买页按钮与限额、背包行与空状态。"""

    def test_parse_filled_checkout_real_structure(self):
        c = ma.parse_shop_checkout(CHECKOUT_FILLED)
        self.assertFalse(c["empty"])
        self.assertEqual(c["count"], 1)
        self.assertEqual(c["token"], "1798283564,tok")
        self.assertEqual(c["action"], "/tool-shop/checkout/update")
        it = c["items"][0]
        self.assertEqual(it["key"], "136214-9-0")
        self.assertEqual(it["id"], 9)
        self.assertEqual(it["title"], "主题高亮卡（蓝）")
        self.assertEqual(it["variant"], "主题高亮 （预定义）")
        self.assertEqual(it["quantity"], 1)
        self.assertEqual(it["amount"], 500.0)
        self.assertEqual(it["currency"], "金粒")
        self.assertEqual(c["total"], {"金粒": 500.0})
        self.assertEqual(c["wallet"], {"金粒": 197.0})

    def test_parse_empty_checkout(self):
        c = ma.parse_shop_checkout(CHECKOUT_EMPTY)
        self.assertTrue(c["empty"])
        self.assertEqual(c["items"], [])
        self.assertEqual(c["total"], {})
        self.assertEqual(c["wallet"], {"金粒": 197.0, "钻石": 0.0, "紫水晶": 15.0})
        self.assertEqual(c["token"], "1798283666,tok2")

    def test_parse_purchase_page_cart_button_and_limit(self):
        info = ma._purchase_form_info(PURCHASE_CART, "/tool-shop/17/purchase")
        self.assertTrue(info["form_found"])
        self.assertTrue(info["uses_cart"])
        self.assertEqual(info["buttons"], ["加入购物车"])
        self.assertEqual(info["blocked_reason"], "")
        self.assertIn(("_xfToken", "1798283392,tokbuy"), info["fields"])
        self.assertIn(("quantity", "1"), info["fields"])
        lim = ma._purchase_form_info(PURCHASE_LIMIT, "/tool-shop/17/purchase")
        self.assertIn("已达限额", lim["blocked_reason"])
        direct = ma._purchase_form_info(PURCHASE_DIRECT, "/tool-shop/17/purchase")
        self.assertFalse(direct["uses_cart"])
        self.assertEqual(direct["buttons"], ["购买"])

    def test_parse_inventory_real_rows_and_empty_notice(self):
        self.assertEqual(ma.parse_inventory(INVENTORY_EMPTY), [])
        inv = ma.parse_inventory(INVENTORY_ONE)
        self.assertEqual(len(inv), 1)
        self.assertEqual(inv[0]["id"], 17)
        self.assertEqual(inv[0]["title"], "金粒顶贴卡")
        self.assertEqual(inv[0]["count"], "1")
        self.assertEqual(inv[0]["expiry"], "2027/01/02")
        two = ma.parse_inventory(INVENTORY_TWO)
        self.assertEqual(two[0]["count"], "2")
        found, n = ma._inventory_quantity(two, 17, "金粒顶贴卡")
        self.assertTrue(found)
        self.assertEqual(n, 2.0)
        # 没有行结构的旧页面：纯链接仍可解析
        old = ma.parse_inventory('<a href="/tool-shop/17/">金粒顶贴卡</a>'
                                 '<a href="/tool-shop/9/">蓝色高亮卡</a>')
        self.assertEqual([x["id"] for x in old], [17, 9])


class TestShopCartBuyV266(_Base):
    """购买流程：加购 → 付款台结算 → 扣款 / 到货核验 / 失败清理。"""

    def test_cart_purchase_success_delivers_and_charges(self):
        cli = SimShopClient(wallet=500)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertTrue(r["delivered"])
        self.assertTrue(r["charged"])
        self.assertTrue(r["cart_added"])
        self.assertEqual(r["flow"], "cart")
        self.assertEqual(r["message"], "购买成功，已到背包：金粒顶贴卡 ×1")
        self.assertEqual(r["inventory_item"]["id"], 17)
        self.assertEqual(r["wallet_after"]["金粒"], 400.0)
        # 两次提交：先加购，再付款台 purchase
        self.assertEqual([p["path"] for p in cli.posts],
                         ["/tool-shop/17/purchase", "/tool-shop/checkout/update"])
        add = cli.posts[0]
        self.assertEqual(add["data"]["quantity"], "1")
        self.assertNotIn("X-Requested-With", add["headers"])
        pay_pairs = cli.posts[1]["data"]
        self.assertIn(("cart_keys[]", "136214-17-0"), pay_pairs)
        self.assertIn(("quantity[136214-17-0]", "1"), pay_pairs)
        self.assertIn(("purchase", ""), pay_pairs)
        self.assertEqual(cli.gold, 400.0)
        self.assertEqual(cli.inv, 1)
        self.assertFalse(cli.in_cart)

    def test_cart_purchase_quantity_two(self):
        cli = SimShopClient(wallet=500)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                           confirm=True, quantity=2)
        self.assertTrue(r["ok"])
        self.assertTrue(r["delivered"])
        self.assertTrue(r["charged"])
        self.assertEqual(r["quantity"], 2)
        self.assertEqual(r["cost"], 200.0)
        self.assertIn("×2", r["message"])
        self.assertEqual(cli.posts[0]["data"]["quantity"], "2")
        pay_pairs = cli.posts[1]["data"]
        self.assertIn(("quantity[136214-17-0]", "2"), pay_pairs)
        self.assertEqual(cli.gold, 300.0)
        self.assertEqual(cli.inv, 2)

    def test_quantity_balance_insufficient_blocks_before_network(self):
        cli = SimShopClient(wallet=150)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17,
                           confirm=False, quantity=2)
        self.assertFalse(r["ok"])
        self.assertFalse(r["balance_ok"])
        self.assertIn("需要 200.00 金粒（100.00 × 2）", r["message"])
        self.assertIn("当前只有 150.00 金粒", r["message"])
        self.assertIn("差 50.00", r["message"])
        self.assertEqual(cli.paths, ["/tool-shop/17/"])
        self.assertEqual(cli.posts, [])

    def test_purchase_page_limit_blocks_before_add(self):
        cli = SimShopClient(wallet=500, blocked_limit=True)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertFalse(r["ok"])
        self.assertIn("已达限额", r["message"])
        self.assertEqual(cli.posts, [])
        self.assertFalse(cli.in_cart)
        self.assertEqual(cli.paths[0], "/tool-shop/17/")
        self.assertIn("/tool-shop/17/purchase", cli.paths)

    def test_checkout_error_cleans_up_added_cart_item(self):
        cli = SimShopClient(wallet=500,
                            checkout_error='<div class="blockMessage blockMessage--error">余额不足</div>')
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertFalse(r["ok"])
        self.assertIn("购买失败：余额不足", r["message"])
        self.assertIn("已将该商品移出购物车", r["message"])
        self.assertEqual([p["path"] for p in cli.posts],
                         ["/tool-shop/17/purchase", "/tool-shop/checkout/update",
                          "/tool-shop/checkout/update"])
        self.assertIn("delete", dict(cli.posts[-1]["data"]))
        self.assertEqual(cli.deleted, ["136214-17-0"])
        self.assertFalse(cli.in_cart)
        self.assertEqual(cli.gold, 500.0)      # 没扣款
        self.assertEqual(cli.inv, 0)          # 没到货

    def test_existing_cart_item_not_added_again(self):
        cli = SimShopClient(wallet=500, in_cart=True)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertTrue(r["delivered"])
        self.assertFalse(r["cart_added"])
        self.assertEqual([p["path"] for p in cli.posts], ["/tool-shop/checkout/update"])
        self.assertIn(("cart_keys[]", "136214-17-0"), cli.posts[0]["data"])
        self.assertEqual(cli.inv, 1)

    def test_add_to_cart_error_returns_site_message(self):
        cli = SimShopClient(wallet=500,
                            add_error='{"error":"您没有权限购买此道具"}')
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["message"], "加入购物车失败：您没有权限购买此道具")
        self.assertEqual([p["path"] for p in cli.posts], ["/tool-shop/17/purchase"])
        self.assertFalse(cli.in_cart)

    def test_charged_but_inventory_not_refreshed_still_succeeds(self):
        cli = SimShopClient(wallet=500, inventory_delay_empty=True)
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertFalse(r["delivered"])
        self.assertTrue(r["charged"])
        self.assertIn("已扣款", r["message"])
        self.assertEqual(cli.gold, 400.0)

    def test_empty_response_still_confirmed_by_inventory_and_wallet(self):
        # purchase_resp 为空串：不靠提示文案，靠背包 + 钱包扣款双重核验
        cli = SimShopClient(wallet=500, purchase_resp="")
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 17, confirm=True)
        self.assertTrue(r["ok"])
        self.assertTrue(r["delivered"])
        self.assertTrue(r["charged"])
        self.assertIn("已到背包", r["message"])


class TestCartCommandsV266(_Base):
    """命令行层：shop cart 文本与 JSON、buy 预检、remove_cart_items 与清空。"""

    def _run_shop_cmd(self, act, **kw):
        cli = SimShopClient(wallet=500)
        old_cfg, old_cli = ma.load_config, ma.MineBBS
        ma.load_config = lambda: copy.deepcopy(ma.DEFAULT_CONFIG)
        ma.MineBBS = lambda cfg: cli
        args = argparse.Namespace(action=act, item_id=kw.get("item_id"),
                                  quantity=kw.get("quantity", 1),
                                  yes=kw.get("yes", False), json=kw.get("json", False))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = ma.cmd_shop(args)
        finally:
            ma.load_config, ma.MineBBS = old_cfg, old_cli
        return rc, buf.getvalue(), cli

    def test_cmd_shop_cart_json_when_empty_and_filled(self):
        rc, out, cli = self._run_shop_cmd("cart", json=True)
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertTrue(data["empty"])
        self.assertEqual(cli.posts, [])
        # 非 JSON 输出走同一解析器
        rc2, out2, _ = self._run_shop_cmd("cart")
        self.assertEqual(rc2, 0)
        self.assertIn("购物车是空的", out2)

    def test_cmd_shop_buy_dry_run_shows_quantity_and_total(self):
        rc, out, cli = self._run_shop_cmd("buy", item_id=17, quantity=2, yes=False)
        self.assertEqual(rc, 1)
        self.assertIn("数量 2", out)
        self.assertIn("200.00 金粒", out)
        self.assertIn("100.00 × 2", out)
        self.assertIn("加入购物车", out)
        self.assertEqual(cli.posts, [])

    def test_remove_cart_items_sends_delete_and_verifies(self):
        cli = SimShopClient(wallet=500, in_cart=True)
        r = ma.remove_cart_items(cli, ["136214-17-0"])
        self.assertTrue(r["ok"])
        self.assertEqual(r["removed"], 1)
        self.assertIn("delete", dict(cli.posts[0]["data"]))
        self.assertEqual(cli.deleted, ["136214-17-0"])
        self.assertFalse(cli.in_cart)

    def test_cmd_shop_cart_filled_text_and_clear(self):
        cli = SimShopClient(wallet=500, in_cart=True)
        old_cfg, old_cli = ma.load_config, ma.MineBBS
        ma.load_config = lambda: copy.deepcopy(ma.DEFAULT_CONFIG)
        ma.MineBBS = lambda cfg: cli
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ma.cmd_shop(argparse.Namespace(action="cart", item_id=None,
                                                    quantity=1, yes=False, json=False))
            out = buf.getvalue()
            self.assertEqual(rc, 0)
            self.assertIn("购物车（1 件）", out)
            self.assertIn("金粒顶贴卡 x1", out)
            self.assertIn("总金额：100.00 金粒", out)
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = ma.cmd_shop(argparse.Namespace(action="clear", item_id=None,
                                                     quantity=1, yes=False, json=False))
            out2 = buf2.getvalue()
            self.assertEqual(rc2, 0)
            self.assertIn("已移出购物车 1 件", out2)
            self.assertFalse(cli.in_cart)
        finally:
            ma.load_config, ma.MineBBS = old_cfg, old_cli


if __name__ == "__main__":
    unittest.main()
