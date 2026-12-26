#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.9 账户中心商店库存预检 PTY 测试（需要 pyte）。

覆盖：商品详情页库存 1 / 5 时，商店页按 b 输入 17x2，在确认前被
「库存不足：当前可买 1 件，想买 2 件」拦下，不弹确认框、不发请求。

运行：python3 tests/ui_v269_test.py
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
from test_v265 import DETAIL_17  # noqa: E402

DETAIL_STOCK = DETAIL_17.replace("<dd> 不限 </dd>", "<dd> 1 / 5 </dd>").replace(
    "<dt>金粒</dt><dd>50</dd>", "<dt>金粒</dt><dd>500</dd>")


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    code = build_code(["6", "b", "q"], answers=["17x2"], extra="""
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real_269", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ma.human_pause = lambda *a, **k: None
ROUTES["/tool-shop/17/"] = (200, %r)
_asked = []
def _ask_stock(prompt, default=True):
    _asked.append(str(prompt))
    return False
ma.ask_yn = _ask_stock
app._pause = lambda: None
import atexit as _atexit
_atexit.register(lambda: print("STOCK_ASKED=" + json.dumps(_asked, ensure_ascii=False)))
""" % DETAIL_STOCK)
    raw, rc = run_pty(code, 40, 64, timeout=15)
    scr = screen_from(raw, 40, 64)
    check(rc == 0, "库存预检退出码 %s" % rc)
    check("Traceback" not in raw, "库存预检出现 Traceback")
    check("库存不足：当前可买 1 件，想买 2 件" in scr, "屏幕缺少库存不足提示")
    line = next((ln for ln in raw.splitlines() if ln.startswith("STOCK_ASKED=")), "")
    asked = json.loads(line[len("STOCK_ASKED="):]) if line else []
    check(asked == [], "库存不足时不应弹出确认框：%s" % asked)
    print("[1] 商店库存不足预检：asked=%s rc=%s" % (asked, rc))

    if failures:
        print("✗ v2.6.9 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.9 UI 测试全部通过")


if __name__ == "__main__":
    main()