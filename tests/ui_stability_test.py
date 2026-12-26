#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线 UI 稳定性测试（不需要网络，需要 pyte）：

    python3 tests/ui_stability_test.py

1. 小终端（27 行）静置 11 秒多：跨过两个 ui.refresh_seconds 周期，只画一帧，
   不会每 5 秒重画刷屏；紧凑卡片完整落在 27 行里。
2. 24x40 窄终端里连续 180 次快速按键：不崩、不残留 Traceback，退出画面正常。
3. WAF 错误态在 24 行终端里渲染：错误盒和菜单都在屏内。
4. live_refresh=3s、refresh_seconds=1s：7 秒内只在到点时重画 2 次，不会每秒乱刷。
"""
import copy
import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import sys
import termios
import time

try:
    import pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BASE = r'''
import copy, json, time, sys
import minebbs_auto as ma

app = object.__new__(ma.App)
app.cfg = copy.deepcopy(ma.DEFAULT_CONFIG)
app.cfg["cookies"] = {"xf_user": "136214%2Cabc"}
app.cfg["ui"]["refresh_seconds"] = 5
app.cfg["ui"]["live_refresh_seconds"] = 60
app.snap = {
    "username": "忧渊(老婆控)", "signed": True, "signed_count": 349,
    "sign_count": 7, "month_reward": 350.0, "wallet": 196.92,
}
app.bank = {"deposit": 4967.0, "rate": 0.05, "last_interest": "2026/12/26， 11:44"}
app.profile = {"online": "2 日 6 时 34 分 32 秒", "joined": "2024/09/23",
               "messages": "65", "resources": "12", "likes": "7"}
app.state = {}
app.err = __ERR__
app.last_live = time.time()
app.bootstrap = lambda: None
ma.daemon_status = lambda: {"running": False, "pid": 0, "next_scan": None, "next_daily": None}
ma.load_history = lambda n=1: []
__EXTRA__
app.loop()
'''


def driver(err="None", extra=""):
    return BASE.replace("__ERR__", err).replace("__EXTRA__", extra)


def run_pty(code, rows, cols, timeout=25):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    p = subprocess.Popen([sys.executable, "-c", code], stdin=slave, stdout=slave,
                         stderr=slave, cwd=ROOT, env=env, close_fds=True)
    os.close(slave)
    data = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            data += chunk
        elif p.poll() is not None:
            # 稍等把管道读空
            try:
                while select.select([master], [], [], 0.05)[0]:
                    chunk = os.read(master, 65536)
                    if not chunk:
                        break
                    data += chunk
            except OSError:
                pass
            break
    if p.poll() is None:
        p.kill()
    try:
        os.close(master)
    except OSError:
        pass
    rc = p.wait()
    return data.decode("utf-8", "replace"), rc


def screen_from(raw, rows, cols):
    scr = pyte.Screen(cols, rows)
    pyte.Stream(scr).feed(raw)
    return "\n".join(x.rstrip() for x in scr.display)


def main():
    failures = []

    # 1) 静置 11.5 秒：只画一帧，不刷屏
    raw, rc = run_pty(driver(extra='''
def slow_key(timeout=None):
    time.sleep(11.5)
    raise KeyboardInterrupt
ma.read_key = slow_key
'''), 27, 44)
    frames = raw.split("\033[3J\033[2J\033[H")
    frame1 = frames[1] if len(frames) > 1 else raw
    clean_before_bye = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw.split("下次见")[0])
    title_count = clean_before_bye.count("MineBBS 金粒管家")
    clears = raw.count("\033[3J\033[2J\033[H")
    print("[1] 27x44 静置 11.5s：rc=%s 主标题出现 %d 次，清屏 %d 次，退出码=%d"
          % (rc, title_count, clears, rc))
    scr = screen_from(frame1, 27, 44)
    if rc != 0:
        failures.append("静置场景退出码 %s" % rc)
    if title_count != 1:
        failures.append("静置期间主面板重画了 %d 次（应为 1）" % title_count)
    if clears > 2:
        failures.append("清屏次数过多：%d" % clears)
    for needle in ("今日状态", "01  一键执行", "09  退出", "q 退出", "钱包 196.92", "银行 4,967.00"):
        if needle not in scr:
            failures.append("27 行屏幕缺少：%s" % needle)
    if "Traceback" in raw:
        failures.append("静置场景出现 Traceback")

    # 2) 24x40 连续 180 次快速按键
    keys = ["down", "up", "k", "j", "x", "r"] * 30 + ["q"]
    hammer = '''
KEYS = %r
def fast_key(timeout=None):
    return KEYS.pop(0) if KEYS else "q"
ma.read_key = fast_key
''' % keys
    raw, rc = run_pty(driver(extra=hammer), 24, 40, timeout=20)
    scr = screen_from(raw, 24, 40)
    print("[2] 24x40 快速按键 %d 次：rc=%s，退出画面=%s，Traceback=%s"
          % (len(keys), rc, "下次见" in scr, "Traceback" in raw))
    if rc != 0:
        failures.append("快速按键场景退出码 %s" % rc)
    if "Traceback" in raw:
        failures.append("快速按键场景出现 Traceback")
    if "下次见" not in scr and "下次见" not in raw:
        failures.append("快速按键后没走到退出画面")

    # 3) WAF 错误态在 24 行终端
    raw, rc = run_pty(driver(err='"waf"', extra='''
def fast_quit(timeout=None):
    return "q"
ma.read_key = fast_quit
'''), 24, 40, timeout=10)
    scr = screen_from(raw, 24, 40)
    print("[3] 24x40 WAF 错误态：rc=%s，有安全盾提示=%s" % (rc, "安全盾" in raw))
    if rc != 0:
        failures.append("WAF 场景退出码 %s" % rc)
    if "安全盾" not in raw and "安全盾" not in scr:
        failures.append("WAF 错误态没有提示")
    # 取退出前的错误画面
    frames = raw.split("\033[3J\033[2J\033[H")
    before = frames[1] if len(frames) > 1 else raw
    scr2 = screen_from(before, 24, 40)
    if "09  退出" not in scr2:
        failures.append("WAF 错误态下菜单不完整")

    # 4) 自动刷新节奏：live=3s，refresh=1s，7.2 秒内应只刷新 2 次
    raw, rc = run_pty(driver(extra="""
app.cfg["ui"]["live_refresh_seconds"] = 3
app.cfg["ui"]["refresh_seconds"] = 1
STATS = {"n": 0}
def rq():
    STATS["n"] += 1
    app.last_live = time.time()
    app.snap["wallet"] = app.snap.get("wallet", 0) + 1
app.refresh_quietly = rq
START = time.time()
def tick(timeout=None):
    if time.time() - START > 7.2:
        sys.stderr.write("RQCOUNT=%d\\n" % STATS["n"])
        raise KeyboardInterrupt
    time.sleep(0.1)
    return None
ma.read_key = tick
"""), 27, 44, timeout=15)
    clean_all = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", raw.split("下次见")[0])
    titles = clean_all.count("MineBBS 金粒管家")
    m = re.search(r"RQCOUNT=(\d+)", raw)
    rq_n = int(m.group(1)) if m else -1
    print("[4] 自动刷新节奏 live=3s refresh=1s：rc=%s 重画 %d 次，刷新 %d 次"
          % (rc, titles, rq_n))
    if rc != 0:
        failures.append("自动刷新场景退出码 %s" % rc)
    if not (2 <= titles <= 3):
        failures.append("自动刷新重画次数异常：%d（应 2~3）" % titles)
    if rq_n != 2:
        failures.append("自动刷新次数异常：%s（应 2）" % rq_n)
    if raw.count("\033[3J\033[2J\033[H") != titles + 1:
        failures.append("每次刷新应该恰好清屏一次")

    if failures:
        print("✗ 稳定性测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ UI 稳定性测试全部通过")


if __name__ == "__main__":
    main()
