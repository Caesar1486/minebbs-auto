def fetch_home(client):
    """请求首页并解析为快照，返回 (html, snap)。

    参数 client 为 MineBBS 会话。WAF 拦截抛 WafBlocked；页面未登录抛
    NotLoggedIn；HTTP >= 400 抛 RuntimeError。
    """
    status, html = client.get("/")
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError(f"首页返回 HTTP {status}")
    snap = parse_home(html)
    if not snap["logged_in"]:
        raise NotLoggedIn()
    return html, snap


def current_wallet(client):
    """请求一次首页并返回当前钱包金粒数；页面未给出余额时返回 None。"""
    _, snap = fetch_home(client)
    return snap.get("wallet")


def do_signin(client, home_html, snap):
    """返回 (did_sign, snap_after)。已签过则 did_sign=False。"""
    if snap.get("signed"):
        return False, snap

    form = find_form(home_html, class_keyword="mjc-signin-form")
    if form is None:
        form = find_form(home_html, class_keyword="mjc-clock-form")
    if form is None:
        raise RuntimeError("页面上没找到签到表单（可能论坛改版了）")

    action, fields = form
    data = dict(fields)
    url = resolve_site_url(action) or "/"

    human_pause(0.8, 2.4)
    status, html = client.post(url, data, headers={
        "Referer": BASE + "/",
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, html):
        raise WafBlocked()

    _, snap2 = fetch_home(client)
    if snap2.get("signed"):
        return True, snap2
    if "签到" in html and ("成功" in html or "已完成" in html):
        return True, snap2
    raise RuntimeError("提交了签到表单，但首页状态没变（可能需要更新 Cookie 或论坛改了规则）")


def bank_page_path(cfg):
    """银行页面路径（config.bank.page_path），各处统一从这里拿。"""
    return str((cfg.get("bank") or {}).get("page_path") or "/tool-shop/bank/")


def do_deposit(client, cfg, force=False):
    """把钱包里的金粒（留出 reserve）存进银行。返回 dict。

    路径全部走 config.bank：page_path / deposit_path。
    金额取整数（表单只吃整数），以存款余额的前后差判断实际存进去多少。
    force=True 时忽略 auto_deposit 开关（`deposit` 手动命令用）。
    """
    bk = cfg.get("bank") or {}
    page_path = bank_page_path(cfg)
    dep_path = str(bk.get("deposit_path") or "/tool-shop/bank/1/deposit")
    res = {"deposited": 0.0, "deposit_before": None, "deposit_after": None, "rate": None,
           "wallet_before": None, "wallet_after": None, "skipped": False}

    status, bank_html = client.get(page_path)
    if is_waf(status, bank_html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError(f"银行页返回 HTTP {status}")

    bank = parse_bank(bank_html)
    res["deposit_before"] = bank["deposit"]
    res["rate"] = bank["rate"]
    wallet = bank["wallet"]
    res["wallet_before"] = wallet

    if not force and not bk.get("auto_deposit", True):
        res["skipped"] = True
        return res

    reserve = float(bk.get("deposit_reserve", 0) or 0)
    if wallet is None:
        raise RuntimeError("银行页没解析到钱包余额")
    amount = float(int(wallet - reserve))  # 表单只吃整数
    if amount <= 0:
        res["skipped"] = True
        res["wallet_after"] = wallet
        res["deposit_after"] = bank["deposit"]
        return res

    status, dep_html = client.get(dep_path)
    if is_waf(status, dep_html):
        raise WafBlocked()
    form = find_form(dep_html, action_keyword=dep_path)
    if form is None:
        raise RuntimeError("没找到存款表单")
    action, fields = form
    data = dict(fields)
    data["points"] = f"{amount:.2f}"

    human_pause(0.8, 2.2)
    status, html = client.post(action if action else dep_path, data, headers={
        "Referer": BASE + page_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, html):
        raise WafBlocked()

    status, bank_html2 = client.get(page_path)
    if is_waf(status, bank_html2):
        raise WafBlocked()
    bank2 = parse_bank(bank_html2)
    res["deposit_after"] = bank2["deposit"]
    res["wallet_after"] = bank2["wallet"]
    if bank["deposit"] is not None and bank2["deposit"] is not None:
        moved = round(bank2["deposit"] - bank["deposit"], 2)
        res["deposited"] = moved if moved > 0 else 0.0
    return res


def get_transactions(client, cfg=None, limit=None):
    """读最近金粒流水。路径取 bank.tx_path，条数默认取 bank.tx_limit。"""
    bk = (cfg or {}).get("bank") or {}
    path = str(bk.get("tx_path") or "/credits/transactions/")
    n = int(limit or bk.get("tx_limit", 8) or 8)
    status, html = client.get(path)
    if is_waf(status, html):
        raise WafBlocked()
    return parse_tx(html, n)


# ---------------------------------------------------------------------------
# v2.6.0 新能力：VIP / 取款 / 账本 / 社区 / 商店 / 转账
# ---------------------------------------------------------------------------
# 这一大段函数都不依赖交互界面：CLI 子命令、面板、守护进程共用。
# 涉及花钱或写操作的函数都只负责「真的去做」，要不要做、要不要确认由上层
# （CLI 参数 / 面板开关 / 守护配置）决定，方便单测里完全离线验证。


def fetch_profile(client, cfg):
    """拉当前账号的个人主页资料；拿不到（WAF / 改版 / 无 UID）返回 {}，不影响主流程。"""
    uid = cookie_uid(cfg)
    if not uid:
        return {}
    try:
        st, html = client.get(f"/members/{uid}/")
        if is_waf(st, html) or st != 200:
            return {}
        return parse_member(html)
    except WafBlocked:
        return {}
    except Exception:
        return {}

