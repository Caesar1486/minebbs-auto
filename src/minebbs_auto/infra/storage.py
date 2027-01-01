_RUNTIME = {
    "pause_scale": 1.0,
    "typing_min": 0.16,
    "typing_max": 0.32,
    "typing_cap": 14.0,
    "log_max_bytes": 2 * 1024 * 1024,
    "history_max_lines": 5000,
}


def _rt(key, default):
    """读 _RUNTIME 里的一项；没设置过就用 default。"""
    v = _RUNTIME.get(key)
    return default if v is None else v


def apply_runtime_config(cfg):
    """把配置里的节奏、打字与日志参数写入 _RUNTIME 缓存。

    读取 human.pause_scale / typing_min / typing_max / typing_cap 与
    logging.max_bytes / history_max_lines，对越界值做下限钳制；
    解析失败时保留原值，不抛出异常。
    """
    h = cfg.get("human") or {}
    lg = cfg.get("logging") or {}
    try:
        _RUNTIME["pause_scale"] = max(0.0, float(h.get("pause_scale", 1.0)))
        _RUNTIME["typing_min"] = max(0.0, float(h.get("typing_min", 0.16)))
        _RUNTIME["typing_max"] = max(0.0, float(h.get("typing_max", 0.32)))
        _RUNTIME["typing_cap"] = max(1.0, float(h.get("typing_cap", 14.0)))
        _RUNTIME["log_max_bytes"] = max(0, int(lg.get("max_bytes", 2 * 1024 * 1024)))
        _RUNTIME["history_max_lines"] = max(0, int(lg.get("history_max_lines", 5000)))
    except Exception:
        pass


def migrate_config(data):
    """把旧版配置迁到新结构（原地改，返回 data）。

    v2.0.0 及之前把 auto_deposit / deposit_reserve 放在顶层，现在收进 bank 分组；
    旧值会原样带过去，用户设置不丢。
    """
    if not isinstance(data, dict):
        return {}
    if "auto_deposit" in data or "deposit_reserve" in data:
        bank = data.get("bank")
        if not isinstance(bank, dict):
            bank = {}
            data["bank"] = bank
        for k in ("auto_deposit", "deposit_reserve"):
            if k in data:
                bank.setdefault(k, data.pop(k))
    # v2.6.17 起把红包搜索词扩到 24 个、标题过滤词扩到 21 个；只迁移仍保持
    # 旧默认值（v2.6.15 的 4/2 词或 v2.6.16 的 9/6 词）的配置，用户自己改过
    # 的关键词原样保留。
    rp = data.get("red_packet")
    if isinstance(rp, dict):
        kws = rp.get("keywords")
        if kws in (["红包", "发红包", "抢红包", "金粒红包"],
                   ["红包", "发红包", "抢红包", "金粒红包", "发金粒", "送金粒", "领金粒", "金粒", "福利"]):
            rp["keywords"] = list(DEFAULT_CONFIG["red_packet"]["keywords"])
        tkws = rp.get("title_keywords")
        if tkws in (["红包", "福利"],
                    ["红包", "福利", "金粒", "发金粒", "送金粒", "领金粒"]):
            rp["title_keywords"] = list(DEFAULT_CONFIG["red_packet"]["title_keywords"])
        if rp.get("forum_total_pages") == 40:
            rp["forum_total_pages"] = 125
    return data

DEFAULT_STATE = {
    "next_daily": 0,
    "next_scan": 0,
    "last_daily": 0,
    "last_daily_date": "",
    "last_signin_date": "",
    "last_signin_ts": 0,
    "next_signin_check": 0,
    "last_scan": 0,
    "water_dates": [],
    "water_last": 0,
    "water_used": [],
    "online_last": 0,          # 上次在线心跳的时间戳
    "online_next": 0,          # 下次在线心跳的时间戳（0 = 马上）
    "online_beats": 0,         # 累计心跳次数
    "online_cursor": 0,        # 心跳访问路径的游标（轮流访问 online.paths）
    "red_checked": {},
    "red_claimed": [],
    "red_queue": [],
    "search_cursor": 0,
    "forum_cursor": 1,
    "vip_auto_last_date": "",
    "vip_last_renew": 0,
    "shop_attempts": {},
    "transfer_today": {"date": "", "count": 0, "cursor": 0},
    "last_error": "",
}


def _deep_merge(base, over):
    """递归合并两个字典：over 覆盖 base，返回新对象（不改动原字典）。

    base 里有、over 里没有的键保留；两边都是字典时继续往下合并。
    """
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _file_mode(path):
    """返回文件权限的三位八进制字符串（如 `600`）；文件不存在或读不到返回空串。"""
    try:
        return "%03o" % (os.stat(path).st_mode & 0o777)
    except OSError:
        return ""


def _mode_too_open(mode):
    """POSIX 下判断权限是否对组 / 其他用户开放；Windows 不做权限位判断。"""
    if os.name == "nt" or not mode:
        return False
    try:
        return bool(int(mode, 8) & 0o077)
    except ValueError:
        return False


def _json_file_state(path):
    """检查一个 JSON 对象文件的状态，供 doctor 自检使用。

    返回字典：`exists` 是否存在、`valid` 顶层是否为可解析的 JSON 对象、
    `error` 解析错误文本、`mode` 三位八进制权限字符串。
    """
    info = {"exists": os.path.exists(path), "valid": True, "error": "", "mode": ""}
    if not info["exists"]:
        return info
    info["mode"] = _file_mode(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            info["valid"] = False
            info["error"] = "顶层不是 JSON 对象"
    except Exception as e:  # noqa
        info["valid"] = False
        info["error"] = str(e)
    return info


def _backup_broken_config():
    """config.json 解析失败时复制到 `config.json.bak`（权限 600），返回备份路径。"""
    if not os.path.exists(CONFIG_PATH):
        return ""
    bak = CONFIG_PATH + ".bak"
    try:
        shutil.copyfile(CONFIG_PATH, bak)
        if os.name != "nt":
            try:
                os.chmod(bak, 0o600)
            except OSError:
                pass
        return bak
    except OSError:
        return ""


def load_config(quiet=False):
    """读取 config.json，与 DEFAULT_CONFIG 深合并并刷新运行时参数。

    参数：
        quiet: 为 True 时不打印解析失败提示，由 doctor 等调用方统一汇总。
    返回：
        dict：完整配置。文件不存在时返回默认配置；字段缺失时用默认值补齐；
        旧版顶层键先经过 migrate_config() 迁移到 bank 分组。
    异常与副作用：
        文件损坏或不是 JSON 对象时，将原文件备份为 config.json.bak 后回退
        默认配置；读取成功时若 POSIX 权限宽于 0600 会自动收紧。
    """
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {}
            cfg = _deep_merge(cfg, migrate_config(data))
            # 旧版本可能把 config.json 写成 644；文件包含 Cookie，读取时收紧为 600
            try:
                if os.name != "nt" and (os.stat(CONFIG_PATH).st_mode & 0o077):
                    os.chmod(CONFIG_PATH, 0o600)
            except OSError:
                pass
        except Exception as e:  # noqa
            bak = _backup_broken_config()
            if not quiet:
                extra = ("（已备份到 %s）" % os.path.basename(bak)) if bak else ""
                say(f"config.json 读不出来，用默认配置：{e}{extra}")
    apply_runtime_config(cfg)
    return cfg


def _private_write(tmp, path):
    """将临时文件设为 0600 后原子替换到目标路径。

    config.json 含 Cookie，state.json 含账号运行数据，两者都通过这里落盘。
    替换由 os.replace 完成，同目录内原子生效；Windows 上 chmod 失败不影响替换。
    """
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, path)


def save_config(cfg):
    """保存配置并刷新运行时参数。

    先写入同目录的 config.json.tmp，再经 _private_write() 设为 0600 并原子替换
    config.json；最后调用 apply_runtime_config()，让人工、打字体、日志等全局
    参数立即生效。写入失败会抛出 OSError，由调用方决定是否提示。
    """
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    _private_write(tmp, CONFIG_PATH)
    apply_runtime_config(cfg)


def _claim_ts(item):
    """读取红包领取记录的时间戳：新版写 ts，旧记录写 time，两种字段均兼容。"""
    if not isinstance(item, dict):
        return 0.0
    for key in ("ts", "time"):
        try:
            v = float(item.get(key) or 0)
            if v:
                return v
        except (TypeError, ValueError):
            pass
    return 0.0


def red_claim_summary(state, now=None):
    """统计 state.red_claimed 的今日、近 7 天与累计红包记录。

    返回 {today_count, today_amount, week_count, week_amount, total_count, total_amount}；
    金额按记录 amount 累加，时间兼容 ts 与旧字段 time。
    """
    now = time.time() if now is None else float(now)
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    week_cut = now - 7 * 86400
    out = {"today_count": 0, "today_amount": 0.0, "week_count": 0,
           "week_amount": 0.0, "total_count": 0, "total_amount": 0.0}
    for item in state.get("red_claimed") or []:
        if not isinstance(item, dict):
            continue
        try:
            amt = float(item.get("amount") or 0)
        except (TypeError, ValueError):
            amt = 0.0
        ts = _claim_ts(item)
        out["total_count"] += 1
        out["total_amount"] = round(out["total_amount"] + amt, 2)
        if ts and time.strftime("%Y-%m-%d", time.localtime(ts)) == today:
            out["today_count"] += 1
            out["today_amount"] = round(out["today_amount"] + amt, 2)
        if ts and ts >= week_cut:
            out["week_count"] += 1
            out["week_amount"] = round(out["week_amount"] + amt, 2)
    return out


def load_state():
    """读 state.json；文件不存在或损坏时用 DEFAULT_STATE。

    与默认状态递归合并：旧文件缺少的顶层字段和嵌套字段补上默认值，
    已有字段（包括旧版留下的额外字段）原样保留；red_claimed 里只有
    time 没有 ts 的旧记录会补上 ts，供统计和界面读取。
    """
    st = copy.deepcopy(DEFAULT_STATE)
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                st = _deep_merge(DEFAULT_STATE, data)
        except Exception:
            pass
    for item in st.get("red_claimed") or []:
        if isinstance(item, dict) and not item.get("ts"):
            ts = _claim_ts(item)
            if ts:
                item["ts"] = ts
    return st


def save_state(state):
    """保存运行状态。

    将 state 写入同目录的 state.json.tmp，经 _private_write() 设为 0600 后原子
    替换 state.json。状态文件用于跨进程恢复调度，写盘失败不会中断当前流程，
    因此这里捕获全部异常并忽略。
    """
    tmp = STATE_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        _private_write(tmp, STATE_PATH)
    except Exception:
        pass


def append_history(rec):
    """向 history.jsonl 追加一条 JSON 记录。

    追加完成后按 logging.history_max_lines 截断，只保留最新的 N 行（0 表示
    不限）。历史记录属于辅助信息，写盘或截断失败均静默忽略，不影响已完成的
    论坛操作。
    """
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        max_lines = int(_rt("history_max_lines", 5000) or 0)
        if max_lines > 0:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                lines = f.readlines()
            if len(lines) > max_lines:
                with open(HISTORY_PATH, "w", encoding="utf-8") as f:
                    f.writelines(lines[-max_lines:])
    except Exception:
        pass


def record_manual_event(action, ok, summary, **fields):
    """把一次手动写操作追加到 history.jsonl。

    action 是 shop_buy / vip_renew / transfer / withdraw 之一；ok 记录操作
    是否成功；summary 是 history 命令显示的一行摘要；其余字段原样写入，
    例如商品 ID、数量、金额、币种、错误原因。写历史失败由 append_history
    静默处理，不影响已经完成的论坛操作。
    """
    now = time.time()
    rec = {
        "ts": now,
        "date": time.strftime("%Y-%m-%d", time.localtime(now)),
        "kind": "manual",
        "action": action,
        "ok": bool(ok),
        "summary": str(summary or ""),
    }
    rec.update(fields)
    append_history(rec)


def record_shop_buy(r, item_id, qty):
    """记录一次手动商店购买（成功或失败）及其金额、币种和结果消息。"""
    name = r.get("item") or ("商品 %s" % item_id)
    cost = r.get("cost")
    if cost is None:
        cost = r.get("price")
    if cost is not None:
        try:
            cost = float(cost)
        except (TypeError, ValueError):
            cost = None
    cur = str(r.get("currency") or "")
    if cost is not None:
        summary = "%s × %d，%s %s" % (name, qty, fmt_money(cost), cur)
    else:
        summary = "%s × %d" % (name, qty)
    record_manual_event("shop_buy", bool(r.get("ok")), summary,
                        item_id=item_id, item=name, quantity=qty,
                        cost=cost, currency=cur,
                        message=str(r.get("message") or ""))


def record_vip_renew(r, plan="", cost=None):
    """记录一次手动 VIP 续费（成功或失败）；dry-run 不应调用本函数。"""
    plan = str(r.get("plan") or plan or "VIP")
    if cost is None:
        cost = r.get("cost")
    if cost is not None:
        try:
            cost = float(cost)
        except (TypeError, ValueError):
            cost = None
    if cost is not None:
        summary = "续费 %s，%s 金粒" % (plan, fmt_money(cost))
    else:
        summary = "续费 %s" % plan
    record_manual_event("vip_renew", bool(r.get("renewed")), summary,
                        plan=plan, cost=cost, currency="金粒",
                        message=str(r.get("reason") or ""))


def record_transfer(to_user, amount, r):
    """记录一次手动转账（成功或失败）。

    参数：
        to_user: 收款用户名。
        amount: 转账金额；无法转成 float 时原样保存。
        r: do_transfer() 的结果字典，读取 ok 和 message 字段。
    写入字段：action=transfer、to、amount、currency=金粒、message、summary。
    """
    try:
        amt = float(amount)
        summary = "给 %s 转账 %s 金粒" % (to_user, fmt_money(amt))
    except (TypeError, ValueError):
        amt = amount
        summary = "给 %s 转账 %s 金粒" % (to_user, amount)
    record_manual_event("transfer", bool(r.get("ok")), summary,
                        to=str(to_user), amount=amt, currency="金粒",
                        message=str(r.get("message") or ""))


def record_withdraw(amount, r):
    """记录一次手动取款（成功或失败）；dry-run 不应调用本函数。"""
    try:
        amt = float(amount)
        summary = "取款 %s 金粒" % fmt_money(amt)
    except (TypeError, ValueError):
        amt = amount
        summary = "取款 %s 金粒" % amount
    ok = (not r.get("skipped")) and float(r.get("withdrawn") or 0) > 0
    record_manual_event("withdraw", ok, summary,
                        amount=amt, withdrawn=float(r.get("withdrawn") or 0),
                        currency="金粒", wallet_after=r.get("wallet_after"),
                        deposit_after=r.get("deposit_after"),
                        message=str(r.get("reason") or ""))


def _manual_spend_text(recs):
    """按币种汇总手动记录金额，返回「金额 币种」文本；没有金额返回 0。"""
    totals = {}
    for r in recs:
        cur = str(r.get("currency") or "金粒")
        val = r.get("cost")
        if val is None:
            val = r.get("amount")
        try:
            val = float(val or 0)
        except (TypeError, ValueError):
            val = 0.0
        if val:
            totals[cur] = totals.get(cur, 0.0) + val
    if not totals:
        return "0"
    return " · ".join("%s %s" % (fmt_money(v), k) for k, v in totals.items())


def load_history(n=5):
    """读 history.jsonl 最后 n 行，坏行直接跳过。"""
    out = []
    try:
        if os.path.exists(HISTORY_PATH):
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                for line in f.readlines()[-n:]:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
    except Exception:
        pass
    return out
