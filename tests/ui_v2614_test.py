#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.14 排行页滚动排名回归测试，需要 pyte：

    python3 tests/ui_v2614_test.py

1. 进入排行页加载当前榜完整排名（12 人），窗口显示 1-5，数值按两位小数格式化；
2. 单步 ↓ 移动选中名次但不换榜，窗口不变，提示第 2 名；
3. 连续 ↓ 7 次选中第 8 名，窗口跟到 6-10，首尾行滚出；
4. 顶部 ↑ 与底部 ↓ 有边界停住提示；
5. 数字 2 + Enter 换到发帖榜并重置到第 1 名；切回金粒榜读缓存，不重复拉完整排名。
"""
import json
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


EXTRA = r'''
ROWS = {
    "brcb": [
        {"rank": 1, "uid": 101, "name": "成员01", "value": "1186826.64439290"},
        {"rank": 2, "uid": 102, "name": "成员02", "value": "713476.44240735"},
        {"rank": 3, "uid": 103, "name": "成员03", "value": "601026.40840700"},
        {"rank": 4, "uid": 104, "name": "成员04", "value": "500000.00000000"},
        {"rank": 5, "uid": 105, "name": "成员05", "value": "450000.12000000"},
        {"rank": 6, "uid": 106, "name": "成员06", "value": "400000.00000000"},
        {"rank": 7, "uid": 107, "name": "成员07", "value": "350000.00000000"},
        {"rank": 8, "uid": 108, "name": "成员08", "value": "300000.00000000"},
        {"rank": 9, "uid": 109, "name": "成员09", "value": "250000.00000000"},
        {"rank": 10, "uid": 110, "name": "成员10", "value": "200000.00000000"},
        {"rank": 11, "uid": 111, "name": "成员11", "value": "150000.00000000"},
        {"rank": 12, "uid": 112, "name": "成员12", "value": "100000.00000000"},
    ],
    "most_messages": [
        {"rank": 1, "uid": 201, "name": "发帖甲", "value": "4,168"},
        {"rank": 2, "uid": 202, "name": "发帖乙", "value": "1,295"},
        {"rank": 3, "uid": 203, "name": "发帖丙", "value": "1,224"},
    ],
}
STATS["rank_rows"] = 0
STATS["rank_row_keys"] = []
def _fake_rank_rows(cli, cfg, key):
    STATS["rank_rows"] += 1
    STATS["rank_row_keys"].append(key)
    return {"rows": copy.deepcopy(ROWS.get(key, [])), "has_next": False, "pages_checked": 1}
ma.fetch_rank_rows = _fake_rank_rows
app.cfg["community"]["rank_keys"] = ["brcb", "most_messages"]
'''


def _run(keys, rows=34, cols=48):
    raw, rc = ac.run_pty(ac.build_code(keys, extra=EXTRA), rows, cols, timeout=15)
    scr = screen_from(raw, rows, cols)
    m = re.search(r"STATS=(\{.*?\})", raw)
    return scr, raw, rc, (json.loads(m.group(1)) if m else {})


def main():
    failures = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1) 初始窗口与数值格式
    scr, raw, rc, st = _run(["5", "q"])
    check(rc == 0 and "Traceback" not in raw, "排行页异常")
    check("排行榜 · 1-5/12" in scr, "初始窗口标题应为 1-5/12")
    check("成员01" in scr and "成员05" in scr, "初始窗口未显示前 5 名")
    check("成员06" not in scr, "初始窗口不应显示第 6 名")
    check("1,186,826.64" in scr, "长小数未格式化为两位小数")
    check("1186826.64439290" not in scr, "原始长小数不应直接显示")
    check("榜单 1/2 · 金粒榜" in scr, "初始榜头不对")
    check(st.get("rank_rows") == 1 and st.get("rank_row_keys") == ["brcb"],
          "进入排行应只拉当前榜完整排名 1 次")
    print("[1] 初始窗口与数值格式：rank_rows=%s" % st.get("rank_rows"))

    # 2) 单步 ↓：选中第 2 名，不换榜、窗口不动
    scr, raw, rc, st = _run(["5", "down", "q"])
    check(rc == 0 and "Traceback" not in raw, "单步滚动异常")
    check("第 2 名 · 成员02" in scr, "↓ 未选中第 2 名")
    check("排行榜 · 1-5/12" in scr, "单步 ↓ 不应滚动窗口")
    check("成员01" in scr and "成员05" in scr, "单步 ↓ 后首屏仍应完整")
    check("榜单 1/2 · 金粒榜" in scr, "↓ 不应换榜")
    check(st.get("rank") == 1, "↓ 滚动不应请求首页榜单，rank=%s" % st.get("rank"))
    print("[2] 单步 ↓ 滚动：ok")

    # 3) 连续 ↓ 7 次：第 8 名，窗口 6-10
    scr, raw, rc, st = _run(["5"] + ["down"] * 7 + ["q"])
    check(rc == 0 and "Traceback" not in raw, "连续滚动异常")
    check("第 8 名 · 成员08" in scr, "连续 ↓ 未选中第 8 名")
    check("排行榜 · 6-10/12" in scr, "窗口未跟到 6-10/12")
    check("成员06" in scr and "成员10" in scr, "窗口 6-10 内容不完整")
    check("成员05" not in scr and "成员11" not in scr, "窗口外成员不应显示")
    check("榜单 1/2 · 金粒榜" in scr, "连续 ↓ 后仍应停留在金粒榜")
    print("[3] 连续 ↓ 滚动窗口：6-10/12")

    # 4) 上下边界
    scr, raw, rc, st = _run(["5", "up", "q"])
    check("已经是第一名" in scr and "排行榜 · 1-5/12" in scr, "顶部 ↑ 未停住")
    scr, raw, rc, st = _run(["5"] + ["down"] * 20 + ["q"])
    check("已经是最后一名" in scr, "底部 ↓ 未提示最后一名")
    check("排行榜 · 8-12/12" in scr and "成员12" in scr, "底部窗口应为 8-12/12")
    print("[4] 上下边界停住：ok")

    # 5) 数字 + 回车换榜重置位置；切回读缓存
    scr, raw, rc, st = _run(["5", "down", "down", "2", "enter", "q"])
    check(rc == 0 and "Traceback" not in raw, "换榜异常")
    check("已切到：发帖榜" in scr, "2 + 回车未切到发帖榜")
    check("排行榜 · 共 3 名" in scr, "发帖榜窗口标题不对")
    check("发帖甲" in scr and "成员05" not in scr, "换榜后未显示第二榜内容")
    check("第 3 名" not in scr and "第 2 名 · 成员02" not in scr, "换榜后位置未重置")
    check(st.get("rank_rows") == 2 and st.get("rank_row_keys") == ["brcb", "most_messages"],
          "两榜各拉一次完整排名，实际 %r" % (st.get("rank_row_keys"),))
    scr, raw, rc, st = _run(["5", "down", "down", "2", "enter", "1", "enter", "q"])
    check(rc == 0 and "Traceback" not in raw, "切回第一榜异常")
    check("已切到：金粒榜" in scr, "1 + 回车未切回金粒榜")
    check("排行榜 · 1-5/12" in scr and "成员01" in scr, "切回后应从第 1 名重新显示")
    check(st.get("rank_rows") == 2, "切回缓存榜不应重拉完整排名，实际 %s" % st.get("rank_rows"))
    print("[5] 数字换榜重置 + 切回读缓存：rank_rows=%s" % st.get("rank_rows"))

    if failures:
        print("✗ v2.6.14 排行滚动 UI 测试失败：")
        for f in failures:
            print("  -", f)
        sys.exit(1)
    print("✓ v2.6.14 排行滚动 UI 测试全部通过")


if __name__ == "__main__":
    main()
