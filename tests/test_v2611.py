#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2.6.11 测试：版本同步、状态默认值、死代码清理与文档一致性。

覆盖：
1. 主程序、安装脚本回退标签、README 与更新日志的版本号一致；
2. DEFAULT_STATE 包含运行中读写的全部顶层字段，transfer_today 含三个子字段；
3. load_state 对旧状态文件做递归合并，补齐缺失字段并保留已有值；
4. DEFAULT_CONFIG 与 config.example.json 叶子项一致，共 115 项；
5. 已删除的 GREY / bold / count_up / UPDATE_MIRROR 不再定义或引用；
6. 所有顶层函数与类都有说明性文档字符串；
7. 当前文档不含旧符号名，版本引用与贡献指南的测试数量已同步。

运行：python3 -m pytest -q tests/test_v2611.py
"""
import ast
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import minebbs_auto as ma  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), "r", encoding="utf-8") as f:
        return f.read()


def _leaf_count(data, prefix=""):
    """统计嵌套字典的叶子键数量；列表按一个叶子处理。"""
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            if k == "$schema":
                continue
            out.extend(_leaf_count(v, prefix + "." + k if prefix else k))
    else:
        out.append(prefix)
    return out


class VersionSyncTest(unittest.TestCase):
    def test_version_and_install_fallbacks(self):
        self.assertEqual(ma.VERSION, "2.6.16")
        self.assertIn('MIRROR_TAG_FALLBACK="v2.6.16"', _read("install.sh"))
        self.assertIn('$MirrorTagFallback = "v2.6.16"', _read("install.ps1"))
        self.assertIn("@v2.6.16/install.sh", _read("README.md"))
        self.assertIn("@v2.6.16/install.ps1", _read("docs/使用说明.md"))
        self.assertIn("## [2.6.16]", _read("CHANGELOG.md"))
        self.assertIn("# MineBBS 金粒管家 · 方案与规范（v2.6.16）", _read("docs/方案与规范.md"))


class StateDefaultsTest(unittest.TestCase):
    def test_default_state_covers_runtime_fields(self):
        expected = {
            "next_daily", "next_scan", "last_daily", "last_daily_date",
            "last_signin_date", "last_signin_ts", "next_signin_check",
            "last_scan", "water_dates", "water_last", "water_used",
            "online_last", "online_next", "online_beats", "online_cursor",
            "red_checked", "red_claimed", "red_queue", "search_cursor", "forum_cursor",
            "vip_auto_last_date", "vip_last_renew", "shop_attempts",
            "transfer_today", "last_error",
        }
        self.assertEqual(set(ma.DEFAULT_STATE), expected)
        self.assertEqual(ma.DEFAULT_STATE["forum_cursor"], 1)
        self.assertEqual(set(ma.DEFAULT_STATE["transfer_today"]), {"date", "count", "cursor"})

    def test_load_state_deep_merges_old_state(self):
        td = tempfile.TemporaryDirectory()
        old_path = ma.STATE_PATH
        try:
            path = os.path.join(td.name, "state.json")
            ma.STATE_PATH = path
            with open(path, "w", encoding="utf-8") as f:
                json.dump({
                    "next_daily": 123,
                    "transfer_today": {"date": "2026-12-25", "count": 2},
                    "shop_attempts": {"spent": {"bump": 3.5}},
                    "legacy_key": "keep",
                }, f)
            st = ma.load_state()
            self.assertEqual(st["next_daily"], 123)
            self.assertEqual(st["forum_cursor"], 1)
            self.assertEqual(st["transfer_today"], {
                "date": "2026-12-25", "count": 2, "cursor": 0,
            })
            self.assertEqual(st["shop_attempts"], {"spent": {"bump": 3.5}})
            self.assertEqual(st["legacy_key"], "keep")

            with open(path, "w", encoding="utf-8") as f:
                f.write("{bad json")
            self.assertEqual(ma.load_state(), ma.DEFAULT_STATE)
        finally:
            ma.STATE_PATH = old_path
            td.cleanup()


class CleanupConsistencyTest(unittest.TestCase):
    def test_config_leaf_count_is_115(self):
        example = json.loads(_read("config.example.json"))
        example.pop("$schema", None)
        self.assertEqual(_leaf_count(example), _leaf_count(ma.DEFAULT_CONFIG))
        self.assertEqual(len(_leaf_count(example)), 115)
        self.assertEqual(example, ma.DEFAULT_CONFIG)

    def test_removed_dead_symbols_are_absent(self):
        src = _read("minebbs_auto.py")
        tree = ast.parse(src)
        defined = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        defined.add(t.id)
        for name in ("GREY", "bold", "count_up", "UPDATE_MIRROR"):
            self.assertNotIn(name, defined)
            self.assertEqual(
                len(re.findall(r"\b%s\b" % re.escape(name), src)), 0,
                "残留引用：" + name,
            )

    def test_all_top_level_definitions_have_docstrings(self):
        tree = ast.parse(_read("minebbs_auto.py"))
        self.assertTrue((ast.get_docstring(tree) or "").strip())
        missing = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                d = ast.get_docstring(node) or ""
                if len("".join(d.split())) < 20:
                    missing.append((node.lineno, node.name))
        self.assertEqual(missing, [], "顶层函数/类缺少说明：" + repr(missing))

    def test_docs_use_current_symbols_and_version(self):
        plan = _read("docs/方案与规范.md")
        for old in (
            "count_up", "parse_dm_list", "parse_rank", "parse_ledger",
            "parse_report", "build_ledger", "build_report", "transfer_auto",
        ):
            self.assertNotIn(old, plan)
        contrib = _read("CONTRIBUTING.md")
        self.assertIn("266 项", contrib)
        for doc in ("README.md", "docs/使用说明.md"):
            self.assertNotIn("v2.6.10", _read(doc))
        report = _read("docs/测试报告.md")
        self.assertIn("v2.6.16", report)


if __name__ == "__main__":
    unittest.main()