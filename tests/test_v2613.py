#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.13 单元测试：排行榜序号选榜与文档版本同步。

覆盖：
1. 主程序、安装脚本回退标签、文档与更新日志的版本号同步到 2.6.13；
2. 排行页已换成序号榜单列表与「数字 + 回车」提示，旧的数字切页提示已移除；
3. 切分页、↑↓ 滚动、r 刷新与回车换榜后都会清理待选状态。

运行：python3 -m pytest -q tests/test_v2613.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


class V2613Tests(unittest.TestCase):
    def test_version_and_install_fallbacks(self):
        self.assertEqual(ma.VERSION, "2.6.14")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.14"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.14"', _read("install.ps1"))
        self.assertIn("@v2.6.14/install.sh", _read("README.md"))
        self.assertIn("@v2.6.14/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.14]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.14）", _read("docs/方案与规范.md"))
        self.assertIn("v2.6.14", _read("docs/测试报告.md"))

    def test_rank_number_pick_ui_contract(self):
        src = _read("minebbs_auto.py")
        self.assertIn('"全部榜单（数字选榜，回车查看）"', src)
        self.assertIn("→ %d. %s · 回车查看", src)
        self.assertIn("没有第 %s 个榜单", src)
        self.assertIn("数字选榜+回车", src)
        self.assertIn('"←→切页 · 数字+回车 · ↑↓看排名 · q返回"', src)
        self.assertNotIn("←→/1-6 切页 · ↑↓ 换榜", src)
        self.assertNotIn("（↑↓ 换榜 · m 查我）", src)

    def test_rank_pick_reset_points(self):
        src = _read("minebbs_auto.py")
        self.assertGreaterEqual(src.count('meta["rank_pick"] = None'), 4)
        # switch_to、r 刷新、↑↓ 滚动与 Enter 提交都应显式清理待选。
        self.assertIn('meta["tab"] = cur\n            meta["note"] = ""\n'
                      '            meta["err"] = ""\n            meta["rank_pick"] = None',
                      src)


if __name__ == "__main__":
    unittest.main()
