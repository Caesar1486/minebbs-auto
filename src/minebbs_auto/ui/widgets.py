def _map_csi_key(params, final):
    """把 CSI / SS3 转义序列的（参数, 结束字符）映射成按键名。"""
    params = str(params or "")
    final = str(final or "")
    if final == "A":
        return "up"
    if final == "B":
        return "down"
    if final == "C":
        return "right"
    if final == "D":
        return "left"
    if final in ("H", "h"):
        return "home"
    if final in ("F", "f"):
        return "end"
    if final == "~":
        first = params.split(";")[0]
        return {
            "1": "home", "7": "home", "4": "end", "8": "end",
            "2": "insert", "3": "delete", "5": "pgup", "6": "pgdn",
        }.get(first, "")
    if final == "Z":
        return "backtab"
    return ""


# 当前交互界面的终端 raw 模式状态：(fd, 进入 raw 前的 termios 属性)。
# 交互循环全程保持 raw，避免刷新 / 网络请求期间用户按键被终端回显成方向键转义字符。
_RAW_STATE = None


def _term_raw_enter():
    """进入终端 raw 模式；已进入或不是 POSIX TTY 时返回 False。"""
    global _RAW_STATE
    if os.name == "nt" or not sys.stdin.isatty():
        return False
    if _RAW_STATE is not None:
        return False
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setraw(fd, when=termios.TCSADRAIN)
    # 输入侧用 raw（关闭回显、逐键读取），输出侧保留原来的 oflag（OPOST/ONLCR），
    # 这样整个交互期间 say() / draw_frame() 的 \n 仍会被终端转成 \r\n，
    # 满宽行和普通输出都不会出现阶梯错位或多余折行。
    new = termios.tcgetattr(fd)
    new[1] = old[1]
    termios.tcsetattr(fd, termios.TCSADRAIN, new)
    _RAW_STATE = (fd, old)
    return True


def _term_raw_exit():
    """恢复 raw 模式前的终端属性；当前未处于 raw 模式时什么都不做。"""
    global _RAW_STATE
    if _RAW_STATE is None:
        return
    fd, old = _RAW_STATE
    _RAW_STATE = None
    try:
        import termios
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except Exception:
        pass


class raw_terminal:
    """交互循环的终端 raw 模式上下文。

    进入时关闭行缓冲、回显与信号字符处理，退出时恢复原属性。嵌套进入时只有
    最外层负责恢复，内层的 action_overview() 可以直接复用主循环的 raw 状态。
    """

    def __init__(self):
        self._entered = False

    def __enter__(self):
        self._entered = _term_raw_enter()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._entered:
            _term_raw_exit()
        return False


def read_line(prompt=""):
    """交互界面里读一行输入，读取期间临时恢复行缓冲与回显。

    调用 builtins.input，因此测试中 mock.patch("builtins.input") 仍然生效。
    如果调用前处于 raw_terminal 中，读完后重新进入 raw；读取被 Ctrl+C 打断时
    也会恢复 raw，异常继续向上抛给调用方。
    """
    resume = _RAW_STATE is not None
    if resume:
        _term_raw_exit()
    try:
        return input(prompt)
    finally:
        if resume:
            _term_raw_enter()


def read_key(timeout=None):
    """读一个键：up/down/left/right/home/end/pgup/pgdn/insert/delete/enter/esc/字符。

    支持：
    - 标准 CSI 方向键：ESC [ A/B/C/D，以及带修饰参数（ESC [ 1;5 C/D）
    - 应用模式 SS3 方向键：ESC O A/B/C/D/H/F（Termux / 部分终端会发）
    - Home/End/PageUp/PageDown 的常见 CSI 序列（ESC [ H/F/1~/4~/5~/6~）
    - UTF-8 输入字符（按完整多字节读取）
    POSIX 下如果外层已经用 raw_terminal 进入原始终端模式，本次读取不改变终端
    属性；单独调用时临时进入 raw，返回后恢复。ESC 后等待 0.45 秒再判定为单独
    的 Esc，慢速手机终端分段发送方向键时也能拼回完整序列；未知转义序列一次读
    完，不残留到下一次读取。timeout 秒没按返回 None。
    """
    if os.name == "nt":
        import msvcrt
        t0 = time.time()
        while True:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    ch2 = msvcrt.getwch()
                    return _map_windows_scan_key(ch2)
                if ch in ("\r", "\n"):
                    return "enter"
                if ch == "\x1b":
                    return "esc"
                if ch == "\x03":
                    raise KeyboardInterrupt
                return ch.lower()
            if timeout is not None and time.time() - t0 > timeout:
                return None
            time.sleep(0.02)

    fd = sys.stdin.fileno()
    seq_wait = 0.45
    new_raw = _term_raw_enter()

    def _rd(seconds):
        """在 seconds 秒内读 1 个字节；超时返回 None，EOF 返回 b""。"""
        try:
            r, _, _ = select.select([fd], [], [], seconds)
        except (OSError, ValueError):
            return None
        if not r:
            return None
        try:
            return os.read(fd, 1)
        except OSError:
            return b""

    try:
        # _term_raw_enter 使用 TCSADRAIN：不丢弃上一次 read_key 返回后、下一次
        # 调用前已经按下的按键（连按方向键时保持顺序读取）。
        if timeout is not None:
            first = _rd(timeout)
            if first is None:
                return None
        else:
            first = None
            while first is None:
                first = _rd(1.0)
        if first == b"":
            # 管道 / 终端被关掉时 EOF：当成 esc，让各菜单安全退出当前页
            return "esc"
        if first == b"\x1b":
            second = _rd(seq_wait)
            if second in (None, b""):
                return "esc"
            if second == b"[":
                params = b""
                while len(params) <= 32:
                    c = _rd(seq_wait)
                    if c in (None, b""):
                        return ""
                    code = c[0] if isinstance(c, bytes) else ord(c)
                    if 0x40 <= code <= 0x7e:
                        return _map_csi_key(params.decode("ascii", "ignore"),
                                            chr(code))
                    params += c if isinstance(c, bytes) else c.encode("ascii", "ignore")
                return ""
            if second == b"O":
                c = _rd(seq_wait)
                if c in (None, b""):
                    return ""
                final = c.decode("ascii", "ignore")
                return _map_csi_key("", final if final in "ABCDHFabcdhf" else "")
            # Alt+字符或未知 ESC 组合：消费掉后续字节后按 Esc 处理
            return "esc"
        if first in (b"\r", b"\n"):
            return "enter"
        if first == b"\t":
            return "tab"
        if first == b"\x03":
            raise KeyboardInterrupt
        # UTF-8 多字节字符：把后续字节读完再解码，避免残留半个字符
        code0 = first[0]
        need = 0
        if 0xc0 <= code0 < 0xe0:
            need = 1
        elif 0xe0 <= code0 < 0xf0:
            need = 2
        elif 0xf0 <= code0 < 0xf8:
            need = 3
        if need:
            buf = bytearray(first)
            for _ in range(need):
                nxt = _rd(0.05)
                if not nxt:
                    return ""
                buf.extend(nxt)
            return bytes(buf).decode("utf-8", "ignore").lower()
        return first.decode("utf-8", "ignore").lower()
    finally:
        if new_raw:
            _term_raw_exit()


# ---------------------------------------------------------------------------
# 交互面板
# ---------------------------------------------------------------------------

MENU = [
    ("一键执行", "签到·红包·存钱"),
    ("红包巡检", "搜帖领红包"),
    ("水楼回帖", "官方水楼一帖"),
    ("账户中心", "资产·账本·VIP·社区"),
    ("全自动守护", "开关·日志"),
    ("在线挂机", "挂着刷在线时长"),
    ("更新 Cookie", "换新 cookie"),
    ("偏好设置", "改参数"),
    ("退出", ""),
]



def ask_yn(prompt, default=True):
    """命令行 y/n 询问：回车取 default，Ctrl+C 也返回 default。"""
    try:
        ans = read_line(f"  {prompt} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except Exception:
        return default
    if not ans:
        return default
    return ans in ("y", "yes", "是", "好", "1", "true")


def _clipboard_commands():
    """按当前平台返回可用的剪贴板读取命令列表（只探测，不执行）。

    Windows 用 PowerShell 的 Get-Clipboard；macOS 用 pbpaste；Linux 按
    Termux → Wayland（wl-paste）→ X11（xclip / xsel）顺序尝试。
    """
    cmds = []
    if os.name == "nt":
        for name in ("powershell", "pwsh"):
            exe = shutil.which(name)
            if exe:
                cmds.append([exe, "-NoProfile", "-Command",
                             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"])
                break
        return cmds
    if sys.platform == "darwin":
        exe = shutil.which("pbpaste")
        if exe:
            cmds.append([exe])
        return cmds
    exe = shutil.which("termux-clipboard-get")
    if exe:
        cmds.append([exe])
    wayland = os.environ.get("WAYLAND_DISPLAY") or \
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    if wayland:
        exe = shutil.which("wl-paste")
        if exe:
            cmds.append([exe, "--no-newline"])
    for name, args in (("xclip", ["-selection", "clipboard", "-o"]),
                       ("xsel", ["--clipboard", "--output"])):
        exe = shutil.which(name)
        if exe:
            cmds.append([exe] + args)
    return cmds


def read_clipboard():
    """读取系统剪贴板文本；没有可用工具或读取失败时返回空串。

    支持 Windows、macOS、Linux（Wayland / X11）与 Termux。结果最多保留
    20000 个字符，避免误把大段内容当成 Cookie。
    """
    for cmd in _clipboard_commands():
        try:
            out = subprocess.check_output(cmd, timeout=3, stderr=subprocess.DEVNULL)
            text = out.decode("utf-8", "replace").strip()
            if text:
                return text[:20000]
        except Exception:
            continue
    return ""


def _cookie_names_summary(pairs):
    """给界面显示的 Cookie 字段摘要（只列字段名和个数）。"""
    return "已解析 %d 项：%s" % (len(pairs), ", ".join(sorted(pairs.keys())[:6]))


def first_run_wizard(app):
    """首次运行向导：读取 Cookie、验证登录、询问基础偏好并保存配置。

    参数：
        app: App 实例；使用并更新其 cfg / client / snap / err。
    流程：
        1. 展示 Cookie 获取说明，读取输入；空输入时从系统剪贴板兜底；
        2. 校验并合并 Cookie，用临时配置请求首页验证登录；
        3. 验证通过后保存 Cookie，并询问自动存银行、保留零钱、水楼回帖、
           红包巡检、每日任务时间窗口与是否启动守护进程；
        4. 所有修改都落在含新 Cookie 的配置副本上并写盘。
    返回：
        bool：配置保存成功并可以进入主面板返回 True；用户中断、Cookie 缺失、
        格式错误、WAF 拦截、登录失效或网络异常返回 False。
    """
    screen_clear()
    W = ui_width()
    say()
    say("  " + gradient("✦ 欢迎使用 MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
    say()
    say(hbox("第一次用，先把 Cookie 装上", [
        "Cookie 是浏览器登录后的“通行证”，",
        "脚本带上它才被论坛认成你。",
        "",
        "1) 浏览器登录 www.minebbs.com",
        "2) 电脑：F12 → Network → 刷新",
        "   → 点同域请求 → 复制 Request",
        "   Headers 里的 Cookie 整串",
        "3) 手机：用可看请求头的浏览器",
        "   或抓包工具抄同款 Cookie 串",
        "",
        "Cookie 存在本机 config.json(600)",
        "请求只发往 minebbs.com",
    ], W))
    say()
    say("  " + dim("把 Cookie 整串贴进来，回车确认；贴完看不见或只看到空行也没关系，"))
    say("  " + dim("后面会显示解析出的字段。直接回车读剪贴板（Termux 需 termux-api）。"))
    try:
        raw = read_line("  Cookie ❯ ").strip()
    except (Exception, KeyboardInterrupt):
        return False
    if not raw:
        raw = read_clipboard()
        if raw:
            say("  " + dim("已从剪贴板读取 %d 个字符" % len(raw)))
    if not raw:
        return False
    pairs = App.parse_cookie_string(raw)
    if pairs:
        say("  " + dim(_cookie_names_summary(pairs)))
    if not pairs:
        step_fail("没解析出 cookie", "格式应该像 xf_user=...; xf_session=...")
        app._pause()
        return False

    cfg = app.cfg
    tc = dict(cfg.get("cookies") or {})
    tc.update(pairs)
    trial = copy.deepcopy(cfg)
    trial["cookies"] = tc
    try:
        cli = MineBBS(trial)
        html, snap = spin("验证 Cookie …", lambda: fetch_home(cli))
    except WafBlocked:
        step_fail("被雷池 WAF 拦了", "Cookie 里要带上 sl_jwt_session / sl-session")
        app._pause()
        return False
    except NotLoggedIn:
        step_fail("Cookie 无效", "xf_user / xf_session 没对上")
        app._pause()
        return False
    except Exception as e:  # noqa
        step_fail("出错了", str(e)[:40])
        app._pause()
        return False

    cli.sync_cookies()
    app.cfg = trial
    app.client = cli
    app.snap = snap
    app.err = None
    # 旧版这里继续改的是保存前的 cfg，最后 save_config(cfg) 会把新 Cookie 写丢。
    # 统一改成在 trial（含新 Cookie）上改设置并落盘。
    cfg = trial
    save_config(cfg)
    say()
    step_ok("登录成功", snap.get("username") or "")
    say()
    say("  接下来几个小问题，直接回车就是默认值：")
    bk = cfg.setdefault("bank", {})
    bk["auto_deposit"] = ask_yn("1) 钱包零钱自动存银行？", True)
    try:
        ans = read_line("  2) 存银行时钱包留多少零钱？[0] ").strip()
        if ans:
            bk["deposit_reserve"] = max(0.0, float(ans))
    except Exception:
        pass
    cfg.setdefault("water_reply", {})["enabled"] = ask_yn("3) 去官方水楼回帖（每天≤1帖）？", True)
    cfg.setdefault("red_packet", {})["enabled"] = ask_yn("4) 自动巡检并领取帖子红包？", True)
    try:
        ans = read_line("  5) 每日时段 07:30 11:30（回车默认）: ").strip()
        parts = ans.replace("-", " ").replace("~", " ").split()
        if len(parts) == 2:
            hs = normalize_hhmm(parts[0])
            he = normalize_hhmm(parts[1])
            if hs and he and hs != he:
                cfg.setdefault("daemon", {})["window_start"] = hs
                cfg["daemon"]["window_end"] = he
    except Exception:
        pass
    save_config(cfg)
    say()
    step_ok("设置已保存", CONFIG_PATH)
    if ask_yn("6) 现在启动后台守护？", False):
        daemon_start()
        app._pause()
    return True
