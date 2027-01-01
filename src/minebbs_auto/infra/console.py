SPIN_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def _clear_line():
    """清掉当前行（配合 \\r 覆盖转圈 / 逐步动画）。"""
    sys.stdout.write("\r\033[2K")
    sys.stdout.flush()


def scan_spin_label(cfg):
    """生成巡检转圈提示，显示单轮时间上限；配置为 0 时返回「不限时」。"""
    lim = float((cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0)
    return "最多 %g 秒，到点自动收工" % lim if lim else "不限时"


def spin(label, fn):
    """在转圈动画里跑 fn()；返回 fn 的返回值。非 TTY 直接跑。label 可以是函数。"""
    if not sys.stdout.isatty():
        return fn()
    result = {}
    error = {}

    def work():
        """在后台线程里执行 fn，把结果或异常放进闭包字典交给主线程。"""
        try:
            result["v"] = fn()
        except BaseException as e:  # noqa
            error["e"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    i = 0
    t0 = time.time()
    while t.is_alive():
        fr = SPIN_FRAMES[i % len(SPIN_FRAMES)]
        text = label() if callable(label) else label
        sys.stdout.write("\r\033[2K  " + fg(fr, GOLD) + " " + str(text) + dim(f"  {time.time() - t0:.1f}s"))
        sys.stdout.flush()
        i += 1
        time.sleep(0.08)
    _clear_line()
    if "e" in error:
        raise error["e"]
    return result.get("v")


def step_ok(text, detail=""):
    """打印成功回执：TTY 下播放 · → • → ✓ 小动画，随后输出绿色 ✓ 标题与说明。"""
    if sys.stdout.isatty():
        for ch in ("·", "•", "✓"):
            sys.stdout.write("\r\033[2K  " + fg(ch, GREEN) + " " + text + ("  " + dim(detail) if detail else ""))
            sys.stdout.flush()
            time.sleep(0.06)
        sys.stdout.write("\n")
    else:
        say(f"  ✓ {text} {detail}".rstrip())


def step_fail(text, detail=""):
    """打印一行红色 ✘ 失败回执，第二行可选显示补充说明。"""
    _clear_line()
    say("  " + fg("✘", RED) + " " + text + ("  " + dim(detail) if detail else ""))


def screen_clear():
    """清空可见屏幕与回滚缓冲区（ESC[3J ESC[2J ESC[H）并立即刷新输出。"""
    sys.stdout.write("\033[3J\033[2J\033[H")
    sys.stdout.flush()




def fmt_ts(ts):
    """时间戳 → 「今天 08:25 / 明天 08:25 / 12-26 08:25」。"""
    if not ts:
        return "—"
    try:
        dt = datetime.fromtimestamp(float(ts))
    except Exception:
        return "—"
    d = (dt.date() - datetime.now().date()).days
    if d == 0:
        pre = "今天"
    elif d == 1:
        pre = "明天"
    elif d == -1:
        pre = "昨天"
    else:
        pre = dt.strftime("%m-%d")
    return f"{pre} {dt.strftime('%H:%M')}"


def _tail(path, n=5):
    """返回文本文件最后 n 行；文件不存在、为空或读取失败时返回空列表。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return [x.rstrip("\n") for x in f.readlines()[-n:]]
    except Exception:
        return []


def onoff(b):
    """把布尔值格式化为带颜色的「开 / 关」文本，用于状态卡与设置页。"""
    return fg("开", GREEN) if b else fg("关", RED)


# ---------------------------------------------------------------------------
# 键盘输入
# ---------------------------------------------------------------------------

_WIN_SCAN_KEYS = {
    "H": "up", "P": "down", "K": "left", "M": "right",
    "G": "home", "O": "end", "I": "pgup", "Q": "pgdn",
}


def _map_windows_scan_key(ch):
    """映射 Windows msvcrt 方向键第二字节（\x00/\xe0 之后那个字符）。"""
    return _WIN_SCAN_KEYS.get(str(ch or ""), "")
