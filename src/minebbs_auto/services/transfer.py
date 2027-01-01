def _find_transfer_form(html, send_path):
    """从转账页面里找出表单，并识别用户名 / 金额 / 附言字段名。"""
    for action, method, fields, tag in iter_forms(html):
        if method != "post":
            continue
        if send_path and send_path not in action and "send-credit" not in action and "transfer" not in action:
            continue
        names = [k for k, _ in fields]
        user_f = next((k for k in names if k.lower() in (
            "username", "user", "recipient", "to", "to_user", "user_id", "username_id")), None)
        amt_f = next((k for k in names if k.lower() in (
            "amount", "points", "credits", "value", "credit", "money")), None)
        msg_f = next((k for k in names if k.lower() in (
            "message", "comment", "note", "reason", "memo")), None)
        if user_f and amt_f:
            return {"action": action, "fields": fields, "user_field": user_f,
                    "amount_field": amt_f, "message_field": msg_f, "tag": tag}
    return None


def do_transfer(client, cfg, to_user, amount, message=None, confirm=False):
    """向站内用户转出金粒，返回操作结果字典。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 transfer.send_path / message。
        to_user: 收款用户名，不能为空。
        amount: 转账金额，必须为正数；提交时去掉多余的小数零。
        message: 附言；为 None 时使用配置里的默认附言。
        confirm: 必须显式传 True 才会提交表单（CLI --yes / 面板确认）。
    返回：
        dict：ok、message、to、amount、form（识别出的用户 / 金额 / 附言字段名）。
        confirm=False 时只解析页面并返回「未确认，没有提交转账」。
    异常：
        金额或用户名非法抛 ValueError；WAF 抛 WafBlocked；页面 HTTP 错误抛
        RuntimeError。页面字段按常见字段名自动识别，提交后检查错误提示和流水。
    """
    tc = cfg.get("transfer") or {}
    send_path = resolve_site_url(tc.get("send_path") or "/credits/send-credit") or "/credits/send-credit"
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise ValueError("金额要是数字")
    if amount <= 0:
        raise ValueError("金额要大于 0")
    to_user = str(to_user or "").strip()
    if not to_user:
        raise ValueError("收款用户名不能为空")
    if message is None:
        message = tc.get("message") or ""
    res = {"ok": False, "message": "", "to": to_user, "amount": amount, "form": None}
    status, html = client.get(send_path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("转账页返回 HTTP %s" % status)
    form = _find_transfer_form(html, send_path)
    if not form:
        res["message"] = "转账页没找到可用表单（可能没开支付密码或页面改版）"
        return res
    res["form"] = {"user_field": form["user_field"], "amount_field": form["amount_field"],
                   "message_field": form["message_field"]}
    if not confirm:
        res["message"] = "未确认，没有提交转账"
        return res
    data = dict(form["fields"])
    data[form["user_field"]] = to_user
    data[form["amount_field"]] = ("%.2f" % amount).rstrip("0").rstrip(".")
    if form["message_field"]:
        data[form["message_field"]] = str(message)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(form["action"]) or send_path, data, headers={
        "Referer": BASE + send_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    if err:
        res["message"] = "转账失败：" + err
        return res
    ok = any(k in rh for k in ("转账成功", "已转账", "发送成功", "成功转"))
    if not ok:
        # 没明确错误也回查一次流水，看有没有新增的 transfer 事件
        try:
            rows = fetch_transactions(client, cfg, max_pages=1, stop_after=5)
            top = rows[0] if rows else {}
            if "transfer" in str(top.get("key") or "") and float(top.get("amount") or 0) < 0:
                ok = True
        except WafBlocked:
            raise
        except Exception:  # noqa
            pass
    res["ok"] = ok
    res["message"] = "转账成功" if ok else "提交了转账表单，但没看到成功提示（可能余额不足/需要支付密码）"
    return res


def maybe_auto_transfer(client, cfg, state=None, wallet=None, on_msg=None):
    """按配置执行一次自动转账：默认关闭，按日限额和收款人轮换。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 transfer.auto_enabled / recipients / amount /
            min_gold_reserve / max_per_day。
        state: 可选的运行状态字典；用 transfer_today 记录日期、已转次数和
            下一个收款人游标，跨天使游标延续。
        wallet: 当前钱包金粒数；为 None 时在需要时请求首页读取。
        on_msg: 可选字符串回调，用于输出跳过、成功、失败原因。
    返回：
        dict：ok、skipped、reason、to、amount，并合并 do_transfer() 的结果。
        未开启、无收款人、金额非正、达到每日次数、余额低于保留线时返回
        skipped=True 与具体原因；WAF 异常向上抛出。
    """
    tc = cfg.get("transfer") or {}
    res = {"ok": False, "skipped": True, "reason": "", "to": "", "amount": 0.0}
    if not tc.get("auto_enabled", False):
        res["reason"] = "未开启自动转账"
        return res
    recipients = [str(x).strip() for x in (tc.get("recipients") or []) if str(x).strip()]
    if not recipients:
        res["reason"] = "没有配置收款人"
        return res
    try:
        amount = float(tc.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        res["reason"] = "转账金额未设置或不是正数"
        return res
    today = time.strftime("%Y-%m-%d")
    if state is not None:
        tr = state.setdefault("transfer_today", {"date": today, "count": 0, "cursor": 0})
        if tr.get("date") != today:
            state["transfer_today"] = {"date": today, "count": 0, "cursor": tr.get("cursor", 0)}
            tr = state["transfer_today"]
    else:
        tr = {"date": today, "count": 0, "cursor": 0}
    max_day = max(0, int(tc.get("max_per_day", 1) or 0))
    if tr.get("count", 0) >= max_day:
        res["reason"] = "今天自动转账次数已用完"
        return res
    if wallet is None:
        try:
            _, snap = fetch_home(client)
            wallet = snap.get("wallet")
        except WafBlocked:
            raise
        except Exception:  # noqa
            wallet = None
    reserve = float(tc.get("min_gold_reserve", 1000) or 0)
    if wallet is not None and float(wallet) < amount + reserve:
        res["reason"] = "钱包 %.2f 金粒，不够转 %.2f 且保留 %.0f" % (float(wallet), amount, reserve)
        if on_msg:
            on_msg("自动转账跳过：" + res["reason"])
        return res
    who = recipients[int(tr.get("cursor", 0)) % len(recipients)]
    r = do_transfer(client, cfg, who, amount, confirm=True)
    res.update(r)
    res["skipped"] = False
    if r.get("ok"):
        tr["count"] = int(tr.get("count", 0)) + 1
        tr["cursor"] = int(tr.get("cursor", 0)) + 1
        if state is not None:
            state["transfer_today"] = tr
        if on_msg:
            on_msg("自动转账成功：给 %s 转 %.2f 金粒" % (who, amount))
    else:
        if on_msg:
            on_msg("自动转账没成：" + str(r.get("message") or ""))
    return res
