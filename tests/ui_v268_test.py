#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.8 账户中心商店交互 PTY 测试（需要 pyte）。

覆盖：
1. 商店页按 b 输入 `17x2`，预检与确认按数量 2 计算总价 200.00 金粒，
   结算后背包显示「金粒顶贴卡 x2」，钱包从 500 扣到 300；
2. 商店页按 x，确认后清空购物车，模拟站点删除对应 cart_key 并刷新页面。

运行：python3 tests/ui_v268_test.py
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


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) b → 17x2 → 加购与付款台按 2 件结算 → 背包 x2、余额 300
    code1 = build_code(["6", "b", "q"], answers=["17x2"], extra="""
import sys as _sys
_sys.path.insert(0, "tests")
from test_v266 import SimShopClient
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real_268", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ma.human_pause = lambda *a, **k: None
_cli = SimShopClient(wallet=500)
_prompts = []
_buy_posts = []
_orig_post = _cli.post
def _post(path, data=None, headers=None):
    pairs = list(data or []) if isinstance(data, (list, tuple)) else list((data or {}).items())
    _buy_posts.append([path, dict(pairs).get("quantity[136214-17-0]")])
    return _orig_post(path, data, headers)
_cli.post = _post
def _ask_yn(prompt, default=True):
    _prompts.append(str(prompt))
    return True
ma.ask_yn = _ask_yn
app.client = _cli
app._pause = lambda: None
import atexit as _atexit
_atexit.register(lambda: print("BUY_PROMPTS=" + json.dumps(_prompts, ensure_ascii=False)))
_atexit.register(lambda: print("BUY_POSTS=" + json.dumps(_buy_posts, ensure_ascii=False)))
_atexit.register(lambda: print("FINAL_GOLD=%r FINAL_INV=%r" % (_cli.gold, _cli.inv)))
""")
    raw1, rc1 = run_pty(code1, 42, 64, timeout=20)
    scr1 = screen_from(raw1, 42, 64)
    check(rc1 == 0, "数量购买退出码 %s" % rc1)
    check("Traceback" not in raw1, "数量购买出现 Traceback")
    check("已到背包" in scr1, "数量购买屏幕缺少到货提示")
    check("金粒顶贴卡 x2" in scr1, "数量购买后背包未显示 金粒顶贴卡 x2")
    line = next((ln for ln in raw1.splitlines() if ln.startswith("BUY_PROMPTS=")), "")
    prompts = json.loads(line[len("BUY_PROMPTS="):]) if line else []
    check(bool(prompts), "数量购买没有弹出确认框")
    prompt_txt = prompts[0] if prompts else ""
    check("× 2" in prompt_txt, "确认框未显示数量 × 2：%s" % prompt_txt)
    check("200.00 金粒" in prompt_txt, "确认框未显示总价 200.00 金粒：%s" % prompt_txt)
    line = next((ln for ln in raw1.splitlines() if ln.startswith("BUY_POSTS=")), "")
    posts = json.loads(line[len("BUY_POSTS="):]) if line else []
    check([p[0] for p in posts] == ["/tool-shop/17/purchase", "/tool-shop/checkout/update"],
          "数量购买提交顺序不对：%s" % posts)
    check(len(posts) == 2 and posts[1][1] == "2", "付款台数量字段不是 2：%s" % posts)
    line = next((ln for ln in raw1.splitlines() if ln.startswith("FINAL_GOLD=")), "")
    check("FINAL_GOLD=300.0 FINAL_INV=2" in line, "数量购买后余额/背包数量不对：%s" % line)
    print("[1] 面板按数量购买：posts=%s prompt=%s rc=%s" % (posts, prompt_txt[:60], rc1))

    # 2) x → 确认清空购物车 → 模拟站点删除 cart_key 并刷新
    code2 = build_code(["6", "x", "q"], extra="""
import sys as _sys
_sys.path.insert(0, "tests")
from test_v266 import SimShopClient
_cli = SimShopClient(wallet=500, in_cart=True)
_prompts = []
def _ask_yn(prompt, default=True):
    _prompts.append(str(prompt))
    return True
ma.ask_yn = _ask_yn
app.client = _cli
app._pause = lambda: None
import atexit as _atexit
_atexit.register(lambda: print("CLEAR_PROMPTS=" + json.dumps(_prompts, ensure_ascii=False)))
_atexit.register(lambda: print("CLEAR_DELETED=" + json.dumps(_cli.deleted, ensure_ascii=False)))
_atexit.register(lambda: print("CLEAR_IN_CART=%r" % _cli.in_cart))
""")
    raw2, rc2 = run_pty(code2, 42, 64, timeout=15)
    scr2 = screen_from(raw2, 42, 64)
    check(rc2 == 0, "清空购物车退出码 %s" % rc2)
    check("Traceback" not in raw2, "清空购物车出现 Traceback")
    check("已移出购物车 1 件" in scr2, "清空购物车屏幕缺少结果提示")
    line = next((ln for ln in raw2.splitlines() if ln.startswith("CLEAR_DELETED=")), "")
    deleted = json.loads(line[len("CLEAR_DELETED="):]) if line else []
    check("136214-17-0" in deleted, "清空购物车未提交正确的 cart_key：%s" % deleted)
    check("CLEAR_IN_CART=False" in raw2, "清空购物车后模拟站点仍在购物车中")
    line = next((ln for ln in raw2.splitlines() if ln.startswith("CLEAR_PROMPTS=")), "")
    prompts = json.loads(line[len("CLEAR_PROMPTS="):]) if line else []
    check(bool(prompts) and "清空购物车" in prompts[0], "清空购物车未弹出确认框")
    print("[2] 面板清空购物车：deleted=%s rc=%s" % (deleted, rc2))

    if failures:
        print("✗ v2.6.8 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.8 UI 测试全部通过")


if __name__ == "__main__":
    main()