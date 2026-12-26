#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
交互面板的“抓屏”测试（可选，需要 pyte）。

    python3 tests/ui_pty_test.py

用伪终端起一遍 minebbs_auto.py，把主菜单 / 账户概览 / 全自动守护 / 更新 Cookie /
偏好设置 几个界面抓下来打印，顺便检查有没有那一行把盒子撑破。

要联网（会真的去拉一次首页和银行页）。没装 pyte 会直接退出。
"""
import fcntl
import os
import pty
import select
import struct
import sys
import termios
import time

try:
    import pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLS, ROWS = 44, 42

failures = []


def check_box(dump_text, tag):
    """盒子里每一行都得是等宽的（没折行）。"""
    for ln in dump_text.splitlines():
        if ln.startswith("  │") and ln.rstrip().endswith("│"):
            if len(ln.rstrip()) > COLS:
                failures.append((tag, ln.rstrip()))
        if ln.startswith("  ╭") or ln.startswith("  ╰"):
            if len(ln.rstrip()) > COLS:
                failures.append((tag, ln.rstrip()))


class Term:
    def __init__(self):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(APP_DIR)
            os.execvp(sys.executable, [sys.executable, "minebbs_auto.py"])
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        self.screen = pyte.Screen(COLS, ROWS)
        self.stream = pyte.Stream(self.screen)

    def pump(self, secs):
        t0 = time.time()
        while time.time() - t0 < secs:
            r, _, _ = select.select([self.fd], [], [], 0.2)
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    break
                if not data:
                    break
                self.stream.feed(data.decode("utf-8", "ignore"))

    def send(self, s):
        os.write(self.fd, s.encode("utf-8"))

    def dump(self, tag=""):
        text = "\n".join(x.rstrip() for x in self.screen.display)
        print("=" * 20, tag, "=" * 20)
        print(text)
        print("-" * 50)
        check_box(text, tag)
        return text

    def close(self):
        try:
            os.close(self.fd)
        except Exception:
            pass
        try:
            os.waitpid(self.pid, os.WNOHANG)
        except Exception:
            pass


def main():
    t = Term()
    t.pump(7.0)
    t.dump("主菜单")
    for _ in range(3):
        t.send("\x1b[B")
        t.pump(0.4)
    t.dump("移到 04 账户概览")
    t.send("\r")
    t.pump(6.5)
    t.dump("账户概览")
    t.send("\r")
    t.pump(0.8)
    t.send("\x1b[B")
    t.pump(0.4)
    t.send("\r")
    t.pump(2.5)
    t.dump("全自动守护")
    t.send("\r")
    t.pump(0.6)
    t.send("\x1b[B")
    t.pump(0.4)
    t.send("\r")
    t.pump(1.5)
    t.dump("在线挂机")
    t.send("\r")
    t.pump(0.6)
    t.send("\x1b[B")
    t.pump(0.4)
    t.send("\r")
    t.pump(1.5)
    t.dump("更新 Cookie")
    t.send("\x03")          # Ctrl+C 取消输入
    t.pump(0.8)
    t.send("\x1b[B")
    t.pump(0.4)
    t.send("\r")
    t.pump(1.5)
    t.dump("偏好设置")
    t.send("\r")
    t.pump(0.6)
    t.send("\x1b[B")
    t.pump(0.4)
    t.send("\r")
    t.pump(1.0)
    t.dump("退出")
    t.close()
    if failures:
        print("✗ 有 %d 行撑破盒子：" % len(failures))
        for tag, ln in failures[:10]:
            print("  [%s] %s" % (tag, ln))
        sys.exit(1)
    print("✓ 盒子检查通过（没有折行）")


if __name__ == "__main__":
    main()