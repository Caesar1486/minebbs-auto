#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.10 账户中心商店翻页/详情与面板手动历史 PTY 测试（需要 pyte）。

覆盖：
1. 12 个商品：第 1 页显示 1-10，按 n 翻到 2/2 页显示 11-12，按 p 回到 1/2 页；
2. 按 v 输入 17 查看商品详情：价格、库存 1 / 5、用户组、限购、钱包、状态；
   再按 v 留空关闭详情；
3. 面板按 b 输入 17x2 完成购买后，history.jsonl 写入 shop_buy 手动记录。

运行：python3 tests/ui_v2610_test.py
"""
import json
import os
import sys

try:
    import pyte
    _ = pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ui_stability_test import run_pty, screen_from  # noqa: E402
from ui_account_center_test import build_code  # noqa: E402
from test_v265 import DETAIL_17_RICH  # noqa: E402


def many_shop_html(n=12):
    """生成 n 个可购买商品的工具商店列表夹具。"""
    return "".join(
        '<div class="itemList-item structItem"><div class="structItem-title">'
        '<a href="/tool-shop/%d/" data-tp-primary="on">分页商品%02d</a> '
        '<span class="label"><a href="/tool-shop/%d/purchase">100 金粒</a></span>'
        '</div><dl><dt>库存</dt><dd>5</dd></dl></div>' % (i, i, i)
        for i in range(1, n + 1))


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) n 翻到第 2 页：显示 11-12，不显示第 1 页商品
    code_next = build_code(["6", "n", "q"], extra='ROUTES["/tool-shop/"] = (200, %r)\n' % many_shop_html(12))
    raw, rc = run_pty(code_next, 38, 64, timeout=15)
    scr = screen_from(raw, 38, 64)
    check(rc == 0, "n 翻页退出码 %s" % rc)
    check("Traceback" not in raw, "n 翻页出现 Traceback")
    for needle in ("在售商品（2/2 页）", "第 11-12 个 / 共 12 个", "分页商品11", "分页商品12"):
        check(needle in scr, "n 翻页屏幕缺少：%s" % needle)
    check("分页商品01" not in scr, "n 翻页后仍显示第 1 页商品")
    print("[1] n 翻到第 2/2 页：rc=%s" % rc)

    # 2) p 翻回第 1 页：显示 1-10，不显示第 2 页商品
    code_prev = build_code(["6", "n", "p", "q"], extra='ROUTES["/tool-shop/"] = (200, %r)\n' % many_shop_html(12))
    raw2, rc2 = run_pty(code_prev, 38, 64, timeout=15)
    scr2 = screen_from(raw2, 38, 64)
    check(rc2 == 0, "p 翻页退出码 %s" % rc2)
    check("Traceback" not in raw2, "p 翻页出现 Traceback")
    for needle in ("在售商品（1/2 页）", "第 1-10 个 / 共 12 个", "分页商品01", "分页商品10"):
        check(needle in scr2, "p 翻页屏幕缺少：%s" % needle)
    check("分页商品11" not in scr2, "p 翻页后仍显示第 2 页商品")
    print("[2] p 翻回第 1/2 页：rc=%s" % rc2)

    # 3) v 查看商品详情：只读预检，显示完整字段；再按 v 留空关闭
    detail_stock = DETAIL_17_RICH.replace("<dd> 不限 </dd>", "<dd> 1 / 5 </dd>")
    code_detail = build_code(["6", "v", "q"], answers=["17"], extra="""
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real_2610", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ma.human_pause = lambda *a, **k: None
ROUTES["/tool-shop/17/"] = (200, %r)
app._pause = lambda: None
""" % detail_stock)
    raw3, rc3 = run_pty(code_detail, 42, 64, timeout=15)
    scr3 = screen_from(raw3, 42, 64)
    check(rc3 == 0, "商品详情退出码 %s" % rc3)
    check("Traceback" not in raw3, "商品详情出现 Traceback")
    for needle in ("商品详情 #17", "金粒顶贴卡", "100.00 金粒",
                   "库存：1 / 5（最多可买 1 件）", "用户组：服务器宣传权限组",
                   "限购：每 1 天最多购买 1 次", "钱包：金粒 500.00 · 钻石 0.00 · 紫水晶 15.00",
                   "状态：可购买"):
        check(needle in scr3, "商品详情屏幕缺少：%s" % needle)
    print("[3] v 查看商品详情：rc=%s" % rc3)

    # 4) 再按 v 留空关闭详情
    code_close = build_code(["6", "v", "v", "q"], answers=["17", ""], extra="""
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real_2610b", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ma.human_pause = lambda *a, **k: None
ROUTES["/tool-shop/17/"] = (200, %r)
app._pause = lambda: None
""" % detail_stock)
    raw4, rc4 = run_pty(code_close, 42, 64, timeout=15)
    scr4 = screen_from(raw4, 42, 64)
    check(rc4 == 0, "关闭商品详情退出码 %s" % rc4)
    check("Traceback" not in raw4, "关闭商品详情出现 Traceback")
    check("已关闭商品详情" in scr4, "关闭商品详情后缺少提示")
    check("商品详情 #17" not in scr4, "留空后详情框仍然显示")
    print("[4] 留空关闭商品详情：rc=%s" % rc4)

    # 5) 面板购买 17x2 后写入手动历史
    code_buy = build_code(["6", "b", "q"], answers=["17x2"], extra="""
import tempfile as _tempfile
_hist_dir = _tempfile.mkdtemp(prefix="mb-hist-2610-")
ma.HISTORY_PATH = _hist_dir + "/history.jsonl"
def _buy(client, cfg, item_id, confirm=False, quantity=1):
    return {"ok": True, "item": "金粒顶贴卡", "price": 100.0, "cost": 100.0 * quantity,
            "currency": "金粒", "quantity": quantity, "message": "购买成功"}
ma.do_buy_item = _buy
ma.ask_yn = lambda prompt, default=True: True
app._pause = lambda: None
def _read_hist():
    try:
        with open(ma.HISTORY_PATH, encoding="utf-8") as _f:
            return [json.loads(_x) for _x in _f if _x.strip()]
    except Exception:
        return []
import atexit as _atexit
_atexit.register(lambda: print("PANEL_HIST=" + json.dumps(_read_hist(), ensure_ascii=False)))
""")
    raw5, rc5 = run_pty(code_buy, 42, 64, timeout=15)
    check(rc5 == 0, "面板购买历史退出码 %s" % rc5)
    check("Traceback" not in raw5, "面板购买历史出现 Traceback")
    line = next((ln for ln in raw5.splitlines() if ln.startswith("PANEL_HIST=")), "")
    recs = json.loads(line[len("PANEL_HIST="):]) if line else []
    check(bool(recs), "面板购买后没有历史记录")
    if recs:
        last = recs[-1]
        check(last.get("kind") == "manual" and last.get("action") == "shop_buy",
              "面板购买历史类型不对：%s" % last)
        check(last.get("ok") is True and last.get("quantity") == 2 and last.get("cost") == 200.0,
              "面板购买历史字段不对：%s" % last)
        check("金粒顶贴卡 × 2" in str(last.get("summary") or ""),
              "面板购买摘要不对：%s" % last.get("summary"))
    print("[5] 面板购买写手动历史：records=%d rc=%s" % (len(recs), rc5))

    if failures:
        print("✗ v2.6.10 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.10 UI 测试全部通过")


if __name__ == "__main__":
    main()
