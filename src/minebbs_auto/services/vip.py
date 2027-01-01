def vip_reminder(vip, cfg, now=None):
    """根据 VIP 到期天数与 vip.remind_days 生成一次性提醒文本；无需提醒返回空串。"""
    if not vip:
        return ""
    vc = cfg.get("vip") or {}
    now = time.time() if now is None else float(now)
    if not vip.get("active"):
        if vip.get("expires_ts"):
            return "VIP 已到期（%s）" % (vip.get("expires_text") or "")
        return ""
    days = vip.get("days_left")
    if days is None:
        return ""
    remind = vc.get("remind_days") or [3, 1]
    try:
        remind = [int(x) for x in remind]
    except Exception:
        remind = [3, 1]
    if days <= 0:
        return "VIP 今天到期（%s）" % (vip.get("expires_text") or "")
    if days in remind or days <= 1:
        return "VIP 还有 %d 天到期（%s）" % (days, vip.get("expires_text") or "")
    return ""


def do_vip_renew(client, cfg, force=False, dry_run=False, option=None):
    """尝试续费 VIP，返回操作结果字典。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置，读取 vip.upgrades_path / renew_days_before /
            preferred_plan / cost_gold。
        force: 为 True 时跳过剩余天数阈值判断，但仍要求页面存在购买入口。
        dry_run: 为 True 时只解析页面并检查入口，不读取购买页也不提交表单。
        option: 指定套餐名或升级 ID，优先于 vip.preferred_plan。
    套餐选择：
        先看 option / preferred_plan；未指定时优先当前套餐。当前套餐有效但
        没有续费入口时保持当前档位并返回跳过原因；已到期或没有当前套餐时
        选择最便宜的可购买套餐。
    返回字段：
        attempted（是否提交过 POST）、renewed（有效期是否延长）、skipped、
        reason、plan、cost、vip_before、vip_after、purchase_url、
        would_renew（dry-run 且找到入口时）。
    异常：
        页面被 WAF 拦截抛 WafBlocked；HTTP 状态码 >= 400 抛 RuntimeError。
    """
    vc = cfg.get("vip") or {}
    path = str(vc.get("upgrades_path") or "/account/upgrades")
    res = {"attempted": False, "renewed": False, "skipped": False, "reason": "",
           "plan": None, "cost": None, "vip_before": None, "vip_after": None,
           "purchase_url": None}
    status, html = client.get(path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("兑换 VIP 页面返回 HTTP %s" % status)
    vip = parse_vip(html)
    res["vip_before"] = vip
    res["vip_after"] = vip
    days_before = float(vc.get("renew_days_before", 2) or 0)
    if vip.get("active") and vip.get("days_left") is not None \
            and vip["days_left"] > days_before and not force:
        res["skipped"] = True
        res["reason"] = "VIP 还有 %d 天到期，未到续费阈值（剩 %g 天以内才续）" % (
            vip["days_left"], days_before)
        return res
    pref = option if option not in (None, "") else vc.get("preferred_plan")
    chosen = pick_vip_option(vip, preferred=pref, require_purchase=True)
    if chosen:
        plan_name = chosen.get("name") or vip.get("name") or "VIP"
        cost = chosen.get("cost")
        purchase_path = chosen.get("purchase_url") or ""
    else:
        plan_name = vip.get("name") or "VIP"
        cost = vip.get("cost")
        purchase_path = ""
    if pref and chosen is None:
        res["skipped"] = True
        opts = vip.get("options") or []
        matched = None
        for o in opts:
            if str(pref) in (str(o.get("name") or ""), str(o.get("upgrade_id") or "")):
                matched = o
                break
        if matched is None:
            res["reason"] = "没有找到可购买套餐「%s」" % pref
        else:
            res["reason"] = "选定的套餐「%s」在当前页面没有购买入口" % pref
            res["plan"] = matched.get("name") or str(pref)
            if matched.get("cost") is not None:
                res["cost"] = float(matched["cost"])
        return res
    if cost is None:
        cost = vc.get("cost_gold", 1000) or 1000
    res["cost"] = float(cost)
    res["plan"] = plan_name
    purchase = resolve_site_url(purchase_path)
    if not purchase:
        res["skipped"] = True
        if vip.get("active"):
            res["reason"] = "VIP 仍在有效期内，当前套餐没有续费入口（到期后才会出现购买按钮）"
        else:
            res["reason"] = "兑换页没找到%s的购买入口（可能已下架或改成别的升级 ID）" % (
                ("「%s」" % plan_name) if plan_name else "VIP")
        return res
    res["purchase_url"] = purchase
    if dry_run:
        res["would_renew"] = True
        return res
    status, ph = client.get(purchase)
    if is_waf(status, ph):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("VIP 购买页返回 HTTP %s" % status)
    form = find_form(ph, action_keyword=purchase) or find_form(ph, action_keyword="/account/upgrades/")
    if not form:
        res["reason"] = "VIP 购买页没找到提交表单（可能页面改了）"
        return res
    action, fields = form
    data = dict(fields)
    submit_to = resolve_site_url(action) or purchase
    res["attempted"] = True
    human_pause(0.8, 2.0)
    status, rh = client.post(submit_to, data, headers={
        "Referer": BASE + path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    status2, html2 = client.get(path)
    if is_waf(status2, html2):
        raise WafBlocked()
    vip2 = parse_vip(html2)
    res["vip_after"] = vip2
    before_ts = vip.get("expires_ts") or 0
    after_ts = vip2.get("expires_ts") or 0
    renewed = bool(after_ts and (after_ts > before_ts or not vip.get("active")))
    if renewed:
        res["renewed"] = True
        res["reason"] = "续费成功，新到期时间 %s" % (vip2.get("expires_text") or "")
    elif err:
        res["reason"] = "提交失败：" + err
    else:
        res["reason"] = "提交后有效期没有变化（可能金粒不足或站点限制了续费）"
    return res

def maybe_auto_renew_vip(client, cfg, state=None, wallet=None, on_msg=None):
    """自动续费入口：在配置开启、进入续费窗口且余额充足时提交续费。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 vip.auto_renew / preferred_plan /
            renew_days_before / min_gold_reserve / cost_gold。
        state: 可选的运行状态字典；成功后写 vip_last_renew，完成检查后写
            vip_auto_last_date，WAF 或异常时不写当天标记以便重试。
        wallet: 当前钱包金粒数；为 None 时在需要时请求首页读取。
        on_msg: 可选字符串回调，用于面板或日志输出跳过、成功、失败原因。
    返回：
        dict：skipped、renewed、reason，以及续费流程补充的 plan / cost 等字段。
    调用时机：
        面板启动 bootstrap、一键执行与守护进程每日流程开头；同一天只检查
        一次，避免每次刷新重复请求兑换页。
    """
    vc = cfg.get("vip") or {}
    res = {"skipped": True, "renewed": False, "reason": ""}
    if not vc.get("auto_renew", False):
        res["reason"] = "未开启自动续费"
        return res
    today = time.strftime("%Y-%m-%d")
    if state is not None and state.get("vip_auto_last_date") == today:
        res["reason"] = "今天已经检查过自动续费"
        return res
    failed = False
    try:
        status, html = client.get(str(vc.get("upgrades_path") or "/account/upgrades"))
        if is_waf(status, html):
            raise WafBlocked()
        if status >= 400:
            raise RuntimeError("兑换 VIP 页面返回 HTTP %s" % status)
        vip = parse_vip(html)
        days_before = float(vc.get("renew_days_before", 2) or 0)
        if vip.get("active") and vip.get("days_left") is not None \
                and vip["days_left"] > days_before:
            res["reason"] = "VIP 还有 %d 天到期，未到自动续费窗口" % vip["days_left"]
            if state is not None:
                state["vip_auto_last_date"] = today
            return res
        pref = vc.get("preferred_plan")
        chosen = pick_vip_option(vip, preferred=pref, require_purchase=True)
        if vip.get("active") and chosen is None:
            res["reason"] = "VIP 仍在有效期内，当前套餐没有续费入口（到期后再检查）"
            if state is not None:
                state["vip_auto_last_date"] = today
            return res
        if chosen is not None:
            plan_name = chosen.get("name") or vip.get("name") or "VIP"
            cost = chosen.get("cost")
        else:
            plan_name = vip.get("name") or "VIP"
            cost = vip.get("cost")
        if cost is None:
            cost = vc.get("cost_gold", 1000) or 1000
        cost = float(cost)
        res["plan"] = plan_name
        res["cost"] = cost
        if wallet is None:
            _, snap = fetch_home(client)
            wallet = snap.get("wallet")
        reserve = float(vc.get("min_gold_reserve", 100) or 0)
        if wallet is not None and float(wallet) < cost + reserve:
            res["reason"] = "钱包 %.2f 金粒，不够续费「%s」%.0f 且保留 %.0f" % (
                float(wallet), plan_name, cost, reserve)
            if state is not None:
                state["vip_auto_last_date"] = today
            if on_msg:
                on_msg("自动续费跳过：" + res["reason"])
            return res
        r = do_vip_renew(client, cfg, force=False, option=(pref or None))
        res.update(r)
        if r.get("renewed"):
            res["skipped"] = False
            if state is not None:
                state["vip_last_renew"] = int(time.time())
            if on_msg:
                on_msg("VIP 自动续费成功：" + str(r.get("reason") or ""))
        else:
            if on_msg and not r.get("skipped"):
                on_msg("VIP 自动续费没成：" + str(r.get("reason") or ""))
    except WafBlocked:
        failed = True
        raise
    except Exception as e:  # noqa
        failed = True
        res["reason"] = str(e)[:80]
        if on_msg:
            on_msg("VIP 自动续费出错：" + res["reason"])
    finally:
        # 只有真检查过（含跳过）才记“今天已检查”；WAF/网络异常留到下次还能重试
        if state is not None and not failed:
            state["vip_auto_last_date"] = today
    return res
