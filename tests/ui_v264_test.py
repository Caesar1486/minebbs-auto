#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.4 账户中心真实 PTY 交互与界面回归测试（需要 pyte）。

覆盖：
1. 不经 mock，往真实 PTY 发方向键字节：CSI、SS3、带参数 CSI、慢速 ESC 序列、
   PgUp/PgDn 切页，验证能稳定在 总览→账本→VIP→社区 之间切换并退出；
2. 商店页使用含头像链接的真实结构夹具：显示商品名、售罄状态；
3. VIP 多套餐页：列出所有套餐、↑↓ 切换套餐并保存偏好；
4. 售罄商品按 b 输入 ID：界面直接拦截，不调用购买函数。

运行：python3 tests/ui_v264_test.py
"""
import json
import os
import pty
import re
import select
import subprocess
import sys
import termios
import fcntl
import struct
import time

try:
    import pyte
    _ = pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from ui_stability_test import run_pty, screen_from  # noqa: E402
from ui_account_center_test import BASE, build_code  # noqa: E402
from test_v264 import SHOP_AVATAR_HTML, multi_vip_html  # noqa: E402


def run_scripted(code, steps, rows=36, cols=52, timeout=25):
    """启动 pty 子进程，等输出出现 needle 后发送 payload，按顺序走真实按键流。

    steps: [(needle, payload), ...]
    payload 可以是 bytes，也可以是 [bytes, 0.12, bytes, ...] 表示分段发送。
    返回 (解码后的完整输出, 退出码, 已完成的步数)。
    """
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    p = subprocess.Popen([sys.executable, "-c", code], stdin=slave, stdout=slave,
                         stderr=slave, cwd=ROOT, env=env, close_fds=True)
    os.close(slave)
    data = b""
    plain_pos = 0
    idx = 0
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            r, _, _ = select.select([master], [], [], 0.15)
            if r:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                data += chunk
                # 界面用了渐变转义序列，字符之间可能夹着 ANSI；匹配前先剥掉
                plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "",
                               data.decode("utf-8", "replace"))
                while idx < len(steps):
                    needle = steps[idx][0]
                    if needle not in plain[plain_pos:]:
                        break
                    payload = steps[idx][1]
                    seq = payload if isinstance(payload, list) else [payload]
                    for item in seq:
                        if isinstance(item, (int, float)):
                            time.sleep(item)
                        else:
                            os.write(master, item)
                    idx += 1
                    plain_pos = len(plain)
                if idx >= len(steps) and p.poll() is not None:
                    break
            elif p.poll() is not None:
                # 把剩余输出读干净
                while select.select([master], [], [], 0.05)[0]:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    data += chunk
                break
    finally:
        if p.poll() is None:
            p.kill()
        try:
            os.close(master)
        except OSError:
            pass
        rc = p.wait()
    return data.decode("utf-8", "replace"), rc, idx


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) 真实 PTY 方向键交互
    arrow_code = BASE + "\napp.action_overview()\nprint('ACCOUNT_DONE')\n"
    steps = [
        ("账户中心", b"\x1b[C"),                 # right → 账本
        ("汇总", [b"\x1b", 0.10, b"[", 0.10, b"C"]),  # 慢速 CSI right → VIP
        ("VIP 会员", b"\x1bOD"),                 # SS3 left → 账本
        ("汇总", b"\x1b[1;5C"),                  # 带修饰参数 right → VIP
        ("VIP 会员", b"\x1b[6~"),                # PgDn → 社区
        ("提醒（最近", b"\x1b[5~"),              # PgUp → VIP
        ("VIP 会员", b"q"),                      # 退出
    ]
    raw, rc, done = run_scripted(arrow_code, steps, rows=36, cols=50, timeout=25)
    check(rc == 0, "真实方向键交互退出码 %s" % rc)
    check(done == len(steps), "真实方向键交互只完成 %d/%d 步" % (done, len(steps)))
    check("Traceback" not in raw, "真实方向键交互出现 Traceback")
    check("ACCOUNT_DONE" in raw, "真实方向键交互没正常退出到 ACCOUNT_DONE")
    print("[1] 真实 PTY 方向键交互：%d/%d 步，rc=%s" % (done, len(steps), rc))

    # 2) 商店页真实结构：名称 + 售罄显示
    shop_code = build_code(["6", "q"], extra="""
ROUTES["/tool-shop/"] = (200, %r)
""" % SHOP_AVATAR_HTML)
    raw, rc = run_pty(shop_code, 36, 62, timeout=15)
    scr = screen_from(raw, 36, 62)
    check(rc == 0, "商店页退出码 %s" % rc)
    check("Traceback" not in raw, "商店页出现 Traceback")
    for needle in ("紫晶顶贴卡", "1.00 紫水晶", "金粒顶贴卡", "100.00 金粒",
                   "兴趣小组创建卡", "已售罄", "售罄/下架不能买"):
        check(needle in scr, "商店页屏幕缺少：%s" % needle)
    print("[2] 商店页名称与售罄显示：rc=%s" % rc)

    # 3) VIP 多套餐页 + ↑↓ 选套餐
    vip_code = build_code(["3", "down", "q"], extra="""
ROUTES["/account/upgrades"] = (200, %r)
""" % multi_vip_html(int(time.time()) + 2 * 86400))
    raw, rc = run_pty(vip_code, 38, 60, timeout=15)
    scr = screen_from(raw, 38, 60)
    check(rc == 0, "VIP 多套餐页退出码 %s" % rc)
    check("Traceback" not in raw, "VIP 多套餐页出现 Traceback")
    for needle in ("可选套餐（3 个", "兑换月度会员", "季度会员", "年度会员",
                   "2,800.00 金粒 / 季", "9,800.00 金粒 / 年",
                   "↑↓ 换套餐", "已选套餐：季度会员"):
        check(needle in scr, "VIP 多套餐页屏幕缺少：%s" % needle)
    m = re.search(r"STATS=(\{.*?\})", raw)
    stats = json.loads(m.group(1)) if m else {}
    check(stats.get("saved") == 1, "↑↓ 换套餐应保存配置 1 次，实际 %s" % stats.get("saved"))
    print("[3] VIP 多套餐与 ↑↓ 切换：saved=%s rc=%s" % (stats.get("saved"), rc))

    # 4) 售罄商品 b 键拦截
    guard_code = build_code(["6", "b", "q"], answers=["6"], extra="""
ROUTES["/tool-shop/"] = (200, %r)
""" % SHOP_AVATAR_HTML)
    raw, rc = run_pty(guard_code, 36, 62, timeout=15)
    scr = screen_from(raw, 36, 62)
    m = re.search(r"STATS=(\{.*?\})", raw)
    stats = json.loads(m.group(1)) if m else {}
    check(rc == 0, "售罄拦截退出码 %s" % rc)
    check("Traceback" not in raw, "售罄拦截出现 Traceback")
    check("不能购买" in scr and "已售罄" in scr, "售罄拦截没显示提示")
    check(stats.get("buy") == [], "售罄商品不应调用 do_buy_item，实际 %s" % stats.get("buy"))
    print("[4] 售罄商品购买拦截：buy=%s rc=%s" % (stats.get("buy"), rc))

    if failures:
        print("✗ v2.6.4 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.4 UI 测试全部通过")


if __name__ == "__main__":
    main()
