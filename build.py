#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 src/minebbs_auto 的分层源码按固定顺序拼成单文件 minebbs_auto.py。

用法：
    python3 build.py              # 生成仓库根目录 minebbs_auto.py
    python3 build.py --check      # 只检查根目录产物是否与分层源码一致
    python3 build.py -o PATH      # 输出到指定路径
"""
import argparse
import ast
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src" / "minebbs_auto"
DEFAULT_OUT = ROOT / "minebbs_auto.py"

# 顺序保持原单文件的绑定顺序：端口契约最先，其后按层级与原始声明顺序拼接。
ORDER = (
    "header.py",
    "ports/contracts.py",
    "domain/text.py",
    "domain/errors.py",
    "domain/values.py",
    "domain/paths.py",
    "infra/terminal.py",
    "domain/content.py",
    "domain/config.py",
    "infra/storage.py",
    "infra/http.py",
    "domain/parsers.py",
    "services/account.py",
    "domain/vip.py",
    "services/vip.py",
    "services/bank.py",
    "domain/ranking.py",
    "services/community.py",
    "domain/shop.py",
    "services/shop.py",
    "services/transfer.py",
    "services/redpacket.py",
    "domain/scheduling.py",
    "services/online.py",
    "infra/console.py",
    "domain/format.py",
    "ui/widgets.py",
    "ui/app.py",
    "runtime/daemon.py",
    "runtime/updater.py",
    "runtime/autostart.py",
    "cli/commands.py",
    "cli/main.py",
)

# 分层依赖方向：左侧层可依赖右侧层，禁止反向引用。
LAYER_DEPENDENCIES = {
    "domain": set(),
    "ports": set(),
    "infra": {"domain", "ports"},
    "services": {"domain", "ports", "infra"},
    "runtime": {"domain", "ports", "infra", "services"},
    "ui": {"domain", "ports", "infra", "services", "runtime"},
    "cli": {"domain", "ports", "infra", "services", "runtime", "ui"},
}


def assemble():
    parts = []
    for rel in ORDER:
        path = SRC / rel
        if not path.is_file():
            raise SystemExit("missing source layer: " + rel)
        text = path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            text += "\n"
        parts.append(text)
    return "\n".join(parts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", default=str(DEFAULT_OUT))
    parser.add_argument("--check", action="store_true", help="只检查产物是否最新")
    args = parser.parse_args(argv)

    out = Path(args.out).resolve()
    text = assemble()
    try:
        ast.parse(text, filename=str(out))
    except SyntaxError as exc:
        raise SystemExit("assembled source syntax error: %s" % exc)
    if args.check:
        current = out.read_text(encoding="utf-8") if out.is_file() else ""
        if current != text:
            print("out of date: %s" % out, file=sys.stderr)
            return 1
        print("up to date: %s" % out)
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=out.name + ".", dir=str(out.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, str(out))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print("built %s (%d lines, %d bytes)" % (out, text.count("\n"), len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
