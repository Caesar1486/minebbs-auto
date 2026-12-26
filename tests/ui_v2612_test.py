#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.12 账户中心交互与速度回归测试，需要 pyte：

    python3 tests/ui_v2612_test.py

1. 社区页 20 个资源可 ↑↓ 逐行选择并自动滚动，末尾资源可见、首项滚出；
2. 排行页数字 + 回车换榜不发首页请求，↑↓ 只滚动排名，m 才翻页查我的排名；
3. 进入账户中心时复用主面板刚拉过的数据，按 r 才强制全量刷新；
4. 页面加载忙时按方向键不出现 ^[[B 回显，按键按顺序被消费；
5. 慢速分段方向键（ESC / [ / B 各隔 0.30 秒）仍识别为 down。
"""
import json
import os
import pty
import fcntl
import re
import select
import struct
import subprocess
import sys
import termios
import time

try:
    import pyte
    _ = pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ui_stability_test import screen_from  # noqa: E402
import ui_account_center_test as ac  # noqa: E402


def run_pty_timed(code, rows, cols, steps, timeout=20):
    """起 PTY 子进程并按步骤等待输出 / 发送字节；返回 (输出文本, 退出码)。"""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    p = subprocess.Popen([sys.executable, "-c", code], stdin=slave, stdout=slave,
                         stderr=slave, cwd=ac.ROOT, env=env, close_fds=True)
    os.close(slave)
    chunks = bytearray()

    def pump(until=None, secs=0.2, limit=None):
        """读输出直到出现 until、等满 secs 或超过总限时 limit。"""
        deadline = time.time() + (limit if limit is not None else secs)
        while time.time() < deadline:
            r, _, _ = select.select([master], [], [], 0.05)
            if r:
                try:
                    b = os.read(master, 65536)
                except OSError:
                    return True
                if not b:
                    return True
                chunks.extend(b)
                if until and until in bytes(chunks):
                    return True
            elif p.poll() is not None:
                try:
                    while True:
                        b = os.read(master, 65536)
                        if not b:
                            break
                        chunks.extend(b)
                except OSError:
                    pass
                return True
        return False

    for st in steps:
        if "wait" in st:
            pump(until=st["wait"].encode(), limit=st.get("timeout", 8))
        if "sleep" in st:
            pump(secs=st["sleep"], limit=st["sleep"])
        if "send" in st:
            os.write(master, st["send"].encode())
    deadline = time.time() + timeout
    while time.time() < deadline and p.poll() is None:
        pump(secs=0.1, limit=0.1)
    try:
        p.wait(timeout=3)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    pump(secs=0.2, limit=0.2)
    os.close(master)
    return bytes(chunks).decode("utf-8", "replace"), p.returncode


def stats_from(raw):
    """从输出里取 STATS 行。"""
    m = re.search(r"STATS=(\{.*?\})", raw)
    return json.loads(m.group(1)) if m else {}


def keys_width(s):
    """按显示宽度计算一行，用来检查小终端下边框不超宽。"""
    import unicodedata
    n = 0
    for ch in s:
        n += 0 if unicodedata.category(ch) in ("Mn", "Me", "Cf") else (
            2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1)
    return n


def keys_server_code(extra="", keys=None):
    """构造使用真实 read_key 的账户中心驱动，并把读到的键记录到 STATS。"""
    parts = [ac.BASE]
    parts.append("KEYS = %r\n" % (list(keys) if keys else []))
    parts.append(extra)
    parts.append('''
_orig_read_key = ma.read_key
def _rec_key(timeout=None):
    k = _orig_read_key(timeout)
    STATS.setdefault("keys", []).append(k)
    return k
ma.read_key = _rec_key
app.action_overview()
''')
    parts.append(ac.TAIL)
    return "".join(parts)


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) 社区 20 个资源：↓ 逐行移动并自动滚动
    extra = r'''
_comm = copy.deepcopy(COMMUNITY)
_comm["resources"] = [{"title": "资源 %02d" % i, "href": "/resources/r%d.1/" % i}
                      for i in range(1, 21)]
ma.fetch_community = lambda cli, cfg: copy.deepcopy(_comm)
'''
    code = ac.build_code(["4"] + ["down"] * 24 + ["q"], extra=extra)
    raw, rc = ac.run_pty(code, 24, 44, timeout=20)
    scr = screen_from(raw, 24, 44)
    check(rc == 0, "社区滚动退出码 %s" % rc)
    check("Traceback" not in raw, "社区滚动出现 Traceback")
    check("资源 20" in scr, "社区滚动后末尾资源不可见")
    check("资源 01" not in scr, "社区滚动后首项仍占屏，未发生滚动")
    check("48;2;250;204;92" in raw, "选中行没有使用金底高亮")
    bad = []
    for ln in scr.splitlines():
        s = ln.rstrip()
        if s and (s.startswith("╭") or s.startswith("│") or s.startswith("╰")):
            bad.append((keys_width(s), s))
    check(all(w <= 44 for w, _ in bad), "社区滚动后框线超宽")
    print("[1] 社区长列表滚动：rc=%s，末尾可见=%s" % (rc, "资源 20" in scr))

    # 2a) 排行数字 + 回车换榜不发首页请求（完整排名走独立缓存）
    raw, rc = ac.run_pty(ac.build_code(["5", "3", "enter", "q"]), 32, 48, timeout=15)
    scr = screen_from(raw, 32, 48)
    st = stats_from(raw)
    check(rc == 0 and "Traceback" not in raw, "排行换榜异常")
    check("发帖榜" in scr, "数字 3 + 回车没换到发帖榜")
    check(st.get("rank") == 1, "换榜应读榜单缓存，实际 fetch_leaderboard %s 次" % st.get("rank"))
    print("[2a] 排行数字 + 回车换榜：rank_calls=%s" % st.get("rank"))

    # 2b) 切到发帖榜后按 m 才翻页查我的排名
    raw, rc = ac.run_pty(ac.build_code(["5", "3", "enter", "m", "q"]), 32, 48, timeout=15)
    scr = screen_from(raw, 32, 48)
    st = stats_from(raw)
    check(rc == 0 and "Traceback" not in raw, "m 查排名异常")
    check(st.get("rank") == 2, "初次加载 + m 应为 2 次查询，实际 %s" % st.get("rank"))
    check("翻了 2 页没找到" in scr, "m 查排名结果没显示")
    print("[2b] m 查我的排名：rank_calls=%s" % st.get("rank"))

    # 3) 复用主面板刚拉过的数据，r 强制刷新
    extra = "import time as _t\napp.last_live = _t.time()\n"
    raw, rc = ac.run_pty(ac.build_code(["r", "q"], extra=extra), 32, 48, timeout=15)
    st = stats_from(raw)
    check(rc == 0 and "Traceback" not in raw, "缓存复用异常")
    check(st.get("home") == 1, "首次进入应复用缓存、r 才刷新（期望 1 次首页，实际 %s）" % st.get("home"))
    print("[3] 总览缓存复用：home_calls=%s（入口 0 + r 1）" % st.get("home"))

    # 4) 加载忙时按方向键：不回显 ^[[B，且按键按顺序进入 read_key
    slow_extra = r'''
import time as _t
def _slow_community(cli, cfg):
    _t.sleep(0.9)
    return copy.deepcopy(COMMUNITY)
ma.fetch_community = _slow_community
'''
    code = keys_server_code(extra=slow_extra)
    steps = [
        {"wait": "账户中心", "timeout": 8},
        {"sleep": 0.05},
        {"send": "4"},
        {"sleep": 0.15},
        {"send": "\x1b[B"},
        {"sleep": 0.05},
        {"send": "\x1b[B"},
        {"sleep": 1.2},
        {"send": "q"},
    ]
    raw, rc = run_pty_timed(code, 32, 48, steps, timeout=15)
    st = stats_from(raw)
    ks = st.get("keys") or []
    check(rc == 0 and "Traceback" not in raw, "忙时按键测试异常")
    check("^[[B" not in raw, "忙时按方向键出现 ^[[B 回显")
    check(ks == ["4", "down", "down", "q"],
          "忙时按下的方向键未按顺序消费：%r" % ks)
    print("[4] 加载忙时按键：keys=%r，无回显" % ks)

    # 5) 慢速分段方向键（0.30 秒一段）仍识别为 down
    code = keys_server_code(extra="app.cfg['ui']['live_refresh_seconds'] = 600\n")
    steps = [
        {"wait": "账户中心", "timeout": 8},
        {"sleep": 0.05},
        {"send": "\x1b"},
        {"sleep": 0.30},
        {"send": "["},
        {"sleep": 0.30},
        {"send": "B"},
        {"sleep": 0.25},
        {"send": "q"},
    ]
    raw, rc = run_pty_timed(code, 32, 48, steps, timeout=15)
    st = stats_from(raw)
    ks = [k for k in (st.get("keys") or []) if k is not None]
    check(rc == 0 and "Traceback" not in raw, "慢速方向键测试异常")
    check(ks == ["down", "q"], "慢速分段方向键应识别为 down、q，实际 %r" % ks)
    print("[5] 慢速分段方向键：keys=%r" % ks)

    if failures:
        print("✗ v2.6.12 UI 交互测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.12 UI 交互测试全部通过")


if __name__ == "__main__":
    main()
