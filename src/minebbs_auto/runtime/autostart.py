AUTOSTART_TASK = "MineBBS-Auto"


def _autostart_kind():
    """当前平台的开机自启方式：schtasks / termux / systemd / launchd / unsupported。"""
    if os.name == "nt":
        return "schtasks"
    if os.environ.get("TERMUX_VERSION") or os.path.isdir("/data/data/com.termux/files/usr"):
        return "termux"
    if sys.platform.startswith("linux"):
        return "systemd"
    if sys.platform == "darwin":
        return "launchd"
    return "unsupported"


def _windows_autostart_command(script_path=None, python_exe=None):
    """Windows 计划任务要执行的命令行：优先 pythonw.exe，避免弹出控制台窗口。"""
    script_path = script_path or os.path.abspath(__file__)
    python_exe = python_exe or sys.executable
    pyw = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
    if os.path.exists(pyw):
        python_exe = pyw
    return '"%s" "%s" daemon run' % (python_exe, script_path)


def _schtasks_query():
    """用 schtasks /Query 查询 MineBBS-Auto 任务是否已注册；存在返回 True。"""
    exe = shutil.which("schtasks")
    if not exe:
        return False
    try:
        return subprocess.call([exe, "/Query", "/TN", AUTOSTART_TASK],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        return False


def _schtasks_enable():
    """创建登录触发的 Windows 计划任务；成功返回 True。"""
    exe = shutil.which("schtasks")
    if not exe:
        return False
    try:
        return subprocess.call([
            exe, "/Create", "/F", "/SC", "ONLOGON", "/TN", AUTOSTART_TASK,
            "/TR", _windows_autostart_command(),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        return False


def _schtasks_disable():
    """删除 Windows 计划任务；成功返回 True。"""
    exe = shutil.which("schtasks")
    if not exe:
        return False
    try:
        return subprocess.call([exe, "/Delete", "/TN", AUTOSTART_TASK, "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except Exception:
        return False


def _termux_boot_script(app_dir, python="python3"):
    """Termux:Boot 启动脚本内容：申请唤醒锁后拉起守护进程。"""
    log_path = os.path.join(os.path.expanduser("~"), ".termux", "boot", "minebbs-auto.log")
    return (
        "#!/data/data/com.termux/files/usr/bin/sh\n"
        "# 由 minebbs_auto.py autostart enable 生成，重新执行会覆盖\n"
        "termux-wake-lock 2>/dev/null\n"
        "cd %s || exit 1\n"
        "%s minebbs_auto.py daemon start >> %s 2>&1\n"
        % (shlex.quote(app_dir), shlex.quote(python), shlex.quote(log_path))
    )


def _systemd_quote(s):
    """systemd 单元里的路径参数：带空格或特殊字符时用双引号包起来。"""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _systemd_unit(app_dir, python, script_path):
    """Linux systemd 用户服务单元内容。"""
    return (
        "[Unit]\n"
        "Description=MineBBS 金粒管家 (minebbs-auto)\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        "WorkingDirectory=%s\n"
        "ExecStart=%s %s daemon run\n"
        "Restart=on-failure\n"
        "RestartSec=30\n"
        "Environment=PYTHONUNBUFFERED=1\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
        % (_systemd_quote(app_dir), _systemd_quote(python), _systemd_quote(script_path))
    )


def _launchd_plist(script_path, python):
    """macOS launchd LaunchAgent plist 内容（bytes）。"""
    import plistlib
    app_dir = os.path.dirname(script_path)
    return plistlib.dumps({
        "Label": "com.minebbs-auto",
        "ProgramArguments": [python, script_path, "daemon", "run"],
        "WorkingDirectory": app_dir,
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": os.path.join(app_dir, "daemon.log"),
        "StandardErrorPath": os.path.join(app_dir, "daemon.log"),
    })


def _autostart_path(kind):
    """按自启类型返回对应的文件路径：Termux:Boot 脚本、systemd 单元或 launchd plist。"""
    if kind == "termux":
        return os.path.join(os.path.expanduser("~"), ".termux", "boot", "minebbs-auto.sh")
    if kind == "systemd":
        return os.path.join(os.path.expanduser("~"), ".config", "systemd", "user", "minebbs-auto.service")
    if kind == "launchd":
        return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "com.minebbs-auto.plist")
    return ""
