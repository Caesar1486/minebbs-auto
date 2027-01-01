def _read_pid():
    """读 daemon.pid；读不到 / 不是数字返回 None。"""
    try:
        with open(PID_PATH) as f:
            return int(f.read().strip())
    except Exception:
        return None


def _pid_ok(pid):
    """检查 PID 对应进程是否存活；Windows 用 OpenProcess + GetExitCodeProcess，POSIX 用 kill(pid, 0)。"""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        # Windows 的 os.kill(pid, 0) 会调 TerminateProcess 直接把进程杀掉，探活得走 OpenProcess
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            OpenProcess = kernel32.OpenProcess
            OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            OpenProcess.restype = ctypes.c_void_p
            GetExitCodeProcess = kernel32.GetExitCodeProcess
            GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            CloseHandle = kernel32.CloseHandle
            CloseHandle.argtypes = [ctypes.c_void_p]
            h = OpenProcess(0x1000, 0, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                if not GetExitCodeProcess(h, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                CloseHandle(h)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def daemon_status():
    """汇总守护进程状态：是否在跑、PID、下次每日 / 巡检时间、上次错误。"""
    pid = _read_pid()
    running = _pid_ok(pid)
    st = load_state()
    return {
        "running": bool(running),
        "pid": pid if running else None,
        "next_daily": st.get("next_daily"),
        "next_scan": st.get("next_scan"),
        "next_signin_check": st.get("next_signin_check"),
        "last_daily": st.get("last_daily"),
        "last_signin_date": st.get("last_signin_date") or "",
        "last_error": st.get("last_error") or "",
    }






def _d_get(cfg, key, default):
    """读 daemon 分组里的一项，缺省用 default。"""
    v = (cfg.get("daemon") or {}).get(key)
    return default if v is None else v


def next_daily_ts(cfg, base=None):
    """在时间窗里挑一个像人的时间，返回时间戳。

    默认：正态分布，中心在窗口 40% 处（daily_center），
    标准差 = 窗口长度 × 0.2（daily_sigma_ratio），截断在窗口内。
    """
    d = cfg.get("daemon", {})
    a = _min_of(d.get("window_start", "07:30"))
    b = _min_of(d.get("window_end", "11:30"))
    if b <= a:
        b = a + 240
    dc = d.get("daily_center")
    center = min(max(0.4 if dc is None else float(dc), 0.0), 1.0)
    mid = a + (b - a) * center
    dr = d.get("daily_sigma_ratio")
    ratio = 0.2 if dr is None else float(dr)
    sd = max(10.0, (b - a) * ratio)
    t = mid
    for _ in range(50):
        t = random.gauss(mid, sd)
        if a <= t <= b:
            break
    t = int(min(max(t, a), b - 1))
    now = base or datetime.now()
    target = now.replace(hour=t // 60, minute=t % 60, second=random.randint(0, 59), microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()




def prepare_signin_check(cfg, state, now=None):
    """守护启动时安排兜底签到：今天还没记录就尽快补签，否则排下一个兜底时刻。

    只看 state 里的 last_signin_date，真正的签到状态由 run_signin_catchup
    请求首页确认；before_midnight 关闭时把 next_signin_check 置 0。
    """
    now = time.time() if now is None else float(now)
    sg = cfg.get("signin") or {}
    if not sg.get("before_midnight", True):
        state["next_signin_check"] = 0
        return 0
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    nxt = float(state.get("next_signin_check") or 0)
    if state.get("last_signin_date") != today:
        state["next_signin_check"] = now + random.randint(3, 8)
    elif not nxt or nxt < now - 60:
        state["next_signin_check"] = next_signin_check_ts(
            cfg, base=datetime.fromtimestamp(now))
    return state["next_signin_check"]


def run_signin_catchup(cfg, state, emit=None):
    """零点前兜底签到：当天还没签就补签一次。

    守护进程启动时若今天没有签到记录会立即调用，每天 fallback_time 再核对
    一次。以首页「今日签到已完成」为准：已签只记状态；未签提交签到表单并
    把结果写入 last_signin_date / last_signin_ts，同时在历史记录里追加一条
    带 catchup 标记的签到记录。WAF 与登录态异常原样上抛给调用方退避。
    """
    emit = emit or (lambda s: None)
    today = time.strftime("%Y-%m-%d")
    reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
    client = MineBBS(cfg)
    html, snap = fetch_home(client)
    now = int(time.time())
    if snap.get("signed"):
        state["last_signin_date"] = today
        state["last_signin_ts"] = now
        emit("兜底签到：今日已签到")
        client.sync_cookies()
        return {"checked": True, "already": True, "signed": False,
                "earned": 0.0, "wallet": snap.get("wallet"),
                "sign_count": snap.get("sign_count")}
    did, snap = do_signin(client, html, snap)
    state["last_signin_date"] = today
    state["last_signin_ts"] = now
    client.sync_cookies()
    if did:
        append_history({
            "ts": now, "date": today, "signed": True, "red_earned": 0.0,
            "deposited": 0.0, "deposit_after": None, "water": False,
            "vip_renewed": False, "transferred": False, "catchup": True,
        })
        emit(f"零点前补签成功 +{reward:g} 金粒 · 钱包 {fmt_money(snap.get('wallet'))}")
        return {"checked": True, "already": False, "signed": True,
                "earned": reward, "wallet": snap.get("wallet"),
                "sign_count": snap.get("sign_count")}
    return {"checked": True, "already": True, "signed": False,
            "earned": 0.0, "wallet": snap.get("wallet"),
            "sign_count": snap.get("sign_count")}


def next_scan_ts(cfg, base=None):
    """下一次红包巡检时间：现在 + scan_min~scan_max 分钟随机。

    落在 quiet_start~quiet_end 静默段里就顺延到静默结束后
    quiet_jitter_min~quiet_jitter_max 分钟再开始。
    静默段可以跨午夜（如 23:00–07:00）；起止设成相同时间表示不设静默段。
    """
    d = cfg.get("daemon", {})
    lo = int(d.get("scan_min_minutes", 45) or 45)
    hi = int(d.get("scan_max_minutes", 110) or 110)
    now = base or datetime.now()
    t = now + timedelta(minutes=random.uniform(lo, max(hi, lo + 1)))
    qa = _min_of(d.get("quiet_start", "00:30"))
    qb = _min_of(d.get("quiet_end", "07:00"))
    m = t.hour * 60 + t.minute
    if qa == qb:                       # 起止相同 = 不设静默段
        in_quiet = False
    elif qa < qb:                      # 同一天内，如 00:30–07:00
        in_quiet = qa <= m < qb
    else:                              # 跨午夜，如 23:00–07:00
        in_quiet = m >= qa or m < qb
    if in_quiet:
        jmin = max(0, int(d.get("quiet_jitter_min", 3) or 0))
        jmax = max(jmin, int(d.get("quiet_jitter_max", 25) or 0))
        t = t.replace(hour=qb // 60, minute=qb % 60, second=random.randint(0, 59)) \
            + timedelta(minutes=random.randint(jmin, jmax))
        if t <= now:
            t += timedelta(days=1)
    return t.timestamp()


def daemon_log(msg):
    """往 daemon.log 追加一行；超过 logging.max_bytes 先轮转成 daemon.log.1。"""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        max_bytes = int(_rt("log_max_bytes", 2 * 1024 * 1024) or 0)
        if max_bytes > 0 and os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > max_bytes:
            try:
                os.replace(LOG_PATH, LOG_PATH + ".1")
            except Exception:
                pass
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def daemon_run():
    """守护进程主体（`daemon run` 与 daemon_start 拉起的子进程都执行它）。

    启动阶段：
        检查是否已有存活实例，写入 daemon.pid，清理遗留的 daemon.stop，
        加载配置与状态；缺少或已过期的 next_daily / next_scan 按配置重排；
        通过 prepare_signin_check 安排零点前兜底签到：今天还没签到记录就
        几秒内补签一次，否则排到下一个 fallback_time。
    循环阶段：
        每 tick_seconds 秒比较一次时间戳：到 next_daily 执行每日流程，到
        next_signin_check 核对并补签（当天已签跳过网络请求），到
        next_scan 巡检红包，并按 online 配置发送在线心跳。
    异常处理：
        WAF、登录态失效与普通异常分别记录日志并写入 state.last_error，按
        配置的退避时间推后下一次任务；收到 daemon.stop 信号或 SIGTERM 后
        清理 PID 文件并退出。
    返回：
        int：已有存活实例时返回 1，正常退出返回 0。
    """
    pid0 = _read_pid()
    if pid0 and pid0 != os.getpid() and _pid_ok(pid0):
        return 1
    with open(PID_PATH, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass
    cfg = load_config()
    state = load_state()
    now = time.time()
    if not state.get("next_daily") or float(state["next_daily"]) < now - 60:
        state["next_daily"] = next_daily_ts(cfg)
    if not state.get("next_scan") or float(state["next_scan"]) < now - 60:
        fmin = max(0, int(_d_get(cfg, "first_scan_min_sec", 25)))
        fmax = max(fmin, int(_d_get(cfg, "first_scan_max_sec", 90)))
        state["next_scan"] = now + random.randint(fmin, fmax)
    prepare_signin_check(cfg, state, now=now)
    save_state(state)
    daemon_log(f"守护进程启动 pid={os.getpid()} · 下次每日 {fmt_ts(state['next_daily'])}")
    if state.get("next_signin_check"):
        daemon_log(f"零点前兜底签到已开启 · 下次核对 {fmt_ts(state['next_signin_check'])}")
    if (cfg.get("online") or {}).get("enabled", True):
        daemon_log("在线挂机已开启 · " + online_window(cfg, now)["reason"])
    try:
        while True:
            if os.path.exists(STOP_PATH):
                daemon_log("收到停止信号，退出")
                break
            now = time.time()
            try:
                cfg = load_config()
                if now >= float(state.get("next_daily") or 0):
                    daemon_log("—— 每日任务开始 ——")
                    try:
                        rep = run_daily(cfg, state, emit=daemon_log)
                        daemon_log(
                            f"每日任务完成：签到{'成功' if rep['signed'] else '已签'} · "
                            f"红包 +{rep['red_earned']:.2f} · 存 {rep['deposited']:.2f} · "
                            f"存款 {fmt_money(rep['deposit_after'])}"
                        )
                        state["next_daily"] = next_daily_ts(cfg)
                        state["next_scan"] = next_scan_ts(cfg)
                        state["next_signin_check"] = next_signin_check_ts(cfg)
                        state["last_error"] = ""
                    except Exception:
                        state["next_daily"] = time.time() + 60 * float(_d_get(cfg, "retry_daily_minutes", 60))
                        raise
                elif now >= float(state.get("next_signin_check") or 0):
                    today = time.strftime("%Y-%m-%d")
                    if state.get("last_signin_date") == today:
                        daemon_log("兜底签到：今日已签，跳过")
                        state["next_signin_check"] = next_signin_check_ts(cfg)
                    else:
                        try:
                            rs = run_signin_catchup(cfg, state, emit=daemon_log)
                            daemon_log(
                                "兜底签到完成：%s · 累计 %s 次 · 钱包 %s" % (
                                    "补签 +%g" % rs.get("earned", 0) if rs.get("signed") else "今日已签",
                                    rs.get("sign_count", "?"), fmt_money(rs.get("wallet"))))
                            state["next_signin_check"] = next_signin_check_ts(cfg)
                            state["last_error"] = ""
                        except WafBlocked:
                            raise
                        except NotLoggedIn:
                            raise
                        except Exception as e:  # noqa
                            state["next_signin_check"] = time.time() + 10 * 60
                            daemon_log("兜底签到出错：" + str(e)[:80])
                            raise
                elif now >= float(state.get("next_scan") or 0) and cfg.get("red_packet", {}).get("enabled", True):
                    try:
                        client = MineBBS(cfg)
                        rr = scan_red_packets(client, cfg, state, on_msg=daemon_log)
                        client.sync_cookies()
                        tail = " · 到 %gs 上限收工" % float((cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0) if rr.get("timed_out") else ""
                        daemon_log(
                            f"红包巡检：翻 {rr.get('scanned', 0)} 帖 · 领到 "
                            f"{len(rr.get('claimed', []))} 个 · +{rr.get('earned', 0):.2f} 金粒 · 用时 {rr.get('elapsed', 0)}s" + tail
                            + ("" if rr.get("claimed") else ("（本轮没有红包）" if rr.get("timed_out") else ""))
                        )
                        # 巡检后按 auto_deposit 把钱包闲钱存银行
                        if (cfg.get("bank") or {}).get("auto_deposit", True):
                            try:
                                bk = do_deposit(client, cfg)
                                client.sync_cookies()
                                if bk.get("deposited", 0) > 0:
                                    daemon_log(
                                        f"闲钱存银行：+{bk['deposited']:.2f} 金粒 · "
                                        f"存款 {fmt_money(bk.get('deposit_after'))} · 钱包 {fmt_money(bk.get('wallet_after'))}"
                                    )
                            except Exception as e:  # noqa
                                daemon_log("闲钱存银行没成：" + str(e)[:60])
                        state["last_scan"] = time.time()
                        state["next_scan"] = next_scan_ts(cfg)
                        state["last_error"] = ""
                    except Exception:
                        state["next_scan"] = time.time() + 60 * float(_d_get(cfg, "retry_scan_minutes", 30))
                        raise

                # 在线时长挂机：到点就发一次心跳，和每日 / 巡检互不干扰
                if online_due(cfg, state, now):
                    online_cfg = cfg.get("online") or {}
                    try:
                        client = MineBBS(cfg)
                        bt = do_online_beat(client, cfg, state, now=now)
                        client.sync_cookies()
                        if bt.get("ok"):
                            daemon_log(
                                f"在线心跳 ✓ {bt['path']} · 累计 {bt['beats']} 次 · "
                                f"下次 {_fmt_clock(bt['next_beat'])}"
                            )
                        else:
                            daemon_log(f"在线心跳失败：{bt.get('error')}（{bt.get('path')}）")
                    except WafBlocked:
                        # 推后心跳时间再抛给外层统一处理（避免每个 tick 都撞 WAF）
                        mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                        state["online_next"] = time.time() + 60 * mins
                        raise
                    except NotLoggedIn:
                        mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                        state["online_next"] = time.time() + 60 * mins
                        raise
                    except Exception as e:  # noqa
                        mins = float(online_cfg.get("retry_minutes", 10) or 10)
                        state["online_next"] = time.time() + 60 * mins
                        daemon_log(f"✗ 在线心跳出错：{e}")
                save_state(state)
            except WafBlocked:
                mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                daemon_log(f"✗ 被雷池 WAF 拦住，{mins:g} 分钟后再试（更新 Cookie 就能恢复）")
                state["last_error"] = "waf：Cookie 里的 sl_* 过期"
                state["next_daily"] = time.time() + 60 * mins
                state["next_scan"] = time.time() + 60 * mins
                state["next_signin_check"] = time.time() + 60 * mins
                state["online_next"] = time.time() + 60 * mins
                save_state(state)
            except NotLoggedIn:
                mins = float(_d_get(cfg, "auth_retry_minutes", 30))
                daemon_log(f"✗ 登录态失效，{mins:g} 分钟后再试（更新 Cookie 就能恢复）")
                state["last_error"] = "login：Cookie 失效"
                state["next_daily"] = time.time() + 60 * mins
                state["next_scan"] = time.time() + 60 * mins
                state["next_signin_check"] = time.time() + 60 * mins
                state["online_next"] = time.time() + 60 * mins
                save_state(state)
            except Exception as e:  # noqa
                daemon_log(f"✗ 出错：{e}")
                state["last_error"] = str(e)[:120]
                save_state(state)
            time.sleep(max(1.0, float(_d_get(cfg, "tick_seconds", 10) or 10)))
    finally:
        try:
            os.remove(PID_PATH)
        except Exception:
            pass
        daemon_log("守护进程已退出")
    return 0


def daemon_start():
    """在后台拉起守护进程并等待其就绪。

    先检查 daemon.pid 对应的进程是否存活，已运行则直接返回 0。清理
    daemon.stop 后以脱离终端的方式启动 `daemon run`：POSIX 使用
    start_new_session，Windows 优先 pythonw.exe + DETACHED_PROCESS。
    子进程标准输出和错误追加到 daemon.log，父进程立即关闭日志句柄。
    启动后按 daemon.start_timeout_seconds 轮询 PID 文件，就绪则打印 PID、
    下次每日任务与下次巡检时间并返回 0；超时返回 1 并提示查看日志。
    """
    pid = _read_pid()
    if pid and _pid_ok(pid):
        say(f"守护进程已经在跑了（pid {pid}）")
        return 0
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    logf = open(LOG_PATH, "a", encoding="utf-8")
    cmd = [sys.executable, os.path.abspath(__file__), "daemon", "run"]
    popen_kw = {}
    if os.name == "nt":
        # Windows 下用 pythonw.exe 脱离控制台；关掉安装窗口后守护继续跑
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if os.path.exists(pyw):
            cmd[0] = pyw
        popen_kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        popen_kw["start_new_session"] = True
    try:
        subprocess.Popen(
            cmd,
            stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=env, cwd=APP_DIR, **popen_kw,
        )
    finally:
        # 子进程已经继承日志 fd，父进程这份要关掉，否则每次 start 漏一个句柄
        try:
            logf.close()
        except Exception:
            pass
    wait = max(1.0, float(_d_get(load_config(), "start_timeout_seconds", 6) or 6))
    for _ in range(max(1, int(wait / 0.3))):
        time.sleep(0.3)
        if _pid_ok(_read_pid()):
            break
    ds = daemon_status()
    if ds["running"]:
        say(f"✓ 守护进程已启动（pid {ds['pid']}）")
        say(f"  下次每日任务  {fmt_ts(ds['next_daily'])}")
        say(f"  下次红包巡检  {fmt_ts(ds['next_scan'])}")
        say(f"  日志  {LOG_PATH}")
        return 0
    say(f"✗ 没起来，看日志：{LOG_PATH}")
    return 1


def daemon_stop():
    """优雅停止守护进程。

    先确认 PID 对应进程存活；未运行时清理残留 daemon.pid 并返回 0。
    运行中时写入 daemon.stop 作为停止信号，在 daemon.stop_timeout_seconds
    内每 0.5 秒检查进程是否退出；超时后发送 SIGTERM 兜底。最后删除
    daemon.pid 与 daemon.stop，保证状态文件不残留。
    """
    pid = _read_pid()
    if not (pid and _pid_ok(pid)):
        say("守护进程没在跑")
        try:
            if os.path.exists(PID_PATH):
                os.remove(PID_PATH)
        except Exception:
            pass
        return 0
    try:
        with open(STOP_PATH, "w") as f:
            f.write("stop")
    except Exception:
        pass
    wait = max(1.0, float(_d_get(load_config(), "stop_timeout_seconds", 12) or 12))
    for _ in range(max(1, int(wait / 0.5))):
        time.sleep(0.5)
        if not _pid_ok(pid):
            break
    if _pid_ok(pid):
        try:
            os.kill(pid, 15)
        except Exception:
            pass
        time.sleep(0.4)
    try:
        os.remove(PID_PATH)
    except Exception:
        pass
    try:
        if os.path.exists(STOP_PATH):
            os.remove(STOP_PATH)
    except Exception:
        pass
    say("✓ 守护进程已停止")
    return 0
