def remove_cart_items(client, keys=None):
    """从付款台删除指定 `cart_keys`；`keys=None` 删除购物车全部商品。

    流程：GET `/tool-shop/checkout` 读取当前购物车和 `_xfToken` → 只挑命中
    `keys` 的条目 → POST `/tool-shop/checkout/update`，字段
    `_xfToken`、`cart_keys[]`、`delete=1`（不带 `purchase`）→ 再读付款台确认
    这些 key 已不存在。

    返回 `{ok, removed, message}`：`ok=True` 表示请求的全部 key 都已删除；
    `removed` 是确认删掉的条数。WAF 拦截继续抛 `WafBlocked`。
    """
    st, ch = client.get("/tool-shop/checkout")
    if is_waf(st, ch):
        raise WafBlocked()
    if st >= 400:
        return {"ok": False, "removed": 0, "message": "付款台返回 HTTP %s" % st}
    cart = parse_shop_checkout(ch)
    want = None if keys is None else set(str(k) for k in keys)
    targets = [it["key"] for it in cart["items"] if want is None or it["key"] in want]
    if not targets:
        return {"ok": True, "removed": 0, "message": "购物车是空的"}
    form = find_form(ch, action_keyword="/tool-shop/checkout/update")
    token = ""
    if form:
        for k, v in form[1]:
            if k == "_xfToken":
                token = v
                break
    if not token:
        return {"ok": False, "removed": 0, "message": "付款台没找到结算表单或校验 token"}
    body = [("_xfToken", token)]
    body.extend(("cart_keys[]", k) for k in targets)
    body.append(("delete", "1"))
    human_pause(0.5, 1.2)
    st2, rh = client.post("/tool-shop/checkout/update", body, headers={
        "Referer": BASE + "/tool-shop/checkout",
    })
    if is_waf(st2, rh):
        raise WafBlocked()
    err = _xf_response_error(rh)
    if err:
        return {"ok": False, "removed": 0, "message": "删除购物车商品失败：" + err}
    # 删除接口的响应格式不稳定，以重新读取的付款台状态为准。
    st3, ch3 = client.get("/tool-shop/checkout")
    if is_waf(st3, ch3):
        raise WafBlocked()
    if st3 >= 400:
        return {"ok": False, "removed": 0, "message": "删除后付款台返回 HTTP %s" % st3}
    left = set(it["key"] for it in parse_shop_checkout(ch3)["items"])
    removed = sum(1 for k in targets if k not in left)
    ok = removed == len(targets)
    return {
        "ok": ok,
        "removed": removed,
        "message": ("已移出购物车 %d 件" % removed) if ok
                   else "购物车里有 %d 件没删掉" % (len(targets) - removed),
    }


def _cleanup_cart_items(client, keys):
    """失败后把本次新加进购物车的道具移出；清理失败不抛异常，返回是否成功。

    只传本次 `added_keys`，只清理本次新加入的条目。清理过程中的异常单独捕获，
    调用方继续返回原购买操作的结果。
    """
    try:
        r = remove_cart_items(client, keys)
        return bool(r.get("ok"))
    except Exception:
        return False


def _fetch_inventory(client):
    """拉取背包并解析；返回条目列表，无法读取时返回 None。

    None 表示“状态未知”（网络错误或非 200），与空背包 `[]` 区分开：
    到货核验时两者都不能当作“数量增加”的依据。WAF 拦截继续抛 `WafBlocked`。
    """
    try:
        st, ih = client.get("/tool-shop/inventory/")
        if is_waf(st, ih):
            raise WafBlocked()
        if st != 200:
            return None
        return parse_inventory(ih)
    except WafBlocked:
        raise
    except Exception:
        return None


def _inv_count(item):
    """取背包条目里的数量数字；字段为空或没有数字时返回 None。"""
    if not item:
        return None
    m = re.search(r'\d+', str(item.get("count") or ""))
    return float(m.group(0)) if m else None


def _norm_title(text):
    """去掉标题里的全部空白字符，用于背包道具的宽松标题比对。"""
    return re.sub(r'\s+', '', str(text or ""))


def _inventory_quantity(items, sid, title):
    """在背包条目里找指定道具，返回 `(是否存在, 数量合计)`。

    优先按商品 ID 精确匹配；只有 ID 完全匹配不到且提供了 title 时，才用
    去掉空白后的标题做包含匹配（`a in b` 或 `b in a`），兼容背包页不显示
    商品 ID、或标题带规格后缀的情况。

    数量合计只累加能读出数字的条目；没有任何条目带数字时按命中的条目数
    计算（每个条目视为 1 件）。`items is None` 表示背包未知，返回
    `(False, 0.0)`，调用方不能据此判断“没到货”。
    """
    if items is None:
        return False, 0.0
    sid = int(sid)
    matches = [x for x in items if int(x.get("id") or 0) == sid]
    if not matches and title:
        key = _norm_title(title)
        if key:
            for x in items:
                t = _norm_title(x.get("title") or "")
                if t and (t in key or key in t):
                    matches.append(x)
    if not matches:
        return False, 0.0
    total = 0.0
    any_num = False
    for x in matches:
        c = _inv_count(x)
        if c is not None:
            total += c
            any_num = True
    if not any_num:
        total = float(len(matches))
    return True, total


def _xf_response_error(text):
    """从 XenForo 响应（HTML 片段或 JSON）里取错误说明，没有则返回空串。

    依次检查：
      1. HTML 错误块 `_page_error()`（`blockMessage--error` 等）；
      2. JSON 对象的 `error` 字段；
      3. JSON 对象的 `errors` 数组，取第一项的 `message` / `error` 或字符串；
      4. JSON 的 `message` 字段（`status` 为 `ok` 或空时不当作错误）。
    """
    err = _page_error(text)
    if err:
        return err
    s = str(text or "").strip()
    if not s.startswith("{"):
        return ""
    try:
        d = json.loads(s)
    except Exception:
        return ""
    if not isinstance(d, dict):
        return ""
    if d.get("error"):
        return _unescape_text(str(d["error"]))
    errs = d.get("errors")
    if isinstance(errs, list) and errs:
        first = errs[0]
        if isinstance(first, dict):
            return _unescape_text(str(first.get("message") or first.get("error") or ""))
        return _unescape_text(str(first))
    if d.get("message") and str(d.get("status") or "").lower() not in ("ok", ""):
        return _unescape_text(str(d["message"]))
    return ""


def _shop_stock_limit(text):
    """从详情页库存文本取可购买上限，返回非负整数；「不限」或读不到返回 None。

    常见格式：`10 / 10`（取第一个数字为当前可买数量）、`库存 9 / 10`、`5`、
    `0 / 10`；含「不限」「无限」「充足」「∞」时视为不限制数量。
    """
    s = _unescape_text(str(text or "")).strip()
    if not s or any(k in s for k in ("不限", "无限", "充足", "∞")):
        return None
    m = re.search(r'(\d[\d,]*)', s)
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", "")))
    except Exception:
        return None


def parse_shop_buy_input(raw):
    """解析商店页购买输入，返回 `(商品 ID, 数量)`；格式不合法返回 None。

    支持 `17`（数量 1）以及 `17x2`、`17*2`、`17×2`、`17 2`（数量 2）。
    商品 ID 和数量都必须是正整数；数量为 0、负数或带其它文字都视为不合法。
    """
    s = str(raw or "").strip()
    m = re.match(r'^(\d+)(?:(?:\s*[xX*×]\s*|\s+)(\d+))?$', s)
    if not m:
        return None
    sid = int(m.group(1))
    qty = int(m.group(2)) if m.group(2) else 1
    if sid <= 0 or qty <= 0:
        return None
    return sid, qty


def do_buy_item(client, cfg, item_id, confirm=False, quantity=1):
    """购买一个工具商店商品，走真实流程：详情预检 → 加购 → 付款台结算 → 核验。

    真实站点（DBTech Shop 2.x）的 `/tool-shop/<id>/purchase` 页面按钮是
    「加入购物车」，POST 只把道具放进购物车，不会扣款；实际结算在付款台
    `/tool-shop/checkout`，POST `/tool-shop/checkout/update`，提交
    `_xfToken`、`cart_keys[]`、`quantity[<key>]` 和 `purchase=""`。旧模板
    按钮为「购买 / 确认」时仍按直接购买提交（兼容旧页面）。

    参数：
      - confirm=False：只做只读预检（详情页 + 库存 + 余额 + 在售状态），
        不请求购买页、不 POST，用于面板 / 命令行的预览和确认提示；
      - confirm=True：执行真实购买，会扣款，调用方必须已获得用户确认；
      - quantity：购买数量，默认 1；必须是大于等于 1 的整数（接受数字或
        纯数字字符串），0、负数、小数、布尔值和其它文本直接返回错误，
        不发出任何请求；按「单价 × 数量」检查余额与详情页库存。

    返回字典包含旧字段（ok / item / price / currency / message / group /
    limit / wallet / balance_ok）以及 v2.6.6 新增字段：quantity、cost、
    cart_added、delivered、charged、wallet_after、inventory_item、flow，
    以及 v2.6.9 新增的 stock、stock_limit、stock_ok。
    数量非法、库存不足、余额不足或商品不可售时，在打开购买页 / 提交表单前
    直接返回原因。
    """
    sid = str(int(item_id))
    raw_qty = 1 if quantity is None else quantity
    qty = None
    if not isinstance(raw_qty, bool):
        try:
            if isinstance(raw_qty, float):
                if not raw_qty.is_integer():
                    raise ValueError
                qty = int(raw_qty)
            elif isinstance(raw_qty, str):
                if not re.match(r'^[+-]?\d+$', raw_qty.strip()):
                    raise ValueError
                qty = int(raw_qty.strip())
            else:
                qty = int(raw_qty)
        except Exception:
            qty = None
    res = {"ok": False, "item": None, "price": None, "currency": "", "message": "",
           "group": "", "limit": "", "stock": "", "stock_limit": None,
           "stock_ok": True, "wallet": {}, "balance_ok": True,
           "quantity": qty, "cost": None, "cart_added": False,
           "delivered": False, "charged": False, "wallet_after": None,
           "inventory_item": None}
    if qty is None or qty < 1:
        res["quantity"] = None
        res["message"] = "购买数量要是大于等于 1 的整数（收到：%r）" % (raw_qty,)
        return res
    shop_path = "/tool-shop/%s/" % sid
    purchase_path = "/tool-shop/%s/purchase" % sid
    # 第 1 步：读取商品详情页，取得名称、单价、用户组、限购与钱包余额。
    status, html = client.get(shop_path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("商品页返回 HTTP %s" % status)
    tm = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    res["item"] = _clean_attr(tm.group(1)) if tm else ("商品 %s" % sid)
    # 详情页价格在「价格信息」的 pairs--price 行（如「1 紫水晶」）；
    # 旧模板把价格放在购买按钮文字里，作为兜底。
    ptxt = ""
    pm = re.search(r'<dl\b[^>]*class="[^"]*pairs--price[^"]*"[^>]*>.*?'
                   r'<dt>\s*价格\s*</dt>\s*<dd[^>]*>(.*?)</dd>', html, re.S)
    if pm:
        ptxt = _unescape_text(pm.group(1))
    if not ptxt:
        pm2 = re.search(r'class="[^"]*\bbutton--purchase[^"]*"[^>]*>.*?</i>\s*(.*?)</a>', html, re.S)
        if pm2:
            ptxt = _unescape_text(pm2.group(1))
    p = re.search(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', ptxt) if ptxt else None
    if p:
        res["price"] = _num(p.group(1))
        res["currency"] = p.group(2)
    if res["price"] is not None:
        res["cost"] = res["price"] * qty
    detail = parse_shop_item_detail(html)
    res["group"] = detail.get("group") or ""
    res["limit"] = detail.get("limit") or ""
    res["stock"] = detail.get("stock") or ""
    res["stock_limit"] = _shop_stock_limit(res["stock"])
    res["wallet"] = detail.get("wallet") or {}
    on_sale = bool(re.search(r'href="/tool-shop/%s/purchase"' % sid, html))
    res["available"] = on_sale
    # 在售商品的库存上限明确且小于购买数量时直接拦下，不进入购买页。
    if on_sale and res["stock_limit"] is not None and qty > res["stock_limit"]:
        res["stock_ok"] = False
        res["message"] = "库存不足：当前可买 %d 件，想买 %d 件" % (res["stock_limit"], qty)
        return res
    # 第 2 步：余额前置检查。金额明确且页面读到了对应币种余额时，不足就直接
    # 返回，不进入购买页，也不产生任何 POST。
    if res["price"] is not None and res["currency"] and res["currency"] in res["wallet"]:
        have = res["wallet"][res["currency"]]
        need = res["price"] * qty
        if have + 1e-9 < need:
            res["balance_ok"] = False
            price_part = "%s %s" % (fmt_money(need), res["currency"])
            if qty > 1:
                price_part += "（%s × %d）" % (fmt_money(res["price"]), qty)
            res["message"] = "余额不足：需要 %s，当前只有 %s %s（差 %s）" % (
                price_part, fmt_money(have), res["currency"], fmt_money(need - have))
            return res
    # 第 3 步：未确认时只返回预览信息，不访问购买页。
    if not confirm:
        if not on_sale:
            res["message"] = "未确认，没有提交购买（该商品当前已售罄或已下架）"
        elif res["group"] and res["group"] not in ("无限制", "不限"):
            res["message"] = "未确认，没有提交购买（该道具仅限「%s」购买）" % res["group"]
        else:
            res["message"] = "未确认，没有提交购买"
        return res
    if not on_sale:
        res["message"] = "商品已售罄或已下架，没有提交购买"
        return res
    # 第 4 步：读取购买页，根据按钮文字选择「购物车结算」或「直接购买」。
    status, ph = client.get(purchase_path)
    if is_waf(status, ph):
        raise WafBlocked()
    if status >= 400:
        raise RuntimeError("购买页返回 HTTP %s" % status)
    info = _purchase_form_info(ph, purchase_path)
    if info.get("uses_cart"):
        return _buy_via_cart(client, res, sid, qty, info, shop_path, purchase_path)
    # 旧模板 / 直接购买页：按钮本身就是「购买 / 确认」，POST 后即完成购买。
    if not info.get("form_found"):
        if info.get("blocked_reason"):
            res["message"] = "暂时不能购买：" + info["blocked_reason"]
        else:
            res["message"] = "购买页没找到提交表单（可能需要浏览器验证或页面改版）"
        return res
    if info.get("blocked_reason"):
        res["message"] = "暂时不能购买：" + info["blocked_reason"]
        return res
    action = info.get("action") or purchase_path
    data = dict(info.get("fields") or [])
    # 表单里的数量字段名可能是 quantity / amount / count / quantity[...]，
    # 命中哪个就改哪个；都没有时补一个 quantity 字段。
    qset = False
    for k in list(data.keys()):
        kl = k.lower()
        if kl in ("quantity", "amount", "count") or kl.startswith("quantity["):
            data[k] = str(qty)
            qset = True
    if not qset:
        data["quantity"] = str(qty)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(action) or purchase_path, data, headers={
        "Referer": BASE + shop_path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _xf_response_error(rh)
    if err:
        res["message"] = "购买失败：" + err
        return res
    resp_ok = _xf_response_success(rh)
    if not resp_ok and any(k in rh for k in ("已购买", "成功购买")):
        resp_ok = True
    # 第 5 步：查背包页确认到货。直接购买模板没有付款台可对照，背包命中商品名
    # 或响应带成功信号都算成功；两者都没有时给出可能的限制提示。
    inv_ok = False
    try:
        st2, ih = client.get("/tool-shop/inventory/")
        if is_waf(st2, ih):
            raise WafBlocked()
        if st2 == 200 and res["item"] and res["item"][:6] in ih:
            inv_ok = True
    except WafBlocked:
        raise
    except Exception:  # noqa
        pass
    ok = inv_ok or resp_ok
    res["ok"] = ok
    res["delivered"] = bool(inv_ok or ok)
    if ok:
        res["message"] = ("购买成功" if inv_ok or not resp_ok
                          else "购买成功（背包页暂时没刷新出来，可稍后手动查看）")
    else:
        hint = ""
        if res["group"] and res["group"] not in ("无限制", "不限"):
            hint = "；该道具仅限「%s」购买" % res["group"]
        res["message"] = "提交了购买表单，但页面没有返回成功提示（可能余额不足、限购或权限不足%s）" % hint
    return res


def _buy_via_cart(client, res, sid, qty, info, shop_path, purchase_path):
    """购物车购买流程：加购 → 付款台提交 `purchase` → 核验到货与扣款。

    流程与字段：
      1. 先 GET `/tool-shop/checkout`，记录购物车内容、钱包和背包基线；
         目标商品已在购物车时不重复加购，直接进入结算。
      2. 需要加购时，按购买页表单字段提交 `/tool-shop/<id>/purchase`，
         数量字段名沿用页面原有的 `quantity`（或 `quantity[...]` 等）。
         加购后重新读取付款台，确认目标商品出现；没出现时从响应和页面
         提取限额 / 权限等原因返回。
      3. 用付款台表单的 `_xfToken` 提交 `/tool-shop/checkout/update`：
         只勾选目标商品的 `cart_keys[]`，但带上购物车每一行的
         `quantity[<key>]`（目标行用请求数量，其它行保留原数量），并附加
         `purchase=""`。只结算目标商品，不结算购物车里的其它商品。
      4. 提交后重新读取付款台、背包和商品详情页钱包：优先以背包数量增加
         判定到货；其次用钱包扣款金额、成功响应、目标商品已从购物车移除
         作为辅助成功信号。明确失败时，只清理本次新加购的目标商品，
         用户原本就在购物车里的商品不动。

    返回更新后的 `res`，新增 / 更新 `flow="cart"`、`cart_added`、
    `delivered`、`charged`、`wallet_after`、`inventory_item` 等字段。
    """
    sid_int = int(sid)
    res["flow"] = "cart"
    # 1. 读取付款台与背包基线。目标商品已在购物车时跳过加购；背包基线用于
    # 结算后按数量差判断是否真的到货。
    st_c, ch = client.get("/tool-shop/checkout")
    if is_waf(st_c, ch):
        raise WafBlocked()
    if st_c >= 400:
        res["message"] = "付款台返回 HTTP %s，没有提交购买" % st_c
        return res
    cart = parse_shop_checkout(ch)
    inv_before = _fetch_inventory(client)
    target_items = [it for it in cart["items"] if int(it.get("id") or 0) == sid_int]
    # 只记录本次新加购的 key；失败清理只删除这些条目。
    added_keys = []
    if not target_items:
        # 2. 加购前先检查购买页是否已提示限额 / 售罄 / 下架。
        if info.get("blocked_reason"):
            res["message"] = "暂时不能购买：" + info["blocked_reason"]
            return res
        # 沿用购买页原有表单字段与数量字段名；没有数量字段时使用 quantity。
        data = {}
        qname = ""
        for k, v in info.get("fields") or []:
            data[k] = v
            kl = k.lower()
            if kl in ("quantity", "amount", "count") or kl.startswith("quantity["):
                qname = k
        if not qname:
            qname = "quantity"
        data[qname] = str(qty)
        human_pause(0.8, 2.0)
        action = resolve_site_url(info.get("action") or purchase_path) or purchase_path
        st_a, rh = client.post(action, data, headers={
            "Referer": BASE + purchase_path,
        })
        if is_waf(st_a, rh):
            raise WafBlocked()
        err = _xf_response_error(rh)
        if err:
            res["message"] = "加入购物车失败：" + err
            return res
        st_c2, ch = client.get("/tool-shop/checkout")
        if is_waf(st_c2, ch):
            raise WafBlocked()
        if st_c2 >= 400:
            res["message"] = "加购后付款台返回 HTTP %s" % st_c2
            return res
        cart = parse_shop_checkout(ch)
        target_items = [it for it in cart["items"] if int(it.get("id") or 0) == sid_int]
        if not target_items:
            # 加购没生效时依次从响应 HTML、JSON 错误、限额文案中提取原因。
            reason = ""
            try:
                reason = _purchase_form_info(rh, purchase_path).get("blocked_reason") or ""
            except Exception:
                reason = ""
            if not reason:
                reason = _xf_response_error(rh)
            if not reason:
                mm = re.search(r'已达限额[^<\n]{0,80}', rh or "")
                if mm:
                    reason = _unescape_text(mm.group(0)).strip()
            res["message"] = "没有加入购物车：" + (
                reason if reason else
                "提交后购物车里没有出现「%s」（可能限购、权限不足或页面改版）" % (
                    res.get("item") or ("商品 #%s" % sid)))
            return res
        added_keys = [it["key"] for it in target_items]
        res["cart_added"] = True

    target_items = [it for it in cart["items"] if int(it.get("id") or 0) == sid_int]
    if not target_items:
        res["message"] = "付款台里找不到该商品，没有提交购买"
        return res
    target_keys = [it["key"] for it in target_items]
    # 详情页没读到价格时，用付款台条目的金额 / 数量反推单价。
    if res.get("price") is None and target_items and target_items[0].get("amount") is not None:
        res["price"] = float(target_items[0]["amount"]) / max(1, int(target_items[0].get("quantity") or 1))
        res["currency"] = res.get("currency") or target_items[0].get("currency") or ""
        res["cost"] = res["price"] * qty
    # 加购后按付款台钱包再核一次余额：详情页已查过，这里处理中途变价或
    # 详情页钱包数据过期的情况；余额不足时只清理本次新加购的商品。
    cur = res.get("currency") or ""
    need = (res["price"] * qty) if res.get("price") is not None else None
    wallet_now = cart.get("wallet") or {}
    if cur and need is not None and cur in wallet_now and wallet_now[cur] + 1e-9 < need:
        cleaned = _cleanup_cart_items(client, added_keys) if added_keys else False
        res["balance_ok"] = False
        price_part = "%s %s" % (fmt_money(need), cur)
        if qty > 1:
            price_part += "（%s × %d）" % (fmt_money(res["price"]), qty)
        res["message"] = "余额不足：需要 %s，当前只有 %s %s（差 %s）%s" % (
            price_part, fmt_money(wallet_now[cur]), cur,
            fmt_money(need - wallet_now[cur]),
            "（已将该商品移出购物车）" if cleaned else "")
        return res
    # 3. 读取付款台表单 token，构造结算提交。只勾选 target_keys；其它行
    # 仍带上原数量，保持表单字段完整，但不会被结算。
    form = find_form(ch, action_keyword="/tool-shop/checkout/update")
    token = ""
    if form:
        for k, v in form[1]:
            if k == "_xfToken":
                token = v
                break
    if not form or not token:
        # 缺少 token 无法提交结算；清理本次加购，避免商品留在购物车。
        cleaned = _cleanup_cart_items(client, added_keys) if added_keys else False
        res["message"] = "付款台没找到结算表单或校验 token，没有提交购买" + (
            "（已将该商品移出购物车）" if cleaned else "")
        return res
    body = [("_xfToken", token)]
    for k in target_keys:
        body.append(("cart_keys[]", k))
    for it in cart["items"]:
        q = str(qty) if it["key"] in target_keys else str(it.get("quantity") or 1)
        body.append(("quantity[%s]" % it["key"], q))
    body.append(("purchase", ""))
    human_pause(0.8, 2.0)
    st_p, rh = client.post("/tool-shop/checkout/update", body, headers={
        "Referer": BASE + "/tool-shop/checkout",
    })
    if is_waf(st_p, rh):
        raise WafBlocked()
    err = _xf_response_error(rh)
    if err:
        # 站点明确返回错误：展示原始错误信息，并清理本次加购的商品。
        cleaned = _cleanup_cart_items(client, added_keys) if added_keys else False
        res["message"] = "购买失败：" + err + ("（已将该商品移出购物车）" if cleaned else "")
        return res
    # 4. 核验结果。读取三个独立来源：付款台目标商品是否消失、背包是否多出
    # 道具、详情页钱包是否扣款；任一步读取失败都按“未知”处理，不抛异常。
    cart_after = None
    try:
        st_ca, ch_after = client.get("/tool-shop/checkout")
        if is_waf(st_ca, ch_after):
            raise WafBlocked()
        if st_ca == 200:
            cart_after = parse_shop_checkout(ch_after)
    except WafBlocked:
        raise
    except Exception:
        cart_after = None
    still_in_cart = False
    if cart_after is not None:
        still_in_cart = any(int(it.get("id") or 0) == sid_int for it in cart_after["items"])
    inv_after = _fetch_inventory(client)
    wallet_after = None
    try:
        st3, dh = client.get(shop_path)
        if is_waf(st3, dh):
            raise WafBlocked()
        if st3 == 200:
            wallet_after = parse_shop_item_detail(dh).get("wallet") or {}
    except WafBlocked:
        raise
    except Exception:
        wallet_after = None
    res["wallet_after"] = wallet_after or {}
    # 扣款判定：同一币种余额减少量不少于「单价 × 数量」。
    charged = False
    if wallet_after and res.get("currency") and res.get("price") is not None:
        cur2 = res["currency"]
        before = (res.get("wallet") or {}).get(cur2)
        after = wallet_after.get(cur2)
        if before is not None and after is not None:
            need2 = res["price"] * qty
            if float(before) - float(after) >= need2 - 1e-6:
                charged = True
    # 到货判定：背包基线里没有该道具、结算后出现；或结算后数量比基线多。
    # 两次都读不到背包（None）时 delivered 为 False，交给下面的辅助信号判断。
    found_b, have_b = _inventory_quantity(inv_before, sid_int, res.get("item"))
    found_a, have_a = _inventory_quantity(inv_after, sid_int, res.get("item"))
    delivered = bool(found_a and ((not found_b) or have_a > have_b))
    inv_match = None
    if delivered and inv_after:
        for x in inv_after:
            if int(x.get("id") or 0) == sid_int:
                inv_match = x
                break
        if inv_match is None:
            inv_match = {"id": sid_int, "title": res.get("item") or "道具", "count": ""}
    resp_ok = _xf_response_success(rh)
    # 站点结算成功后会清空已购条目；背包 / 钱包读取失败或延迟刷新时，
    # 购物车已移除目标商品可作为辅助成功信号，提示用户稍后核对背包。
    cart_cleared = (cart_after is not None and not still_in_cart)
    res["delivered"] = delivered
    res["charged"] = charged
    res["inventory_item"] = inv_match
    # 结果优先级：背包已到货 > 钱包已扣款 > 响应成功 > 购物车已清空目标。
    if delivered:
        res["ok"] = True
        unit_title = (inv_match or {}).get("title") or res.get("item") or "道具"
        if have_a and float(have_a).is_integer():
            cnt_txt = " ×%d" % int(have_a)
        elif have_a:
            cnt_txt = " ×%s" % fmt_money(have_a)
        else:
            cnt_txt = ""
        res["message"] = "购买成功，已到背包：%s%s" % (unit_title, cnt_txt)
    elif charged or resp_ok or cart_cleared:
        res["ok"] = True
        if charged:
            res["message"] = "已扣款，购买成功（背包页暂时没读到该道具，可稍后手动查看）"
        elif resp_ok:
            res["message"] = "购买成功（背包页暂时没刷新出来，可稍后手动查看）"
        else:
            res["message"] = "已提交购买，购物车中已移除该商品（背包页暂时没读到，可稍后手动查看）"
    else:
        hint = ""
        if res.get("group") and res["group"] not in ("无限制", "不限"):
            hint = "；该道具仅限「%s」购买" % res["group"]
        res["message"] = "提交了购买表单，但页面没有返回成功提示（可能余额不足、限购或权限不足%s）" % hint
        if added_keys and still_in_cart:
            if _cleanup_cart_items(client, added_keys):
                res["message"] += "（已将该商品移出购物车）"
    return res


def _find_thread_item_action(html, kind=None):
    """在主题页里找「使用顶贴卡 / 高亮卡」的表单。

    返回 (action, fields, matched_text) 或 None。kind 为 bump / highlight 时
    优先匹配对应关键字；找不到精确匹配时再退回任何 /tool-shop/ 或 bump 表单。
    """
    keys = []
    if kind == "bump":
        keys = ["顶贴", "bump"]
    elif kind == "highlight":
        keys = ["高亮", "highlight", "style"]
    cands = []
    for action, method, fields, tag in iter_forms(html):
        if method != "post":
            continue
        # 把 form 开标签和后面 600 字符（按钮文字通常紧跟在里面）一起纳入匹配
        pos = html.find(tag)
        text = html[pos:pos + 600] if pos >= 0 else tag
        low = (action + " " + text).lower()
        if "openbonus" in low or "add-reply" in low or "search" in low or "cookies" in low:
            continue
        if keys and any(k.lower() in low for k in keys):
            cands.insert(0, (action, fields, _unescape_text(text)[:60]))
        elif "/tool-shop/" in action or "bump" in low or "顶贴" in low or "高亮" in low:
            cands.append((action, fields, _unescape_text(text)[:60]))
    return cands[0] if cands else None


def do_thread_item_action(client, cfg, thread, kind="bump"):
    """尝试在主题页使用背包里的顶贴卡 / 高亮卡。

    thread 可以是完整 URL、/threads/xxx/ 或 slug。页面没有可用表单时返回
    {ok: False, reason: ...}。
    """
    raw = str(thread or "").strip()
    if not raw:
        return {"ok": False, "reason": "没填主题"}
    if raw.startswith("http"):
        p = resolve_site_url(raw)
        if not p:
            return {"ok": False, "reason": "主题地址不是本站"}
        path = p
    elif raw.startswith("/"):
        path = raw
    else:
        path = "/threads/%s/" % raw
    status, html = client.get(path)
    if is_waf(status, html):
        raise WafBlocked()
    if status >= 400:
        return {"ok": False, "reason": "主题页返回 HTTP %s" % status}
    found = _find_thread_item_action(html, kind=kind)
    if not found:
        return {"ok": False, "reason": "主题页没找到「%s」可用的表单入口（可能背包里没对应卡或页面改版）" % kind}
    action, fields, matched = found
    data = dict(fields)
    human_pause(0.8, 2.0)
    status, rh = client.post(resolve_site_url(action) or path, data, headers={
        "Referer": BASE + path,
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(status, rh):
        raise WafBlocked()
    err = _page_error(rh)
    if err:
        return {"ok": False, "reason": "提交失败：" + err}
    return {"ok": True, "reason": "已提交（入口：%s）" % matched, "thread": path}


def maybe_auto_shop(client, cfg, state=None, on_msg=None):
    """自动顶贴 / 高亮：默认关闭，开启后受每日预算和最低余额双重限制。

    流程：依次处理配置里的主题 → 先尝试直接使用已有卡 → 不行再买一张卡
    （受 bump_budget_per_day / min_gold_reserve 限制）后重试。每个主题每天
    只试一次（state.shop_attempts），任何一步失败只记日志，不中断主流程。
    """
    sc = cfg.get("shop") or {}
    res = {"bumped": 0, "highlighted": 0, "bought": 0, "skipped": 0, "reasons": []}
    if not sc.get("enabled", False):
        res["reasons"].append("工具商店自动化未开启")
        return res
    today = time.strftime("%Y-%m-%d")
    if state is not None:
        att = state.setdefault("shop_attempts", {})
        if att.get("date") != today:
            state["shop_attempts"] = {"date": today, "spent": 0.0, "items": {}}
            att = state["shop_attempts"]
    else:
        att = {"date": today, "spent": 0.0, "items": {}}
    attempts = att.setdefault("items", {})
    # 每日花费按「顶贴 / 高亮」分别记账，各自有自己的预算上限。
    # 老 state.json 里的 spent 是单个数字，读进来当成顶贴已花。
    raw_spent = att.get("spent")
    if isinstance(raw_spent, dict):
        spent_by = {"bump": float(raw_spent.get("bump") or 0),
                    "highlight": float(raw_spent.get("highlight") or 0)}
    else:
        spent_by = {"bump": float(raw_spent or 0), "highlight": 0.0}

    def log(msg):
        """把原因追加到结果列表，并同步通知可选的 on_msg 回调。"""
        res["reasons"].append(msg)
        if on_msg:
            on_msg(msg)

    def do_kind(kind, enabled, threads, item_id, item_cost, budget=None):
        """处理自动商店中的一类操作（bump / highlight）。

        参数：
            kind: "bump" 或 "highlight"，用于去重键与分开记账。
            enabled: 该类操作是否开启。
            threads: 目标主题 URL / slug 列表。
            item_id: 对应道具 ID。
            item_cost: 单次价格，用于预算与结果汇总。
            budget: 该类操作的每日预算上限；None 表示不限制。
        行为：
            跳过已尝试过的主题（state.shop_attempts.items），在预算内调用
            do_thread_item_action()；失败、WAF 或异常按原有状态标记处理。
        """
        if not enabled:
            return
        if not threads:
            res["skipped"] += 1
            return
        for th in threads:
            tkey = "%s:%s" % (kind, th)
            if tkey in attempts:
                continue
            attempts[tkey] = "trying"
            try:
                act = do_thread_item_action(client, cfg, th, kind=kind)
                if act.get("ok"):
                    attempts[tkey] = "ok"
                    if kind == "bump":
                        res["bumped"] += 1
                    else:
                        res["highlighted"] += 1
                    log("%s成功：%s" % ("顶贴" if kind == "bump" else "高亮", th))
                    continue
                # 直接用卡不行：看预算和余额是否允许买卡
                cost = float(item_cost or 0)
                if budget is not None and spent_by[kind] + cost > float(budget):
                    attempts[tkey] = "over-budget"
                    log("%s跳过（今日预算不够）：%s" % (kind, th))
                    continue
                if res_wallet is not None:
                    reserve = float(sc.get("min_gold_reserve", 1000) or 0)
                    total_spent = sum(spent_by.values())
                    if float(res_wallet) - total_spent - cost < reserve:
                        attempts[tkey] = "low-balance"
                        log("%s跳过（余额低于保留线）：%s" % (kind, th))
                        continue
                buy = do_buy_item(client, cfg, item_id, confirm=True)
                if not buy.get("ok"):
                    attempts[tkey] = "buy-failed"
                    log("%s买卡没成：%s" % (kind, buy.get("message") or ""))
                    continue
                res["bought"] += 1
                spent_by[kind] += cost
                att["spent"] = dict(spent_by)
                act2 = do_thread_item_action(client, cfg, th, kind=kind)
                if act2.get("ok"):
                    attempts[tkey] = "ok"
                    if kind == "bump":
                        res["bumped"] += 1
                    else:
                        res["highlighted"] += 1
                    log("%s成功（新买卡）：%s" % ("顶贴" if kind == "bump" else "高亮", th))
                else:
                    attempts[tkey] = "use-failed"
                    log("%s卡买了但没用上：%s" % (kind, act2.get("reason") or ""))
            except WafBlocked:
                attempts.pop(tkey, None)
                raise
            except Exception as e:  # noqa
                attempts[tkey] = "error"
                log("%s出错：%s" % (kind, str(e)[:60]))

    res_wallet = None
    try:
        _, snap = fetch_home(client)
        res_wallet = snap.get("wallet")
    except WafBlocked:
        raise
    except Exception:  # noqa
        pass
    do_kind("bump", sc.get("auto_bump", False), list(sc.get("bump_threads") or []),
            sc.get("bump_item_id", 17), sc.get("bump_item_cost", 100),
            budget=sc.get("bump_budget_per_day", 100))
    do_kind("highlight", sc.get("auto_highlight", False), list(sc.get("highlight_threads") or []),
            sc.get("highlight_item_id", 9), sc.get("highlight_item_cost", 500),
            budget=sc.get("highlight_budget_per_day", 500))
    return res
