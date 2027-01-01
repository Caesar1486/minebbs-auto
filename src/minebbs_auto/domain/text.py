_ANSI_RE = re.compile(r"\033\[[0-9;?]*[ -/]*[@-~]")


_OSC_RE = re.compile(r"\033\][^\007]*(?:\007|\033\\)")


_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean_text(text):
    """清掉抓取内容里的终端控制字符（ANSI 转义、\r、
、制表符等）。

    帖子标题、用户名、事件名都是别人能控制的文本。不清理的话，一个带
    「\x1b[2J」的标题就能清屏或伪装界面；所有从网页解析出来、准备显示的
    字符串都应先过这里（纯色输出函数也会在 clip/dw 里再兜一层）。
    """
    s = _OSC_RE.sub("", str(text))
    s = _ANSI_RE.sub("", s)
    s = _CTRL_RE.sub("", s)
    return s.replace("\r", " ").replace("\n", " ").replace("\t", " ")

