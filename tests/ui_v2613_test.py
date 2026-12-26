#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.13 排行榜交互回归测试，需要 pyte：

    python3 tests/ui_v2613_test.py

1. 排行页列出带序号的全部榜单，当前榜标“当前”；
2. 在排行页按数字只进入待选状态，不会切走分页，也不会立刻换榜；
3. 数字 + 回车按缓存换榜，不发网络请求，回车后待选状态清除；
4. 无效序号只提示，不改变待选状态；无待选时回车仍返回主菜单；
5. ↑↓ 只滚动当前榜排名并清除待选状态，不切走分页、不换榜。
"""
import os
import re
import sys

try:
    import pyte
    _ = pyte
except ImportError:
    print("没装 pyte：pip install pyte")
    sys.exit(0)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ui_stability_test import screen_from  # noqa: E402
import ui_account_center_test as ac  # noqa: E402


TWO_BOARDS = "app.cfg['community']['rank_keys'] = ['brcb', 'most_messages']\n"


def _run(keys, extra="", rows=34, cols=48):
    """运行账户中心并返回 (屏幕文本, 原始输出, 退出码, STATS)。"""
    raw, rc = ac.run_pty(ac.build_code(keys, extra=extra), rows, cols, timeout=15)
    scr = screen_from(raw, rows, cols)
    m = re.search(r"STATS=(\{.*?\})", raw)
    import json
    st = json.loads(m.group(1)) if m else {}
    return scr, raw, rc, st


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) 序号榜单列表
    scr, raw, rc, st = _run(["5", "q"], extra=TWO_BOARDS)
    check(rc == 0 and "Traceback" not in raw, "排行页异常")
    check("1. 金粒榜 (brcb)" in scr, "榜单列表缺少序号 1 金粒榜")
    check("2. 发帖榜 (most_messages)" in scr, "榜单列表缺少序号 2 发帖榜")
    check("当前" in scr, "当前榜未标记“当前”")
    check("数字选榜" in scr, "排行页未提示数字选榜")
    check("123456" not in scr and "1-6 切页" not in scr, "排行页提示仍保留数字切页")
    print("[1] 排行页序号榜单列表：rc=%s" % rc)

    # 2) 按数字只进入待选状态，不切页不换榜
    scr, raw, rc, st = _run(["5", "2", "q"], extra=TWO_BOARDS)
    check(rc == 0 and "Traceback" not in raw, "数字待选异常")
    check("已选第 2 个：发帖榜，按回车查看" in scr, "按 2 未显示待选提示")
    check("→ 2. 发帖榜 (most_messages) · 回车查看" in scr, "待选行没有高亮标记")
    check(st.get("rank") == 1, "按数字选榜不应请求网络，实际 %s" % st.get("rank"))
    check("金粒榜" in scr and "Alice" in scr, "按数字后不应立即换榜")
    print("[2] 数字待选不换榜：rank_calls=%s" % st.get("rank"))

    # 3) 数字 + 回车按缓存换榜
    scr, raw, rc, st = _run(["5", "2", "enter", "q"], extra=TWO_BOARDS)
    check(rc == 0 and "Traceback" not in raw, "回车换榜异常")
    check("已切到：发帖榜" in scr, "回车后未显示切榜提示")
    check("● 2. 发帖榜 (most_messages) · 当前" in scr, "回车后发帖榜未标为当前")
    check("Bob" in scr and "300" in scr, "回车后未显示发帖榜内容")
    check(st.get("rank") == 1, "回车换榜应读缓存不发请求，实际 %s" % st.get("rank"))
    print("[3] 数字 + 回车换榜：rank_calls=%s" % st.get("rank"))

    # 4) 无效序号与无待选回车
    scr, raw, rc, st = _run(["5", "5", "q"], extra=TWO_BOARDS)
    check(rc == 0 and "Traceback" not in raw, "无效序号异常")
    check("没有第 5 个榜单（共 2 个" in scr, "无效序号没有提示")
    check("排行" in scr and "全部榜单" in scr, "无效序号不应离开排行页")
    raw2, rc2 = ac.run_pty(ac.build_code(["5", "enter"], extra=TWO_BOARDS), 34, 48, timeout=15)
    check(rc2 == 0 and "ACCOUNT_DONE" in raw2 and "Traceback" not in raw2,
          "无待选时回车应返回主菜单")
    print("[4] 无效序号提示与无待选回车返回：ok")

    # 5) ↑↓ 只滚动排名并清除待选，不换榜
    scr, raw, rc, st = _run(["5", "2", "down", "q"], extra=TWO_BOARDS)
    check(rc == 0 and "Traceback" not in raw, "↑↓ 滚动异常")
    check("已选第 2 个" not in scr, "↑↓ 滚动后未清除待选提示")
    check("榜单 1/2 · 金粒榜" in scr and "● 1. 金粒榜 (brcb) · 当前" in scr,
          "↓ 不应切到发帖榜")
    check("第 2 名 · 忧渊(老婆控)" in scr, "↓ 未选中当前榜第 2 名")
    check(st.get("rank") == 1, "↓ 滚动不应请求榜单首页，实际 %s" % st.get("rank"))
    print("[5] ↓ 滚动排名并清待选：rank_calls=%s" % st.get("rank"))

    if failures:
        print("✗ v2.6.13 排行榜 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.13 排行榜 UI 测试全部通过")


if __name__ == "__main__":
    main()
