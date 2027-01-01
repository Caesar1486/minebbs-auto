def _pick_bank_amount_field(fields):
    """在银行表单里挑出填写金额的字段名（页面模板不同，字段名可能是 points/amount）。"""
    names = [k for k, _ in fields]
    for cand in ("points", "amount", "value", "money", "withdraw", "deposit"):
        if cand in names:
            return cand
    for k in names:
        if not k.startswith("_") and k not in ("last_date", "last_known_date", "redirect"):
            return k
    return None


def do_withdraw(client, cfg, amount, check_only=False):
    """从银行取款 amount 金粒。返回 dict（withdrawn / deposit_before/after / wallet_after）。

    表单字段名从取款页自动识别，优先 points（和存款同一套 DBShop 模板）。
    check_only=True 只读取银行页并校验金额，不提交。
    """
    bk = cfg.get("bank") or {}
    page_path = bank_page_path(cfg)
    wd_path = str(bk.get("withdraw_path") or "/tool-shop/bank/1/withdraw")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise ValueError("取款金额要是数字")
    if amount <= 0:
        raise ValueError("取款金额要大于 0")
    if abs(amount - round(amount)) > 1e-6:
        raise ValueError("取款表单只收整数，请填整数金粒")
    amount = float(int(round(amount)))
    res = {"withdrawn": 0.0, "deposit_before": None, "deposit_after": None,
           "wallet_before": None, "wallet_after": None, "amount": amount, "skipped": False}
    status, bank_html = client.get(page_path)
    if is_waf(status, bank_html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("银行页返回 HTTP %s" % status)
    bank = parse_bank(bank_html)
    res["deposit_before"] = bank.get("deposit")
    res["wallet_before"] = bank.get("wallet")
    if bank.get("deposit") is None:
        raise RuntimeError("银行页没解析到当前存款")
    if amount > float(bank["deposit"]) + 1e-6:
        res["skipped"] = True
        res["reason"] = "存款只有 %s，取不出 %s" % (fmt_money(bank["deposit"]), fmt_money(amount))
        return res
    if check_only:
        res["reason"] = "检查通过，可以取 %s 金粒" % fmt_money(amount)
        return res
    status, wd_html = client.get(wd_path)
    if is_waf(status, wd_html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("取款页返回 HTTP %s" % status)
    form = find_form(wd_html, action_keyword=wd_path) or find_form(wd_html, action_keyword="withdraw")
    if not form:
        raise RuntimeError("取款页没找到取款表单（可能需要浏览器验证或页面改版）")
    action, fields = form
    fname = _pick_bank_amount_field(fields)
    if not fname:
        raise RuntimeError("取款表单里没认出金额字段")
    data = dict(fields)
    data[fname] = "%d" % int(amount)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(action) or wd_path, data, headers={
        "Referer": BASE + page_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    if err:
        raise RuntimeError("取款失败：" + err)
    status, bank_html2 = client.get(page_path)
    if is_waf(status, bank_html2):
        raise WafBlocked()
    bank2 = parse_bank(bank_html2)
    res["deposit_after"] = bank2.get("deposit")
    res["wallet_after"] = bank2.get("wallet")
    if bank.get("deposit") is not None and bank2.get("deposit") is not None:
        moved = round(float(bank["deposit"]) - float(bank2["deposit"]), 2)
        res["withdrawn"] = moved if moved > 0 else 0.0
    if res["withdrawn"] <= 0:
        raise RuntimeError("提交后存款没有减少（可能表单字段不对或站点规则限制）")
    return res


# ---- 积分账本 / 资源销售统计 ----------------------------------------------

def fetch_transactions(client, cfg, max_pages=None, stop_after=None):
    """翻若干页金粒流水并合并返回（去重、按页面顺序从新到旧）。

    path 取 bank.tx_path；第 2 页起用 XenForo 的 /page-N/ 形式。
    某页条数不足 15 条或已经和上一页重复时认为翻到底了。
    """
    bk = cfg.get("bank") or {}
    lk = cfg.get("ledger") or {}
    base = str(bk.get("tx_path") or "/credits/transactions/")
    if not base.endswith("/"):
        base += "/"
    pages = int(max_pages if max_pages is not None else (lk.get("max_pages", 3) or 3))
    pages = max(1, min(30, pages))
    out, seen = [], set()
    for page in range(1, pages + 1):
        path = base if page == 1 else base + "page-%d/" % page
        status, html = client.get(path)
        if is_waf(status, html):
            raise WafBlocked()
        if status >= 400:
            if page == 1:
                raise RuntimeError("流水页返回 HTTP %s" % status)
            break
        rows = parse_tx(html, limit=200)
        fresh = 0
        for r in rows:
            key = (r.get("id"), r.get("time"), r.get("amount"), r.get("event"))
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
            fresh += 1
        if len(rows) < 15 or fresh == 0:
            break
        if stop_after is not None and len(out) >= int(stop_after):
            break
    return out


def summarize_ledger(rows, cfg=None, now=None):
    """把流水列表汇总成账本统计。

    返回：total_in/out/net（当前页范围内所有金粒流水）、today_in/out、
    month_in/out、by_event（按事件汇总，按金额绝对值排序）、sales（资源销售
    按资源名汇总）、recent7（最近 7 天每日净收入）。
    """
    now = time.time() if now is None else float(now)
    today_s = time.strftime("%Y-%m-%d", time.localtime(now))
    month_s = time.strftime("%Y-%m", time.localtime(now))
    rk = ((cfg or {}).get("ledger") or {}).get("resource_event") or "出售资源"
    res = {
        "count": 0, "total_in": 0.0, "total_out": 0.0, "net": 0.0,
        "today_in": 0.0, "today_out": 0.0, "month_in": 0.0, "month_out": 0.0,
        "by_event": [], "sales": [], "recent7": [],
    }
    events, sales = {}, {}
    day_net = {}
    for r in rows:
        cur = r.get("currency") or "金粒"
        if cur != "金粒":
            continue
        amt = float(r.get("amount") or 0)
        ev = str(r.get("event") or "其他")
        ts = r.get("ts")
        res["count"] += 1
        if amt >= 0:
            res["total_in"] += amt
        else:
            res["total_out"] += -amt
        e = events.setdefault(ev, {"event": ev, "count": 0, "total": 0.0, "income": 0.0, "expense": 0.0})
        e["count"] += 1
        e["total"] += amt
        if amt >= 0:
            e["income"] += amt
        else:
            e["expense"] += -amt
        if ts:
            ds = time.strftime("%Y-%m-%d", time.localtime(float(ts)))
            ms = ds[:7]
            if ds == today_s:
                if amt >= 0:
                    res["today_in"] += amt
                else:
                    res["today_out"] += -amt
            if ms == month_s:
                if amt >= 0:
                    res["month_in"] += amt
                else:
                    res["month_out"] += -amt
            day_net[ds] = day_net.get(ds, 0.0) + amt
        is_sale = (ev == rk) or str(r.get("key") or "").startswith("mjrcp-sell-resource") \
            or str(r.get("desc") or "").startswith("出售了")
        if is_sale and amt > 0:
            name = str(r.get("desc") or "").replace("出售了", "", 1).strip() or ev
            s = sales.setdefault(name, {"name": name, "count": 0, "revenue": 0.0, "last": ""})
            s["count"] += 1
            s["revenue"] += amt
            s["last"] = r.get("time") or s["last"]
    res["net"] = round(res["total_in"] - res["total_out"], 2)
    res["total_in"] = round(res["total_in"], 2)
    res["total_out"] = round(res["total_out"], 2)
    res["by_event"] = sorted(events.values(), key=lambda x: abs(x["total"]), reverse=True)
    res["sales"] = sorted(sales.values(), key=lambda x: x["revenue"], reverse=True)
    recent = []
    for i in range(6, -1, -1):
        ds = time.strftime("%Y-%m-%d", time.localtime(now - i * 86400))
        recent.append({"date": ds, "net": round(day_net.get(ds, 0.0), 2)})
    res["recent7"] = recent
    return res


def export_ledger_csv(rows, cfg, path=None):
    """把流水明细导出成 CSV（utf-8-sig，Excel 打开不乱码），返回实际写入路径。"""
    import csv
    if path is None:
        d = str(((cfg or {}).get("ledger") or {}).get("export_dir") or "exports")
        if not os.path.isabs(d):
            d = os.path.join(APP_DIR, d)
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
        path = os.path.join(d, "minebbs_ledger_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["时间", "事件", "金额", "货币", "触发用户", "描述", "链接"])
        for r in rows:
            w.writerow([
                clean_text(r.get("time") or ""), clean_text(r.get("event") or ""),
                "%.2f" % float(r.get("amount") or 0), clean_text(r.get("currency") or "金粒"),
                clean_text(r.get("trigger") or ""), clean_text(r.get("desc") or ""),
                BASE + (r.get("url") or "") if r.get("url") else "",
            ])
    os.replace(tmp, path)
    return path


# ---- 社区：提醒 / 私信 / 排行榜 / 我的资源 ---------------------------------

def parse_alerts(html, limit=5):
    """尽力解析 /account/alerts 的最近提醒。

    XenForo 的提醒页会在每个 <li class="...alert..."> / <div class="contentRow ...
    is-unread"> 里放一条提醒。不同主题模板的 class 名不完全一样，这里按
    「容器里第一条有效链接 + 时间 + 未读标记」来抽；结构不匹配时返回空列表。
    """
    out, seen = [], set()
    pat = r'<li\b[^>]*class="[^"]*(?:alert|block-row)[^"]*"[^>]*>(.*?)</li>'
    blocks = [(m.group(1), m.group(0)) for m in re.finditer(pat, html, re.S)]
    if not blocks:
        pat = r'<div\b[^>]*class="[^"]*contentRow[^"]*"[^>]*>(.*?)</div>\s*</div>'
        blocks = [(m.group(1), m.group(0)) for m in re.finditer(pat, html, re.S)]
    for b, full in blocks:
        am = re.search(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not am:
            continue
        href = resolve_site_url(am.group(1))
        text = _unescape_text(am.group(2))
        if not href or len(text) < 2 or href in ("/account/alerts", "/account/alerts/"):
            continue
        if href in seen:
            continue
        seen.add(href)
        tm = re.search(r'<time\b[^>]*title="([^"]+)"[^>]*>(.*?)</time>', b, re.S)
        when = ""
        if tm:
            when = _unescape_text(tm.group(1)) or _unescape_text(tm.group(2))
        else:
            tm = re.search(r'<span class="dataList-secondRow">\s*([^<]+?)\s*</span>', b)
            if tm:
                when = _unescape_text(tm.group(1))
        out.append({"title": text, "href": href, "time": when,
                    "unread": ("is-unread" in full) or ("alert--unread" in full)})
        if len(out) >= limit:
            break
    return out


def parse_dms(html, limit=5):
    """尽力解析 /direct-messages/ 的最近私信会话。

    会话链接形如 /direct-messages/xxx.123/；只取带数字 ID 的链接，跳过导航
    里的 /direct-messages/ 本身。结构读不到返回空列表。
    """
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="(/direct-messages/[^"#]+)"[^>]*>(.*?)</a>', html, re.S):
        href = resolve_site_url(m.group(1))
        if not href or not re.search(r"\.\d+/?$", href):
            continue
        title = _unescape_text(m.group(2))
        if len(title) < 1 or href in seen:
            continue
        seen.add(href)
        start = max(0, m.start() - 500)
        ctx = html[start:m.start()]
        tm = re.search(r'<time\b[^>]*title="([^"]+)"[^>]*>', ctx)
        when = _clean_attr(tm.group(1)) if tm else ""
        unread = ("is-unread" in ctx[-180:]) or ("unread" in ctx[-180:].lower())
        out.append({"title": title, "href": href, "time": when, "unread": unread})
        if len(out) >= limit:
            break
    return out


