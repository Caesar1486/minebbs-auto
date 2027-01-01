def _enable_windows_ansi():
    """Windows 10 控制台默认不认 ANSI 颜色，打开 VT 处理；其他系统什么都不做。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


_enable_windows_ansi()

COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

GOLD = (250, 204, 92)
AMBER = (245, 158, 11)
MINT = (94, 234, 212)
GREEN = (74, 222, 128)
RED = (248, 113, 113)
DIMC = (100, 116, 139)
BLUE = (125, 211, 252)
BG_SEL = (250, 204, 92)
FG_SEL = (38, 28, 8)


def fg(text, col):
    """24 位色前景色（col 是 (r, g, b)）；终端不支持颜色时原样返回。"""
    if not COLOR:
        return str(text)
    r, g, b_ = col
    return f"\033[38;2;{r};{g};{b_}m{text}\033[0m"


def style(text, fgc=None, bgc=None, b=False):
    """一次上色（前景 + 背景 + 粗体），避免嵌套 ANSI 互相截断。"""
    if not COLOR:
        return str(text)
    codes = []
    if b:
        codes.append("1")
    if fgc:
        codes.append(f"38;2;{fgc[0]};{fgc[1]};{fgc[2]}")
    if bgc:
        codes.append(f"48;2;{bgc[0]};{bgc[1]};{bgc[2]}")
    if not codes:
        return str(text)
    return f"\033[{';'.join(codes)}m{text}\033[0m"


def dim(text):
    """变暗（次要信息用）；终端不支持颜色时原样返回。"""
    return f"\033[2m{text}\033[0m" if COLOR else str(text)






def _char_w(ch):
    """单个字符在终端占几列：组合字符 / 零宽字符 0，中日韩全角 2，其余 1。"""
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def dw(text):
    """终端显示宽度（中文 / 全角算 2 列，组合字符 / 零宽字符算 0）。"""
    text = clean_text(text)
    return sum(_char_w(ch) for ch in text)


def pad(text, width):
    """右侧补空格，把文本撑到显示宽度 width（只补不截）。"""
    return text + " " * max(0, width - dw(text))


def clip(text, width):
    """按显示宽度截断（超长就砍掉尾巴，加个省略号）。

    宽度规则与 dw() 共用 _char_w：组合字符和零宽字符不占列，也不会像旧版
    那样在截断边界算出和 dw() 不一致的宽度。
    """
    text = clean_text(text)
    width = max(0, int(width))
    out, n, cut = [], 0, False
    for ch in text:
        w = _char_w(ch)
        if n + w > width:
            cut = True
            break
        out.append(ch)
        n += w
    if cut and out:
        # 给省略号腾 1 列；宽字符放不下就整个退掉，避免半角残片
        while out and n + 1 > width:
            n -= _char_w(out.pop())
        while out and out[-1] == " ":
            out.pop()
        return "".join(out) + "…"
    return "".join(out)


def clip_keep_ansi(text, width):
    """按显示宽度截断，但保留里面的 ANSI 颜色码（hbox 兜底用，避免颜色泄露/超宽折行）。"""
    text = str(text)
    width = max(0, int(width))
    if dw(text) <= width:
        return text
    esc_re = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
    out, n = [], 0
    had_ansi = False
    for tok in re.split(r"(\x1b\[[0-9;?]*[A-Za-z])", text):
        if not tok:
            continue
        if esc_re.fullmatch(tok):
            out.append(tok)
            had_ansi = True
            continue
        for ch in tok:
            w = _char_w(ch)
            if n + w > width - 1:
                # 给省略号留 1 列（宽字符塞不下就整个退掉）
                while out and n + 1 > width:
                    last = out.pop()
                    if not esc_re.fullmatch(last):
                        n -= _char_w(last)
                out.append("…")
                if had_ansi:
                    out.append("\033[0m")
                return "".join(out)
            out.append(ch)
            n += w
    if had_ansi:
        out.append("\033[0m")
    return "".join(out)


def short_time(s):
    """把 '2026/12/26， 11:44' 这类时间压成 '12/26 11:44'。"""
    s = str(s or "—")
    m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})[^0-9]*(\d{1,2}:\d{2})", s)
    if m:
        return f"{int(m.group(2))}/{int(m.group(3))} {m.group(4)}"
    return clip(s, 14)


def draw_frame(lines):
    """整帧一次写出：清屏（含回滚）→ 回家 → 整段文本，避免半帧残影。"""
    sys.stdout.write("\033[3J\033[2J\033[H" + "\n".join(lines) + "\n")
    sys.stdout.flush()


def term_cols():
    """返回当前终端列数；标准输出不是终端或查询失败时返回 46。"""
    try:
        return shutil.get_terminal_size((46, 40)).columns
    except Exception:
        return 46


def term_rows():
    """返回当前终端行数；标准输出不是终端或查询失败时返回 40。"""
    try:
        return shutil.get_terminal_size((46, 40)).lines
    except Exception:
        return 40


def ui_width():
    """盒子宽度：终端列数扣掉左边 2 格缩进。手机 40 列左右也能装下。"""
    return max(38, min(56, term_cols() - 2))


def hbox(title, lines, width=None):
    """按显示宽度绘制带标题的盒框。

    lines 中可含 ANSI 颜色，逐行经 clip_keep_ansi() 裁剪到框内宽度；
    标题过长会截断，保证上下边框与内容行等宽。返回多行字符串。
    """
    width = width or ui_width()
    inner = width - 2
    if title:
        head = "─ " + clip(title, max(4, inner - 4)) + " "
        k = inner - dw(head)
        top = "╭" + head + "─" * max(k, 0) + "╮"
    else:
        top = "╭" + "─" * inner + "╮"
    out = ["  " + fg(top, DIMC)]
    inner_w = inner - 2
    for ln in lines:
        ln = clip_keep_ansi(ln, inner_w)
        out.append("  " + fg("│", DIMC) + " " + pad(ln, inner_w) + " " + fg("│", DIMC))
    out.append("  " + fg("╰" + "─" * inner + "╯", DIMC))
    return "\n".join(out)


def gradient(text, c1, c2):
    """生成从 c1 到 c2 的逐字符 24 位色渐变 ANSI 文本；无颜色时原样返回。"""
    if not COLOR:
        return text
    out = []
    n = max(len(text) - 1, 1)
    for i, ch in enumerate(text):
        t = i / n
        col = (
            int(c1[0] + (c2[0] - c1[0]) * t),
            int(c1[1] + (c2[1] - c1[1]) * t),
            int(c1[2] + (c2[2] - c1[2]) * t),
        )
        out.append(f"\033[38;2;{col[0]};{col[1]};{col[2]}m{ch}")
    return "".join(out) + "\033[0m"


def say(text=""):
    """打印一行并立刻 flush（普通输出、动画、管道里都用它）。"""
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
