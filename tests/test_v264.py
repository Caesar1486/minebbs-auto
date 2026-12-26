#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.4 新功能离线测试。

覆盖：
- read_key 真实 PTY 字节流：CSI/SS3 方向键、带修饰参数、Home/End/PgUp/PgDn、
  慢速 ESC 序列、单独 Esc、UTF-8 多字节、超时、未知序列不残留；
- Windows 扫描码映射（纯函数）；
- 工具商店 HTML：头像链接在前时标题仍解析正确、售罄/下架商品状态、价格；
- VIP 多套餐解析、套餐选择安全规则、指定套餐续费与 dry-run；
- 商品详情页价格解析与售罄拦截（用真实结构夹具）。

运行：python3 -m pytest -q tests/test_v264.py
"""
import copy
import os
import pty
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


# ---------------------------------------------------------------------------
# 真实 PTY 键盘字节测试
# ---------------------------------------------------------------------------

def _read_key_with_pty(chunks, timeout=2.0, second=False):
    """在真实 pty 上给 read_key 喂字节。

    chunks 里的 bytes 会写入主端，float/int 表示等待秒数；返回 read_key 结果
    （second=True 时连续读两个键，返回元组）。
    """
    master, slave = pty.openpty()
    fake_stdin = os.fdopen(os.dup(slave), "rb", buffering=0)
    errors = []

    def writer():
        try:
            time.sleep(0.06)  # 等 read_key 把终端切到 raw
            for item in chunks:
                if isinstance(item, (int, float)):
                    time.sleep(item)
                else:
                    os.write(master, item)
        except Exception as e:  # noqa
            errors.append(e)

    t = threading.Thread(target=writer, daemon=True)
    try:
        with mock.patch.object(sys, "stdin", fake_stdin):
            t.start()
            first = ma.read_key(timeout=timeout)
            second_val = ma.read_key(timeout=timeout) if second else None
        return (first, second_val) if second else first
    finally:
        t.join(timeout=1.0)
        try:
            fake_stdin.close()
        except Exception:
            pass
        for fd in (master, slave):
            try:
                os.close(fd)
            except OSError:
                pass
        if errors:
            raise errors[0]


class TestReadKeyPty(unittest.TestCase):
    """直接喂真实终端字节，不 mock read_key；这类 bug 只有这样才能测到。"""

    def test_csi_arrows(self):
        cases = [
            (b"\x1b[A", "up"), (b"\x1b[B", "down"),
            (b"\x1b[C", "right"), (b"\x1b[D", "left"),
        ]
        for data, want in cases:
            self.assertEqual(_read_key_with_pty([data]), want, repr(data))

    def test_ss3_app_mode_arrows(self):
        # Termux / 部分终端方向键发 ESC O X，旧版漏了 C/D
        for data, want in [
            (b"\x1bOA", "up"), (b"\x1bOB", "down"),
            (b"\x1bOC", "right"), (b"\x1bOD", "left"),
            (b"\x1bOH", "home"), (b"\x1bOF", "end"),
        ]:
            self.assertEqual(_read_key_with_pty([data]), want, repr(data))

    def test_csi_with_modifier_params(self):
        for data, want in [
            (b"\x1b[1;5C", "right"), (b"\x1b[1;2D", "left"),
            (b"\x1b[1;5A", "up"), (b"\x1b[1;5B", "down"),
        ]:
            self.assertEqual(_read_key_with_pty([data]), want, repr(data))

    def test_home_end_pgup_pgdn(self):
        for data, want in [
            (b"\x1b[H", "home"), (b"\x1b[F", "end"),
            (b"\x1b[1~", "home"), (b"\x1b[4~", "end"),
            (b"\x1b[5~", "pgup"), (b"\x1b[6~", "pgdn"),
            (b"\x1b[2~", "insert"), (b"\x1b[3~", "delete"),
        ]:
            self.assertEqual(_read_key_with_pty([data]), want, repr(data))

    def test_slow_escape_sequence_still_decoded(self):
        # 手机远程终端可能把 ESC 和 [ D 分几次送到；0.12 秒间隔旧版会误判成 Esc
        r = _read_key_with_pty([b"\x1b", 0.12, b"[", 0.12, b"D"])
        self.assertEqual(r, "left")

    def test_lone_escape_returns_esc(self):
        self.assertEqual(_read_key_with_pty([b"\x1b"]), "esc")

    def test_unknown_csi_is_consumed_without_residue(self):
        first, second = _read_key_with_pty([b"\x1b[99~x"], second=True)
        self.assertEqual(first, "")
        self.assertEqual(second, "x")

    def test_utf8_char_and_text_keys(self):
        self.assertEqual(_read_key_with_pty(["中".encode("utf-8")]), "中")
        self.assertEqual(_read_key_with_pty([b"R"]), "r")
        self.assertEqual(_read_key_with_pty([b"\r"]), "enter")
        self.assertEqual(_read_key_with_pty([b"\t"]), "tab")
        self.assertEqual(_read_key_with_pty([b"\x1b[Z"]), "backtab")

    def test_timeout_without_input_returns_none(self):
        # 不启动 writer，直接读超时
        master, slave = pty.openpty()
        fake_stdin = os.fdopen(os.dup(slave), "rb", buffering=0)
        try:
            with mock.patch.object(sys, "stdin", fake_stdin):
                self.assertIsNone(ma.read_key(timeout=0.08))
        finally:
            fake_stdin.close()
            os.close(master)
            os.close(slave)

    def test_ctrl_c_raises(self):
        with self.assertRaises(KeyboardInterrupt):
            _read_key_with_pty([b"\x03"])

    def test_windows_scan_code_map(self):
        self.assertEqual(ma._map_windows_scan_key("K"), "left")
        self.assertEqual(ma._map_windows_scan_key("M"), "right")
        self.assertEqual(ma._map_windows_scan_key("H"), "up")
        self.assertEqual(ma._map_windows_scan_key("P"), "down")
        self.assertEqual(ma._map_windows_scan_key("G"), "home")
        self.assertEqual(ma._map_windows_scan_key("O"), "end")
        self.assertEqual(ma._map_windows_scan_key("I"), "pgup")
        self.assertEqual(ma._map_windows_scan_key("Q"), "pgdn")
        self.assertEqual(ma._map_windows_scan_key("?"), "")


# ---------------------------------------------------------------------------
# 商店解析夹具：贴着真实 MineBBS tool-shop HTML 结构
# ---------------------------------------------------------------------------

SHOP_AVATAR_HTML = (
    '<div class="itemList-item structItem">'
    '<div class="structItem-cell structItem-cell--icon">'
    '<a href="/tool-shop/18/" class="avatar avatar--square"><img src="/x.png" alt="紫晶顶贴卡"></a>'
    '</div><div class="structItem-cell structItem-cell--main">'
    '<div class="structItem-title">'
    '<a href="/tool-shop/18/" data-tp-primary="on">紫晶顶贴卡</a>'
    '<span class="label label--primary label--smallest">'
    '<a href="/tool-shop/18/purchase">1 紫水晶</a></span></div>'
    '<div class="structItem-minor"><ul><li>MineBBS</li></ul></div></div>'
    '<div class="structItem-cell structItem-cell--itemMeta">'
    '<dl class="pairs pairs--justified"><dt>库存</dt><dd>不限</dd></dl>'
    '<dl class="pairs pairs--justified"><dt>销量</dt><dd>51,824</dd></dl></div></div>'
    '<div class="itemList-item structItem">'
    '<a href="/tool-shop/17/" class="avatar"><img src="/y.png" alt="金粒顶贴卡"></a>'
    '<div class="structItem-title"><a href="/tool-shop/17/" data-tp-primary="on">金粒顶贴卡</a>'
    '<span class="label label--primary label--smallest">'
    '<a href="/tool-shop/17/purchase">100 金粒</a></span></div>'
    '<dl><dt>库存</dt><dd>10 / 10</dd></dl></div>'
    '<div class="itemList-item structItem">'
    '<a href="/tool-shop/6/" class="avatar"><img src="/z.png" alt="兴趣小组创建卡"></a>'
    '<div class="structItem-title"><a href="/tool-shop/6/" data-tp-primary="on">兴趣小组创建卡</a>'
    '<span class="label label--primary label--smallest"> 已售罄 </span></div>'
    '<dl><dt>库存</dt><dd>0 / 5</dd></dl></div>'
)


class TestShopParseV264(unittest.TestCase):
    def test_title_skips_avatar_anchor(self):
        items = ma.parse_shop_items(SHOP_AVATAR_HTML)
        self.assertEqual([x["id"] for x in items], [18, 17, 6])
        self.assertEqual(items[0]["title"], "紫晶顶贴卡")
        self.assertEqual(items[0]["price"], 1.0)
        self.assertEqual(items[0]["currency"], "紫水晶")
        self.assertEqual(items[0]["stock"], "不限")
        self.assertTrue(items[0]["available"])
        self.assertEqual(items[0]["status"], "")
        self.assertEqual(items[1]["title"], "金粒顶贴卡")
        self.assertEqual(items[1]["price"], 100.0)
        self.assertEqual(items[1]["currency"], "金粒")
        self.assertEqual(items[1]["stock"], "10 / 10")

    def test_sold_out_item_shape(self):
        it = ma.parse_shop_items(SHOP_AVATAR_HTML)[2]
        self.assertEqual(it["title"], "兴趣小组创建卡")
        self.assertIsNone(it["price"])
        self.assertFalse(it["available"])
        self.assertEqual(it["status"], "已售罄")
        self.assertEqual(it["stock"], "0 / 5")

    def test_title_not_polluted_by_price_label(self):
        items = ma.parse_shop_items(SHOP_AVATAR_HTML)
        self.assertNotIn("紫水晶", items[0]["title"])
        self.assertNotIn("100", items[1]["title"])
        self.assertEqual(items[0]["title"], "紫晶顶贴卡")
        self.assertEqual(items[1]["title"], "金粒顶贴卡")


# ---------------------------------------------------------------------------
# VIP 多套餐夹具与测试
# ---------------------------------------------------------------------------

def multi_vip_html(active_ts=None):
    """含已购月度 + 两个可购套餐（季/年）的真实结构夹具。"""
    parts = [
        '<div class="block"><div class="block-container">'
        '<h2 class="block-header">已购买升级资格</h2><ul class="block-body listPlain">'
    ]
    if active_ts is not None:
        parts.append(
            '<li><div><dl class="formRow"><dt>'
            '<div class="formRow-labelWrapper">'
            '<label class="formRow-label">兑换月度会员</label>'
            '<dfn class="formRow-hint">1000金粒 / 月</dfn></div></dt>'
            '<dd>过期：<time class="u-dt" data-timestamp="%d">2026/12/28， 20:03</time>'
            '<div class="formRow-explain"><ul class="font1"><li>专属 VIP 标识</li>'
            '<li>自定义签名</li></ul></div></dd></dl></div></li>' % int(active_ts)
        )
    parts.append(
        '</ul></div></div>'
        '<div class="block"><div class="block-container">'
        '<h2 class="block-header">可用升级</h2><ul class="block-body listPlain">'
        '<li><div><dl class="formRow"><dt>'
        '<div class="formRow-labelWrapper">'
        '<label class="formRow-label">季度会员</label>'
        '<dfn class="formRow-hint">2,800金粒 / 季</dfn></div></dt>'
        '<dd>一个季度（3 个月）'
        '<form action="/account/upgrades/2/purchase" method="post">'
        '<input type="hidden" name="_xfToken" value="tokq">'
        '<button type="submit">购买</button></form></dd></dl></div></li>'
        '<li><div><dl class="formRow"><dt>'
        '<div class="formRow-labelWrapper">'
        '<label class="formRow-label">年度会员</label>'
        '<dfn class="formRow-hint">9,800金粒 / 年</dfn></div></dt>'
        '<dd>一年（12 个月）'
        '<form action="/account/upgrades/3/purchase" method="post">'
        '<input type="hidden" name="_xfToken" value="toky">'
        '<button type="submit">购买</button></form></dd></dl></div></li>'
        '</ul></div></div>'
    )
    return "".join(parts)


class _FakeClient:
    def __init__(self, routes=None, posts=None):
        self.routes = routes or {}
        self.posts = posts or {}
        self.get_calls = []
        self.post_calls = []

    def get(self, path):
        self.get_calls.append(path)
        r = self.routes.get(path, (404, ""))
        return r(path) if callable(r) else r

    def post(self, path, data=None, headers=None):
        self.post_calls.append((path, dict(data or {}), dict(headers or {})))
        r = self.posts.get(path, (404, ""))
        return r(path, data, headers) if callable(r) else r

    def sync_cookies(self):
        pass


class _Base(unittest.TestCase):
    def setUp(self):
        self._old_pause = ma.human_pause
        ma.human_pause = lambda *a, **k: None

    def tearDown(self):
        ma.human_pause = self._old_pause


class TestVipMultiPlanV264(_Base):
    def test_parse_multi_plans_including_nested_li(self):
        now = 1_800_000_000
        ts = int(now + 2 * 86400)
        html = multi_vip_html(ts)
        vip = ma.parse_vip(html, now=now)
        self.assertTrue(vip["active"])
        self.assertEqual(vip["name"], "兑换月度会员")
        self.assertEqual(vip["cost"], 1000.0)
        self.assertEqual(vip["days_left"], 2)
        names = [o["name"] for o in vip["options"]]
        self.assertEqual(names, ["兑换月度会员", "季度会员", "年度会员"])
        q = vip["options"][1]
        self.assertEqual(q["cost"], 2800.0)
        self.assertEqual(q["currency"], "金粒")
        self.assertEqual(q["period"], "季")
        self.assertEqual(q["upgrade_id"], 2)
        self.assertEqual(q["purchase_url"], "/account/upgrades/2/purchase")
        self.assertTrue(q["available"])
        self.assertFalse(q["purchased"])
        y = vip["options"][2]
        self.assertEqual(y["cost"], 9800.0)
        self.assertEqual(y["period"], "年")
        self.assertEqual(y["upgrade_id"], 3)
        # 嵌套特权 li 不能把外层套餐截断
        self.assertEqual(vip["options"][0]["expires_ts"], ts)

    def test_active_current_plan_without_entry_never_auto_switches(self):
        now = 1_800_000_000
        vip = ma.parse_vip(multi_vip_html(int(now + 2 * 86400)), now=now)
        self.assertFalse(vip["renewable"])
        self.assertIsNone(vip["purchase_url"])
        # 没指定套餐时：当前套餐有效且无入口 -> 不擅自换其他档
        self.assertIsNone(ma.pick_vip_option(vip, None, require_purchase=True))
        # 明确指定其他套餐时才允许选它
        q = ma.pick_vip_option(vip, "季度会员", require_purchase=True)
        self.assertEqual(q["upgrade_id"], 2)
        y = ma.pick_vip_option(vip, "3", require_purchase=True)
        self.assertEqual(y["name"], "年度会员")
        # 指定了页面没有的套餐 -> None，不偷换
        self.assertIsNone(ma.pick_vip_option(vip, "永久会员", require_purchase=True))

    def test_expired_picks_cheapest_purchasable_plan(self):
        now = 1_800_000_000
        vip = ma.parse_vip(multi_vip_html(int(now - 100)), now=now)
        self.assertTrue(vip["expired"])
        self.assertTrue(vip["renewable"])
        self.assertEqual(vip["purchase_url"], "/account/upgrades/2/purchase")
        self.assertEqual(vip["cost"], 2800.0)
        pick = ma.pick_vip_option(vip, None, require_purchase=True)
        self.assertEqual(pick["name"], "季度会员")

    def test_do_vip_renew_dry_run_with_preferred_plan(self):
        now = int(time.time())
        html = multi_vip_html(int(now + 3600))
        cli = _FakeClient(routes={"/account/upgrades": (200, html)})
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        cfg["vip"]["preferred_plan"] = "年度会员"
        r = ma.do_vip_renew(cli, cfg, force=True, dry_run=True)
        self.assertTrue(r.get("would_renew"))
        self.assertEqual(r["plan"], "年度会员")
        self.assertEqual(r["cost"], 9800.0)
        self.assertEqual(r["purchase_url"], ma.resolve_site_url("/account/upgrades/3/purchase"))
        self.assertEqual(cli.post_calls, [])

    def test_do_vip_renew_posts_selected_plan_form(self):
        now = int(time.time())
        before = int(now + 3600)
        after = int(now + 90 * 86400)
        # 第一次是已购月度（无入口），续费成功后页面变成三条套餐里季度生效的样子；
        # 这里用简单响应验证提交到 /account/upgrades/2/purchase 而不是默认套餐
        calls = {"n": 0}
        page_upgraded = multi_vip_html(after).replace("季度会员", "季度会员").replace(
            '<h2 class="block-header">已购买升级资格</h2>',
            '<h2 class="block-header">已购买升级资格</h2>')
        routes = {
            "/account/upgrades": lambda p: (200, multi_vip_html(before) if calls["n"] == 0 else page_upgraded),
            "/account/upgrades/2/purchase": (200, (
                '<form action="/account/upgrades/2/purchase" method="post">'
                '<input type="hidden" name="_xfToken" value="tokq">'
                '<button type="submit">购买</button></form>')),
        }
        posts = {"/account/upgrades/2/purchase": (200, "购买成功")}
        cli = _FakeClient(routes=routes, posts=posts)
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_vip_renew(cli, cfg, force=True, option="季度会员")
        calls["n"] += 1
        self.assertTrue(r["attempted"])
        self.assertEqual(r["plan"], "季度会员")
        self.assertEqual(len(cli.post_calls), 1)
        self.assertEqual(cli.post_calls[0][0], "/account/upgrades/2/purchase")
        self.assertEqual(cli.post_calls[0][1].get("_xfToken"), "tokq")

    def test_do_vip_renew_unknown_preferred_skips(self):
        now = int(time.time())
        cli = _FakeClient(routes={"/account/upgrades": (200, multi_vip_html(int(now + 3600)))})
        cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
        r = ma.do_vip_renew(cli, cfg, force=True, option="不存在套餐")
        self.assertTrue(r["skipped"])
        self.assertIn("没有找到可购买套餐", r["reason"])
        self.assertEqual(cli.post_calls, [])

    def test_expired_same_plan_merges_and_uses_current_price(self):
        now = 1_800_000_000
        html = (
            '<h2 class="block-header">已购买升级资格</h2><ul class="block-body listPlain">'
            '<li><div><dl class="formRow"><dt><div class="formRow-labelWrapper">'
            '<label class="formRow-label">兑换月度会员</label>'
            '<dfn class="formRow-hint">1000金粒 / 月</dfn></div></dt><dd>'
            '过期：<time data-timestamp="%d">2026/12/20</time></dd></dl></div></li></ul>'
            '<h2 class="block-header">可用升级</h2><ul class="block-body listPlain">'
            '<li><div><dl class="formRow"><dt><div class="formRow-labelWrapper">'
            '<label class="formRow-label">兑换月度会员</label>'
            '<dfn class="formRow-hint">1,200金粒 / 月</dfn></div></dt><dd>'
            '<form action="/account/upgrades/1/purchase" method="post">'
            '<input type="hidden" name="_xfToken" value="tok"><button>购买</button></form>'
            '</dd></dl></div></li></ul>'
        ) % int(now - 100)
        v = ma.parse_vip(html, now=now)
        self.assertTrue(v["expired"])
        self.assertEqual(len(v["options"]), 1)
        self.assertEqual(v["options"][0]["expires_ts"], now - 100)
        self.assertEqual(v["options"][0]["purchase_url"], "/account/upgrades/1/purchase")
        self.assertEqual(v["options"][0]["upgrade_id"], 1)
        self.assertEqual(v["cost"], 1200.0)
        self.assertEqual(v["purchase_url"], "/account/upgrades/1/purchase")
        self.assertTrue(v["renewable"])
        self.assertEqual(v["options"][0]["purchased"], True)
        self.assertEqual(v["options"][0]["available"], True)

    def test_real_page_shape_active_only_fills_catalog(self):
        # 真实 /account/upgrades 页面在会员有效期内只渲染已购月度；v2.6.5 起
        # 用官方公告目录补齐半年/年度参考档位（不生成购买入口）。
        html = (
            '<h2 class="block-header">已购买升级资格</h2>'
            '<ul class="block-body listPlain"><li><div><dl class="formRow"><dt>'
            '<div class="formRow-labelWrapper">'
            '<label class="formRow-label">兑换月度会员</label>'
            '<dfn class="formRow-hint">1000金粒 / 月</dfn></div></dt><dd>'
            '过期：<time class="u-dt" data-timestamp="1798459386">2026/12/28， 20:03</time>'
            '</dd></dl></div></li></ul>'
        )
        v = ma.parse_vip(html, now=1798280000)
        self.assertTrue(v["active"])
        self.assertEqual(v["days_left"], 2)
        self.assertEqual(len(v["options"]), 3)
        self.assertEqual(v["options"][0]["period"], "月")
        self.assertEqual(v["options"][0]["cost"], 1000.0)
        self.assertTrue(v["options"][1].get("catalog"))
        self.assertTrue(v["options"][2].get("catalog"))


class TestBuyItemV264(_Base):
    DETAIL_HTML = (
        '<meta property="og:title" content="紫晶顶贴卡">'
        '<div class="block-row--pricingInfo">'
        '<dl class="pairs pairs--justified"><dt>库存</dt><dd>不限</dd></dl>'
        '<dl class="pairs pairs--justified pairs--price"><dt>价格</dt><dd> 1 紫水晶 </dd></dl>'
        '</div>'
        '<a href="/tool-shop/18/purchase" class="button button--purchase">'
        '<i class="fa"><svg></svg></i><span class="button-text"> 兑换 </span></a>'
    )
    SOLD_OUT_HTML = (
        '<meta property="og:title" content="兴趣小组创建卡">'
        '<dl class="pairs pairs--justified pairs--price"><dt>价格</dt><dd> 待定 </dd></dl>'
        '<span class="label">已售罄</span>'
    )

    def test_price_and_name_parsed_from_detail_page(self):
        cli = _FakeClient(routes={"/tool-shop/18/": (200, self.DETAIL_HTML)})
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 18, confirm=False)
        self.assertEqual(r["item"], "紫晶顶贴卡")
        self.assertEqual(r["price"], 1.0)
        self.assertEqual(r["currency"], "紫水晶")
        self.assertTrue(r["available"])
        self.assertIn("未确认", r["message"])
        self.assertEqual(cli.post_calls, [])

    def test_sold_out_item_refuses_before_purchase_page(self):
        cli = _FakeClient(routes={"/tool-shop/6/": (200, self.SOLD_OUT_HTML)})
        r = ma.do_buy_item(cli, copy.deepcopy(ma.DEFAULT_CONFIG), 6, confirm=True)
        self.assertFalse(r["ok"])
        self.assertFalse(r["available"])
        self.assertIn("已售罄", r["message"])
        self.assertEqual(cli.post_calls, [])
        self.assertEqual(cli.get_calls, ["/tool-shop/6/"])


if __name__ == "__main__":
    unittest.main()
