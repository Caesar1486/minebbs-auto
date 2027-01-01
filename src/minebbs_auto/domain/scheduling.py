def normalize_hhmm(text):
    """把「8:5」「08:05」这类时间规范成 HH:MM；不是合法时刻返回空串。"""
    m = re.match(r"^\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*$", str(text or ""))
    if not m:
        return ""
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return ""
    return "%02d:%02d" % (h, mi)


def _min_of(hhmm):
    """「07:30」→ 450（从 0 点起的分钟数）；解析失败返回 0。"""
    norm = normalize_hhmm(hhmm)
    if not norm:
        return 0
    h, m = norm.split(":")
    return int(h) * 60 + int(m)


def next_signin_check_ts(cfg, base=None):
    """下一次零点前兜底签到检查的时间戳。

    signin.before_midnight 关闭时返回 0。fallback_time 默认 23:10，解析失败
    时按默认值处理，最晚截到 23:55；今天该时刻还没到就排今天，过了排明天。
    """
    sg = cfg.get("signin") or {}
    if not sg.get("before_midnight", True):
        return 0
    raw = normalize_hhmm(sg.get("fallback_time", "23:10")) or "23:10"
    mins = min(_min_of(raw), 23 * 60 + 55)
    now = base or datetime.now()
    target = now.replace(hour=mins // 60, minute=mins % 60,
                         second=random.randint(0, 59), microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()

