#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.5 账户中心 VIP 页真实 PTY 测试（需要 pyte）。

覆盖会员有效期内页面只渲染已购月度时的界面：
1. 自动补齐官方公告三档套餐（月度 / 半年 / 年度），标注公告参考价、到期后可选；
2. ↑↓ 可以选中半年套餐并保存 vip.preferred_plan；
3. 有效期内按 n 不询问、不调用 do_vip_renew，只提示到期后才可兑换。

运行：python3 tests/ui_v265_test.py
"""
import json
import os
import re
import sys
import time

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
from test_v265 import ACTIVE_ONLY, DETAIL_17, DETAIL_17_RICH  # noqa: E402
from test_v264 import SHOP_AVATAR_HTML  # noqa: E402


def active_only_html():
    ts = int(time.time()) + 2 * 86400
    return re.sub(r'data-timestamp="\d+"',
                  'data-timestamp="%d"' % ts, ACTIVE_ONLY)


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    html = active_only_html()

    # 1) 补齐三档 + ↓ 选中半年并保存偏好
    code = build_code(["3", "down", "q"], extra="""
ROUTES["/account/upgrades"] = (200, %r)
SAVED_PLANS = []
def _save_cfg(cfg):
    STATS["saved"] += 1
    SAVED_PLANS.append((cfg.get("vip") or {}).get("preferred_plan"))
    STATS["preferred"] = SAVED_PLANS[-1]
ma.save_config = _save_cfg
""" % html)
    raw, rc = run_pty(code, 40, 64, timeout=15)
    scr = screen_from(raw, 40, 64)
    check(rc == 0, "VIP 目录页退出码 %s" % rc)
    check("Traceback" not in raw, "VIP 目录页出现 Traceback")
    for needle in ("可选套餐（3 个", "兑换月度会员", "兑换半年会员", "兑换年度会员",
                   "5,000.00 金粒 / 半年", "10,000.00 金粒 / 年",
                   "公告价", "提示 该档为官方公告参考价", "到期后以兑换页实际价格",
                   "已选套餐：兑换半年会员", "↑↓ 换套餐"):
        check(needle in scr, "VIP 目录页屏幕缺少：%s" % needle)
    m = re.search(r"STATS=(\{.*?\})", raw)
    stats = json.loads(m.group(1)) if m else {}
    check(stats.get("saved") == 1, "选半年套餐应保存配置 1 次，实际 %s" % stats.get("saved"))
    check(stats.get("preferred") == "兑换半年会员",
          "preferred_plan 应为兑换半年会员，实际 %r" % stats.get("preferred"))
    print("[1] VIP 三档补齐与切换：saved=%s preferred=%s rc=%s" % (
        stats.get("saved"), stats.get("preferred"), rc))

    # 2) 有效期内按 n：不询问、不调用 do_vip_renew
    code2 = build_code(["3", "down", "n", "q"], extra="""
ROUTES["/account/upgrades"] = (200, %r)
STATS["renew_calls"] = 0
def _rec_call(*a, **k):
    STATS["renew_calls"] += 1
    return {"renewed": False}
def _rec_ask(*a, **k):
    STATS["renew_calls"] += 1
    return False
ma.do_vip_renew = _rec_call
ma.ask_yn = _rec_ask
""" % html)
    raw2, rc2 = run_pty(code2, 40, 64, timeout=15)
    scr2 = screen_from(raw2, 40, 64)
    check(rc2 == 0, "VIP 有效期内 n 退出码 %s" % rc2)
    check("Traceback" not in raw2, "VIP 有效期内 n 出现 Traceback")
    check("有效期内无购买入口" in scr2, "VIP 有效期内 n 没有阻止提示")
    check("到期后才可兑换" in scr2, "VIP 有效期内 n 提示缺少到期后才可兑换")
    m2 = re.search(r"STATS=(\{.*?\})", raw2)
    stats2 = json.loads(m2.group(1)) if m2 else {}
    check(stats2.get("renew_calls") == 0,
          "有效期内 n 不应调用 do_vip_renew/询问，实际 %s" % stats2.get("renew_calls"))
    print("[2] 有效期内 n 拦截：renew_calls=%s rc=%s" % (stats2.get("renew_calls"), rc2))

    # 3) 商店余额不足：按 b 输入 ID 后直接提示余额不足，不弹确认、不提交
    code3 = build_code(["6", "b", "q"], answers=["17"], extra="""
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ROUTES["/tool-shop/"] = (200, %r)
ROUTES["/tool-shop/17/"] = (200, %r)
STATS["asked"] = 0
def _ask3(*a, **k):
    STATS["asked"] += 1
    return False
ma.ask_yn = _ask3
""" % (SHOP_AVATAR_HTML, DETAIL_17))
    raw3, rc3 = run_pty(code3, 40, 72, timeout=15)
    scr3 = screen_from(raw3, 40, 72)
    check(rc3 == 0, "商店余额不足 UI 退出码 %s" % rc3)
    check("Traceback" not in raw3, "商店余额不足 UI 出现 Traceback")
    check("余额不足：需要 100.00 金粒，当前只有 50.00 金粒" in scr3,
          "商店余额不足 UI 没有显示差额提示")
    m3 = re.search(r"STATS=(\{.*?\})", raw3)
    stats3 = json.loads(m3.group(1)) if m3 else {}
    check(stats3.get("asked") == 0, "余额不足时不应弹购买确认，实际 %s" % stats3.get("asked"))
    print("[3] 商店余额不足前置拦截：asked=%s rc=%s" % (stats3.get("asked"), rc3))

    # 4) 余额足够但道具限权限组：确认提示里带权限警告，取消后不提交
    code4 = build_code(["6", "b", "q"], answers=["17"], extra="""
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("ma_real", ma.__file__)
_ma_real = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_ma_real)
ma.do_buy_item = _ma_real.do_buy_item
ROUTES["/tool-shop/"] = (200, %r)
ROUTES["/tool-shop/17/"] = (200, %r)
_orig_buy = ma.do_buy_item
def _wrap_buy(client, cfg, sid, confirm=False, quantity=1):
    if confirm:
        STATS["confirmed"] = STATS.get("confirmed", 0) + 1
    return _orig_buy(client, cfg, sid, confirm=confirm, quantity=quantity)
ma.do_buy_item = _wrap_buy
STATS["confirmed"] = 0
def _ask4(prompt, default=True):
    STATS["prompt"] = prompt
    print("ASK: " + prompt)
    return False
ma.ask_yn = _ask4
""" % (SHOP_AVATAR_HTML, DETAIL_17_RICH))
    raw4, rc4 = run_pty(code4, 40, 72, timeout=15)
    scr4 = screen_from(raw4, 40, 72)
    check(rc4 == 0, "商店权限提示 UI 退出码 %s" % rc4)
    check("Traceback" not in raw4, "商店权限提示 UI 出现 Traceback")
    check("仅限「服务器宣传权限组」购买" in scr4, "确认提示屏幕缺少权限组警告")
    m4 = re.search(r"STATS=(\{.*?\})", raw4)
    stats4 = json.loads(m4.group(1)) if m4 else {}
    prompt = stats4.get("prompt") or ""
    check("仅限「服务器宣传权限组」购买" in prompt, "确认提示缺少权限组警告：%r" % prompt)
    check(stats4.get("confirmed") == 0, "取消确认后不应调用确认购买，实际 %s" % stats4.get("confirmed"))
    print("[4] 商店权限组警告：confirmed=%s rc=%s" % (stats4.get("confirmed"), rc4))

    if failures:
        print("✗ v2.6.5 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.5 UI 测试全部通过")


if __name__ == "__main__":
    main()
