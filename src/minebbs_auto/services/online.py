def online_mode(cfg):
    """取 online.mode 的规范值：只有 'schedule' 走计划模式，其余都当 'always'。"""
    on = cfg.get("online") or {}
    return "schedule" if str(on.get("mode") or "always").strip().lower() == "schedule" else "always"


def _fmt_span(sec):
    """把秒数格式化为简短时长文本：优先显示小时与分钟，其次分钟，最后秒。"""
    sec = max(0, int(round(float(sec))))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    if h:
        return f"{h} 小时" + (f" {m} 分" if m else "")
    if m:
        return f"{m} 分钟"
    return f"{s} 秒"


def _fmt_clock(ts, now=None):
    """时间戳 → 「HH:MM」；不是今天就带上日期（明天 HH:MM / 12-27 08:00）。"""
    if not ts:
        return "—"
    now = time.time() if now is None else float(now)
    dt = datetime.fromtimestamp(float(ts))
    nd = datetime.fromtimestamp(now)
    if dt.date() == nd.date():
        return dt.strftime("%H:%M")
    if (dt.date() - nd.date()).days == 1:
        return "明天 " + dt.strftime("%H:%M")
    return dt.strftime("%m-%d %H:%M")


def online_window(cfg, now=None):
    """根据 online 配置判断此刻该不该在线，并给出当前阶段的时间。

    返回 dict：
      online       bool          此刻是否在线（该不该发心跳）
      mode         "always" | "schedule"
      reason       str           给人看的一句话
      phase_end    float | None  当前阶段（在线段 / 休息段）结束的时间戳
      next_online  float | None  下次上线时间戳（休息段才有）

    schedule 模式以 start_time 为锚点：
      repeat=True   周期 = online_minutes + offline_minutes，循环「上线 → 下线 → 再上线」；
      repeat=False  每天只有 start_time 起 online_minutes 分钟在线，下线后当天不再上。
    """
    on = cfg.get("online") or {}
    now = time.time() if now is None else float(now)
    mode = online_mode(cfg)
    if mode == "always":
        return {"online": True, "mode": mode, "reason": "一直在线（不下线）",
                "phase_end": None, "next_online": None}

    start_min = _min_of(on.get("start_time") or "07:00")
    online_s = max(60.0, float(on.get("online_minutes", 120) or 120) * 60.0)
    offline_s = max(0.0, float(on.get("offline_minutes", 30) or 30) * 60.0)
    repeat = bool(on.get("repeat", True))
    # 锚点：最近一次已经到来的 start_time（今天还没到就取昨天的）
    dt = datetime.fromtimestamp(now)
    anchor = dt.replace(hour=start_min // 60, minute=start_min % 60, second=0, microsecond=0)
    if anchor > dt:
        anchor -= timedelta(days=1)
    elapsed = (dt - anchor).total_seconds()

    if repeat and offline_s <= 0:          # 没有休息时间：从 start_time 起一直在线
        return {"online": True, "mode": mode, "reason": "一直在线（每段休息 0 分钟）",
                "phase_end": None, "next_online": None}

    if repeat:
        period = online_s + offline_s
        pos = elapsed % period
        if pos < online_s:
            end = now + (online_s - pos)
            return {"online": True, "mode": mode,
                    "reason": f"在线中（{_fmt_clock(end, now)} 下线，休息 {_fmt_span(offline_s)} 后再上）",
                    "phase_end": end, "next_online": None}
        nxt = now + (period - pos)
        return {"online": False, "mode": mode,
                "reason": f"下线休息中（{_fmt_clock(nxt, now)} 再上线）",
                "phase_end": nxt, "next_online": nxt}

    # repeat=False：每天只挂一段
    if elapsed < online_s:
        end = (anchor + timedelta(seconds=online_s)).timestamp()
        return {"online": True, "mode": mode,
                "reason": f"在线中（{_fmt_clock(anchor.timestamp(), now)} 上线，"
                          f"{_fmt_clock(end, now)} 下线，今天不再上）",
                "phase_end": end, "next_online": None}
    nxt = (anchor + timedelta(days=1)).timestamp()
    return {"online": False, "mode": mode,
            "reason": f"已下线（{_fmt_clock(nxt, now)} 再上线）",
            "phase_end": nxt, "next_online": nxt}


def next_online_beat(cfg, now=None):
    """下一次心跳的时间戳：now + heartbeat_min~heartbeat_max 分钟，再加 ±jitter 秒抖动。"""
    on = cfg.get("online") or {}
    lo = max(0.5, float(on.get("heartbeat_min", 3) or 3))
    hi = max(lo, float(on.get("heartbeat_max", 6) or 6))
    sec = random.uniform(lo, hi) * 60.0
    jitter = max(0.0, float(on.get("jitter_seconds", 20) or 0))
    if jitter > 0:
        sec += random.uniform(-jitter, jitter)
    now = time.time() if now is None else float(now)
    return now + max(15.0, sec)


def online_due(cfg, state, now=None):
    """判断在线心跳是否到期：开启、处于在线窗口且已到 state.online_next 时返回 True。"""
    on = cfg.get("online") or {}
    if not on.get("enabled", True):
        return False
    now = time.time() if now is None else float(now)
    if not online_window(cfg, now)["online"]:
        return False
    return now >= float(state.get("online_next") or 0)


def do_online_beat(client, cfg, state, now=None):
    """发一次在线心跳：访问 online.paths 里轮到的那个页面，让论坛把这次访问算作在线。

    返回 dict：{ok, path, status, at, next_beat, beats, error?}
      ok=False 只表示「没成功但不算致命」（如 HTTP 非 200），已将
      state['online_next'] 推到 retry_minutes 之后，避免空转。
      被雷池 WAF 拦 / 登录态失效则照常抛 WafBlocked / NotLoggedIn，
      由调用方决定退避并重试。
    """
    on = cfg.get("online") or {}
    paths = [str(p) for p in (on.get("paths") or ["/"]) if str(p).strip()] or ["/"]
    cur = int(state.get("online_cursor") or 0) % len(paths)
    path = paths[cur]

    st, html = client.get(path)
    if is_waf(st, html):
        raise WafBlocked("在线心跳被 WAF 拦截")
    done = time.time() if now is None else float(now)
    if st != 200:
        retry_s = max(1.0, float(on.get("retry_minutes", 10) or 10)) * 60.0
        state["online_next"] = done + retry_s
        return {"ok": False, "path": path, "status": st, "at": done,
                "next_beat": state["online_next"], "beats": int(state.get("online_beats") or 0),
                "error": f"HTTP {st}"}
    # 不登录的游客访问不算账号在线：页面 <html> 标签上有 data-logged-in
    if 'data-logged-in="false"' in html and 'data-logged-in="true"' not in html:
        raise NotLoggedIn("在线心跳时发现登录态失效")

    state["online_cursor"] = (cur + 1) % len(paths)
    state["online_last"] = done
    state["online_beats"] = int(state.get("online_beats") or 0) + 1
    state["online_next"] = next_online_beat(cfg, done)
    return {"ok": True, "path": path, "status": st, "at": done,
            "next_beat": state["online_next"], "beats": state["online_beats"]}


# ---------------------------------------------------------------------------
# 每日总流程（CLI / 面板 / 守护进程 共用）
# ---------------------------------------------------------------------------

def run_daily(cfg, state, emit=None, want_scan=True, want_water=True):
    """每日流程：开场自动任务（VIP 续费）→ 签到 → 红包 → 水楼 → 存银行 → 商店/转账 → 在线心跳。

    「开场自动任务」只在配置里明确打开时才动：
      vip.auto_renew       到期前自动续 VIP（会花金粒，默认关）
      transfer.auto_enabled 自动转账（会花金粒，默认关；在签到后、存银行前检查）
      shop.enabled + auto_bump/auto_highlight 自动顶贴/高亮（默认关，在存银行后检查）
    全部包在 try 里：自动任务出错不会挡住签到、红包这些主流程。
    """
    emit = emit or (lambda s: None)
    rep = {
        "username": None, "signed": False, "sign_earned": 0.0,
        "red_earned": 0.0, "red_claimed": [], "red_scanned": 0,
        "red_timed_out": False, "red_elapsed": 0.0,
        "water": None, "deposited": 0.0, "deposit_after": None,
        "rate": None, "wallet_after": None, "online": None,
        "vip": None, "transfer": None, "shop": None,
        "date": time.strftime("%Y-%m-%d"), "ts": int(time.time()),
    }
    client = MineBBS(cfg)
    html, snap = fetch_home(client)
    rep["username"] = snap.get("username")

    # 开场：VIP 到期前自动续费（在存银行之前判断，避免钱包被清空后不够续）
    if (cfg.get("vip") or {}).get("auto_renew", False):
        try:
            vr = maybe_auto_renew_vip(client, cfg, state, wallet=snap.get("wallet"), on_msg=emit)
            rep["vip"] = vr
            if vr.get("renewed"):
                html, snap = fetch_home(client)
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            emit("VIP 自动续费出错：%s" % str(e)[:60])

    sign_reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
    if snap.get("signed"):
        emit("今日已签到")
    else:
        did, snap = do_signin(client, html, snap)
        rep["signed"] = bool(did)
        rep["sign_earned"] = sign_reward if did else 0.0
        emit(f"签到成功 +{sign_reward:g} 金粒" if did else "今日已签到")
    state["last_signin_date"] = rep["date"]
    state["last_signin_ts"] = int(time.time())
    state["next_signin_check"] = next_signin_check_ts(cfg)

    if want_scan and cfg.get("red_packet", {}).get("enabled", True):
        human_pause(1.0, 3.0)
        rr = scan_red_packets(client, cfg, state, on_msg=emit)
        rep["red_earned"] = rr.get("earned", 0.0)
        rep["red_claimed"] = rr.get("claimed", [])
        rep["red_scanned"] = rr.get("scanned", 0)
        rep["red_timed_out"] = bool(rr.get("timed_out"))
        rep["red_elapsed"] = rr.get("elapsed", 0.0)
        if rr.get("timed_out"):
            emit("红包巡检到时间上限，先收工（本轮%s）" % ("已领 %d 个" % len(rep["red_claimed"]) if rep["red_claimed"] else "没找到红包"))

    if want_water and cfg.get("water_reply", {}).get("enabled", True):
        human_pause(1.0, 2.6)
        try:
            rep["water"] = do_water_reply(client, cfg, state)
            if rep["water"].get("skipped"):
                emit("水楼：" + str(rep["water"].get("reason")))
            elif rep["water"].get("ok"):
                emit("水楼回帖成功")
            else:
                emit("水楼回帖失败：" + str(rep["water"].get("error") or "未知"))
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            rep["water"] = {"ok": False, "error": str(e)}
            emit(f"水楼出错：{e}")

    # 自动转账放在存银行之前：钱包里的闲钱还在，转完再按保留零钱结算
    if (cfg.get("transfer") or {}).get("auto_enabled", False):
        try:
            tr = maybe_auto_transfer(client, cfg, state, on_msg=emit)
            rep["transfer"] = tr
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            emit("自动转账出错：%s" % str(e)[:60])

    if (cfg.get("bank") or {}).get("auto_deposit", True):
        human_pause(0.8, 2.2)
        bk = do_deposit(client, cfg)
        rep["deposited"] = bk.get("deposited", 0.0)
        rep["deposit_after"] = bk.get("deposit_after")
        rep["wallet_after"] = bk.get("wallet_after")
        rep["rate"] = bk.get("rate")
        if rep["deposited"] > 0:
            emit(f"存入银行 {rep['deposited']:,.2f} 金粒")
        else:
            emit("银行：钱包没余额可存")

    # 工具商店自动顶贴 / 高亮（默认关；关了不会发任何购买请求）
    if (cfg.get("shop") or {}).get("enabled", False) and (
            (cfg.get("shop") or {}).get("auto_bump") or (cfg.get("shop") or {}).get("auto_highlight")):
        try:
            sr = maybe_auto_shop(client, cfg, state, on_msg=emit)
            rep["shop"] = sr
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            emit("工具商店自动任务出错：%s" % str(e)[:60])

    # 在线时长挂机：发一次心跳（失败不影响当天其他结果）
    if (cfg.get("online") or {}).get("enabled", True) and online_window(cfg)["online"]:
        human_pause(0.5, 1.5)
        try:
            bt = do_online_beat(client, cfg, state)
            rep["online"] = bool(bt.get("ok"))
            if bt.get("ok"):
                emit(f"在线心跳 ✓（{bt.get('path')}）")
            else:
                emit(f"在线心跳失败：{bt.get('error') or bt.get('status')}")
        except Exception as e:  # noqa
            rep["online"] = False
            emit(f"在线心跳没成：{e}")

    client.sync_cookies()
    if rep.get("wallet_after") is None:
        rep["wallet_after"] = snap.get("wallet")
    state["last_daily"] = time.time()
    state["last_daily_date"] = rep["date"]
    append_history({
        "ts": rep["ts"], "date": rep["date"],
        "signed": rep["signed"], "red_earned": rep["red_earned"],
        "deposited": rep["deposited"], "deposit_after": rep["deposit_after"],
        "water": bool(rep["water"] and rep["water"].get("ok")),
        "vip_renewed": bool(rep.get("vip") and rep["vip"].get("renewed")),
        "transferred": bool(rep.get("transfer") and rep["transfer"].get("ok")),
    })
    return rep
