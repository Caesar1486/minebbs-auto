#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.6 账户中心商店页真实 PTY 测试（需要 pyte）。

覆盖：
1. 商店页显示购物车件数与金额（付款台有商品时）；
2. 在面板按 b 输入 17，走完整的「加购 → 付款台 purchase → 扣款 → 到背包」
   流程，屏幕显示「已到背包」，背包区出现「金粒顶贴卡 x1」。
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
from test_v266 import CHECKOUT_FILLED  # noqa: E402


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) 商店页显示购物车件数和金额
    code1 = build_code(["6", "q"], extra="""
ROUTES["/tool-shop/checkout"] = (200, %r)
""" % CHECKOUT_FILLED)
    raw1, rc1 = run_pty(code1, 40, 64, timeout=15)
    scr1 = screen_from(raw1, 40, 64)
    check(rc1 == 0, "商店购物车页退出码 %s" % rc1)
    check("Traceback" not in raw1, "商店购物车页出现 Traceback")
    check("购物车：1 件" in scr1, "商店页缺少购物车件数")
    check("500.00 金粒" in scr1, "商店页缺少购物车金额")
    print("[1] 商店页购物车显示：rc=%s" % rc1)

    # 2) 面板内真实购买闭环：b → 17 → 加购 → 结算 → 背包刷新
    code2 = build_code(["6", "b", "q"], answers=["17"], extra="""
import sys as _sys
_sys.path.insert(0, "tests")
from test_v266 import SimShopClient
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real_266", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ma.human_pause = lambda *a, **k: None
_cli = SimShopClient(wallet=500)
_buy_posts = []
_orig_post = _cli.post
def _post(path, data=None, headers=None):
    keys = [k for k, v in data] if isinstance(data, list) else list((data or {}).keys())
    _buy_posts.append([path, keys])
    return _orig_post(path, data, headers)
_cli.post = _post
app.client = _cli
app._pause = lambda: None
ma.ask_yn = lambda prompt, default=True: True
import atexit as _atexit
_atexit.register(lambda: print("BUY_POSTS=" + json.dumps(_buy_posts, ensure_ascii=False)))
""")
    raw2, rc2 = run_pty(code2, 40, 64, timeout=20)
    scr2 = screen_from(raw2, 40, 64)
    check(rc2 == 0, "面板购买闭环退出码 %s" % rc2)
    check("Traceback" not in raw2, "面板购买闭环出现 Traceback")
    check("已到背包" in scr2, "面板购买闭环屏幕缺少到货提示")
    check("金粒顶贴卡 x1" in scr2, "面板购买后背包未显示 金粒顶贴卡 x1")
    line = next((ln for ln in raw2.splitlines() if ln.startswith("BUY_POSTS=")), "")
    posts = json.loads(line[len("BUY_POSTS="):]) if line else []
    check([p[0] for p in posts] == ["/tool-shop/17/purchase", "/tool-shop/checkout/update"],
          "面板购买提交顺序不对：%s" % posts)
    check(any("purchase" in p[1] for p in posts), "面板购买没有提交付款台 purchase")
    print("[2] 面板真实购买闭环：posts=%s rc=%s" % (posts, rc2))

    if failures:
        print("✗ v2.6.6 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.6 UI 测试全部通过")


if __name__ == "__main__":
    main()
