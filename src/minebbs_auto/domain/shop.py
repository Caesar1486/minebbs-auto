def parse_shop_items(html):
    """解析 /tool-shop/ 商品列表。

    返回 [{id, title, price, currency, purchase_url, stock, sold,
           available, status}]。
    页面每个商品是 <div class="itemList-item structItem ...">。标题要跳过
    前面的头像链接（<a><img></a>），优先取 structItem-title 里带
    data-tp-primary 的标题链接；售罄/下架商品没有购买价链接，用 label 里的
    「已售罄」作为状态，available=False。
    """
    out = []
    starts = [m.start() for m in re.finditer(r'<div\b[^>]*class="itemList-item\b', html)]
    for i, st in enumerate(starts):
        block = html[st:starts[i + 1] if i + 1 < len(starts) else len(html)]
        idm = re.search(r'href="/tool-shop/(\d+)/"', block)
        if not idm:
            continue
        sid = idm.group(1)
        # 标题区域优先；有些旧模板没有 structItem-title，就回退到整个商品块
        tr = re.search(r'<div\b[^>]*class="[^"]*structItem-title[^"]*"[^>]*>(.*?)</div>', block, re.S)
        title_region = tr.group(1) if tr else block
        title = ""
        # 第一优先：data-tp-primary="on" 的标题链接（属性顺序不确定，整段匹配）
        for am in re.finditer(r'<a\b[^>]*href="/tool-shop/%s/"[^>]*>(.*?)</a>' % sid, title_region, re.S):
            full = am.group(0)
            tag = full[:full.find(">") + 1] if ">" in full else full
            inner = am.group(1)
            if "<img" in inner.lower():
                continue
            txt = _unescape_text(inner)
            if not txt:
                continue
            if "data-tp-primary" in tag:
                title = txt
                break
            if not title:
                title = txt
        # 再兜底：整个块里找任意标题链接（非图片）或 img alt
        if not title:
            for am in re.finditer(r'<a\b[^>]*href="/tool-shop/%s/"[^>]*>(.*?)</a>' % sid, block, re.S):
                if "<img" in am.group(1).lower():
                    continue
                txt = _unescape_text(am.group(1))
                if txt:
                    title = txt
                    break
        if not title:
            alt = re.search(r'<img\b[^>]*alt="([^"]+)"', title_region)
            if alt:
                title = _clean_attr(alt.group(1))
        price_m = re.search(r'href="/tool-shop/%s/purchase"[^>]*>(.*?)</a>' % sid, block, re.S)
        price_txt = _unescape_text(price_m.group(1)) if price_m else ""
        pm = re.search(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', price_txt)
        status = ""
        # 标题区的 label 也可能是价格（如「1 紫水晶」），只认售罄/下架类状态词
        for sm in re.finditer(r'<span\b[^>]*class="[^"]*label[^"]*"[^>]*>(.*?)</span>',
                              title_region or block, re.S):
            st_txt = _unescape_text(sm.group(1)).strip()
            if any(k in st_txt for k in ("售罄", "下架", "停售", "暂停", "不可")):
                status = st_txt
                break
        available = bool(pm)
        if not available and not status:
            status = "暂不可购买"
        stock = sold = ""
        sm = re.search(r"<dt>\s*库存\s*</dt>\s*<dd>\s*(.*?)\s*</dd>", block, re.S)
        if sm:
            stock = _unescape_text(sm.group(1))
        dm = re.search(r"<dt>\s*销量\s*</dt>\s*<dd>\s*(.*?)\s*</dd>", block, re.S)
        if dm:
            sold = _unescape_text(dm.group(1))
        out.append({
            "id": int(sid),
            "title": title or ("商品 %s" % sid),
            "price": _num(pm.group(1)) if pm else None,
            "currency": pm.group(2) if pm else "",
            "purchase_url": "/tool-shop/%s/purchase" % sid,
            "stock": stock, "sold": sold,
            "available": available, "status": status,
        })
    return out

def parse_inventory(html):
    """解析 /tool-shop/inventory/ 背包页：返回 [{id, title, count, expiry}]。

    返回值每一项对应背包里的一行道具：
      - id：整数商品 ID，来自 `/tool-shop/<id>/` 标题链接；
      - title：标题文字（跳过头像 `<img>` 链接，避免把图标当成标题）；
      - count：字符串形式的数量，读不到时为空串 `""`（不是 0，调用方用
        `_inv_count()` / `_inventory_quantity()` 判断是否已知）；
      - expiry：到期时间文字，读不到为空串。

    解析顺序：
      1. 只截取 `p-body-pageContent` 到 `<footer>` 之间的正文，减少导航栏噪声；
      2. 优先按 `<tr>`、`dataList-row`、`<li>` 行逐个解析，把「数量 / 剩余 /
         次数」「xN」「过期 / 到期 / 有效期」的匹配限制在当前行内；
      3. 有行结构但它没解析出道具时，若页面含「没有要显示的项目」就返回 []；
      4. 页面没有行结构时，退回全页链接扫描，用链接前后 200 / 600 字符作为
         上下文，兼容旧版页面结构。
    """
    html = html or ""
    main = html
    pm = re.search(r'<div\b[^>]*class="[^"]*p-body-pageContent[^"]*"[^>]*>', html, re.I)
    if pm:
        start = pm.end()
        end = html.find("<footer", start)
        main = html[start:end if end > 0 else len(html)]
    link_re = re.compile(r'<a\b[^>]*href="/tool-shop/(?:inventory/)?(\d+)/?"[^>]*>(.*?)</a>', re.S | re.I)

    def _row_item(am, context):
        """把一条商品链接和所在行上下文解析成背包条目。

        跳过含 <img> 的头像链接与过短标题；数量依次匹配「数量/剩余/次数」
        与「xN / ×N」，到期时间匹配「过期/到期/有效期」后的日期片段。
        返回 {id, title, count, expiry}，不是有效商品返回 None。
        """
        inner = am.group(2)
        if "<img" in inner.lower():
            return None
        title = _unescape_text(inner)
        if len(title) < 2:
            return None
        ctx_txt = _unescape_text(context)
        count = ""
        cm = re.search(r'(?:数量|剩余|次数)\s*[:：]?\s*(\d+)', ctx_txt)
        if not cm:
            cm = re.search(r'[x×]\s*(\d+)', ctx_txt, re.I)
        if cm:
            count = cm.group(1)
        expiry = ""
        em = re.search(r'(?:过期|到期|有效期)\s*[:：]?\s*([0-9][0-9/:\-. ]{3,24})', ctx_txt)
        if em:
            expiry = em.group(1).strip()
        return {"id": int(am.group(1)), "title": title, "count": count, "expiry": expiry}

    out = []
    # 优先按表格行 / 列表项 / dataList 行解析，把字段匹配限制在当前行内。
    containers = re.findall(r'<tr\b[^>]*>.*?</tr>', main, re.S | re.I)
    if not containers:
        containers = re.findall(r'<div\b[^>]*class="[^"]*dataList-row[^"]*"[^>]*>.*?(?=<div\b[^>]*class="[^"]*dataList-row|$)', main, re.S | re.I)
    if not containers:
        containers = re.findall(r'<li\b[^>]*>.*?</li>', main, re.S | re.I)
    for row in containers:
        if "/tool-shop/" not in row:
            continue
        for am in link_re.finditer(row):
            item = _row_item(am, row)
            if item:
                out.append(item)
    if out:
        return out
    # 只有空提示、没有任何道具链接：就是空背包。
    if "没有要显示的项目" in main:
        return []
    # 没有行结构的旧页面 / 测试样本：全页扫描，上下文取链接附近一段。
    for am in link_re.finditer(main):
        ctx = main[max(0, am.start() - 200):am.end() + 600]
        item = _row_item(am, ctx)
        if item:
            out.append(item)
    return out


def parse_shop_item_detail(html):
    """解析道具详情页的购买条件与钱包余额。

    返回 {group, limit, stock, wallet: {金粒/钻石/紫水晶: float}, notice}。
    详情页把可购买用户组、限购、库存放在 pairs 行里；钱包在 block wallet 的
    dt/dd 中。买之前先读这些，能在提交表单前拦住余额不足，并把权限限制说清楚。
    """
    def _pair(label):
        """从详情页的 dt/dd 行读取 label 对应的文本；找不到返回空串。"""
        m = re.search(r'<dt>\s*' + re.escape(label) + r'\s*</dt>\s*<dd[^>]*>(.*?)</dd>',
                      html, re.S)
        return _unescape_text(m.group(1)) if m else ""

    wallet = {}
    for cur in ("金粒", "钻石", "紫水晶"):
        m = re.search(r'<dt>\s*' + cur + r'\s*</dt>\s*<dd[^>]*>\s*([\d,.]+)\s*</dd>',
                      html, re.S)
        if m:
            wallet[cur] = _num(m.group(1))
    notice = ""
    nm = re.search(r'<div[^>]*class="[^"]*\bbbWrapper\b[^"]*"[^>]*>(.*?)</div>', html, re.S)
    if nm:
        notice = _unescape_text(nm.group(1))
    return {
        "group": _pair("可购买用户组"),
        "limit": _pair("限购"),
        "stock": _pair("库存"),
        "wallet": wallet,
        "notice": notice,
    }


def _form_block_html(html, action_keyword=None, class_keyword=None):
    """找到第一个匹配的 `<form>` 并返回 `(action, 表单内部 HTML, form 开标签)`。

    参数：
      - html：整页 HTML；
      - action_keyword：可选过滤词。同时检查 `action` 属性和表单内部前 400
        个字符（有些 XenForo 表单把提交地址放在隐藏字段或按钮上，action 本身
        可能为空），任一命中就接受；
      - class_keyword：可选过滤词，要求出现在 `<form ...>` 开标签里。

    用途：付款台 / 购买页可能还有搜索框、删除按钮等其它表单，`find_form()`
    只负责抽字段，这里额外拿到表单内部 HTML，供按钮文字识别和分行解析使用。
    找不到返回 None；未闭合的 `<form>` 会跳过，防止把后续整页内容算进表单。
    """
    low = html.lower()
    for fm in re.finditer(r"<form\b[^>]*>", html, re.I):
        tag = fm.group(0)
        if class_keyword and class_keyword not in tag:
            continue
        end = low.find("</form>", fm.end())
        if end < 0:
            continue
        inner = html[fm.end():end]
        attrs = _tag_attrs(tag)
        action = attrs.get("action", "")
        if action_keyword and action_keyword not in (action + " " + inner[:400]):
            continue
        return action, inner, tag
    return None


def _shop_parse_amount(text):
    """从「500 金粒」这种文字里取 `(金额, 币种)`，读不到返回 `(None, "")`。

    支持带千分位逗号的数字（`1,000 金粒`），金额统一转 float；只认商店的三种
    货币（金粒 / 钻石 / 紫水晶），避免把库存、次数等普通数字误当成价格。
    """
    m = re.search(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', str(text or ""))
    if not m:
        return None, ""
    try:
        return _num(m.group(1)), m.group(2)
    except Exception:
        return None, ""


def _shop_wallet(html):
    """从详情页 / 付款台的「钱包」块读余额，返回 `{币种: 数值}`（float）。

    站点有两种钱包块标记：`data-widget-definition="dbtech_shop_wallet"` 或
    `class="block wallet..."`。找到后截取后续 5000 个字符匹配
    `<dt>币种</dt><dd>数字</dd>`，限定在钱包块范围内，避免误读页面其它金额；
    找不到标记时扫描整页，兼容旧页面结构。只写入页面实际出现的币种，
    未出现的币种由调用方按“未知”处理。
    """
    html = html or ""
    pos = -1
    for kw in ('data-widget-definition="dbtech_shop_wallet"',
               'class="block wallet', "class='block wallet"):
        pos = html.find(kw)
        if pos >= 0:
            break
    seg = html[pos:pos + 5000] if pos >= 0 else html
    wallet = {}
    for cur in ("金粒", "钻石", "紫水晶"):
        m = re.search(r'<dt>\s*' + cur + r'\s*</dt>\s*<dd[^>]*>\s*([\d,.]+)\s*</dd>', seg, re.S)
        if m:
            wallet[cur] = _num(m.group(1))
    return wallet


def parse_shop_checkout(html):
    """解析 `/tool-shop/checkout` 付款台页面。

    返回字典：
      - items：购物车条目列表，每项 `{key, id, title, variant, quantity,
        amount, currency}`；
      - count：条目数；
      - total：`{币种: 总金额}`，只统计「总金额」后面的 `<ul><li>`；
      - wallet：钱包余额 `{币种: 数值}`；
      - token：结算表单的 `_xfToken`；
      - action：结算表单 action，默认 `/tool-shop/checkout/update`；
      - empty：购物车是否为空；
      - has_form：页面是否找到结算表单。

    关键字段 `key` 是结算表单里 `cart_keys[]` 的值（真实站点形如
    `136214-9-0`，依次为用户 ID、商品 ID、规格序号），提交购买或删除时
    必须原样带回。每条商品的解析方式：
      1. 以表单内的 `input[name="cart_keys[]"]` 为定位点，向上找最近的 `<tr>`；
         表格结构不存在时用输入框前后 600 / 1200 字符作为行范围；
      2. 标题取行内 `/tool-shop/<id>/` 链接文字，跳过图片链接；链接缺失时
         从 key 的第二段取商品 ID；
      3. 规格取 `dataList-hint` 的文字；
      4. 数量取行内 `input[name="quantity[<key>]"]` 的 value，缺失或非法按 1；
      5. 金额先倒序找行内最后一个带货币的 `<td>`，找不到再扫描整行最后一个
         「数字 + 币种」组合。
    """
    html = html or ""
    form = find_form(html, action_keyword="/tool-shop/checkout/update")
    block = _form_block_html(html, action_keyword="/tool-shop/checkout/update")
    # 只在结算表单内部找商品行，避免页面其它表单里的同名输入框干扰。
    scope = block[1] if block else html
    token = ""
    action = "/tool-shop/checkout/update"
    if form:
        action = form[0] or action
        for k, v in form[1]:
            if k == "_xfToken":
                token = v
                break
    items = []
    for cm in re.finditer(r'<input\b[^>]*>', scope, re.I):
        attrs = _tag_attrs(cm.group(0))
        if attrs.get("name") != "cart_keys[]":
            continue
        key = str(attrs.get("value") or "").strip()
        if not key:
            continue
        # 定位当前输入框所在的商品行；优先使用表格行，非表格页面按字符窗口兜底。
        row_start = scope.rfind("<tr", 0, cm.start())
        row_end = scope.find("</tr>", cm.end())
        if row_start < 0 or row_end < 0:
            row_start = max(0, cm.start() - 600)
            row_end = min(len(scope), cm.end() + 1200)
        row = scope[row_start:row_end]
        sid = 0
        title = ""
        for am in re.finditer(r'<a\b[^>]*href="/tool-shop/(\d+)/"[^>]*>(.*?)</a>', row, re.S | re.I):
            inner = am.group(2)
            if "<img" in inner.lower():
                continue
            txt = _unescape_text(inner)
            if txt:
                sid = int(am.group(1))
                title = txt
                break
        if not sid:
            parts = key.split("-")
            if len(parts) >= 2 and parts[1].isdigit():
                sid = int(parts[1])
        variant = ""
        vm = re.search(r'<span\b[^>]*class="[^"]*dataList-hint[^"]*"[^>]*>(.*?)</span>', row, re.S)
        if vm:
            variant = _unescape_text(vm.group(1))
        qty = 1
        for im in re.finditer(r'<input\b[^>]*>', row, re.I):
            ia = _tag_attrs(im.group(0))
            if ia.get("name") == "quantity[%s]" % key:
                try:
                    qty = max(1, int(float(ia.get("value") or 1)))
                except Exception:
                    qty = 1
                break
        amount = None
        currency = ""
        tds = re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S | re.I)
        for td in reversed(tds):
            amount, currency = _shop_parse_amount(_unescape_text(td))
            if amount is not None:
                break
        if amount is None:
            found = re.findall(r'([\d,.]+)\s*(金粒|钻石|紫水晶)', _unescape_text(row))
            if found:
                amount = _num(found[-1][0])
                currency = found[-1][1]
        items.append({
            "key": key,
            "id": sid,
            "title": title or (("商品 %d" % sid) if sid else "道具"),
            "variant": variant,
            "quantity": qty,
            "amount": amount,
            "currency": currency,
        })
    total = {}
    idx = html.find("总金额")
    if idx >= 0:
        seg = html[idx:idx + 1200]
        # 总金额在 `</b><ul><li>金额</li></ul>` 中；限定在 <ul> 内，防止把
        # 后面的钱包余额行计入总金额。
        um = re.search(r'</b>\s*<ul[^>]*>(.*?)</ul>', seg, re.S)
        if um:
            for li in re.findall(r'<li\b[^>]*>(.*?)</li>', um.group(1), re.S | re.I):
                amount, cur = _shop_parse_amount(_unescape_text(li))
                if amount is not None and cur:
                    total[cur] = total.get(cur, 0.0) + amount
    return {
        "items": items,
        "count": len(items),
        "total": total,
        "wallet": _shop_wallet(html),
        "token": token,
        "action": action,
        "empty": not items,
        "has_form": bool(form),
    }


def _purchase_form_info(html, purchase_path=None):
    """解析 `/tool-shop/<id>/purchase` 页面：表单、按钮文字与拦截原因。

    DBTech Shop 2.x 的按钮是「加入购物车」，POST 只把道具放进购物车，实际
    扣款和发货在 `/tool-shop/checkout/update`（按钮 `name="purchase"`）；
    旧模板或直接购买页的按钮是「购买 / 确认」，POST 即完成购买。`uses_cart`
    用来区分两种流程。

    返回字典：
      - form_found：是否找到购买 / 加购表单；
      - uses_cart：按钮文字里是否含「购物车」，True 走购物车结算；
      - action：表单 action；
      - fields：表单字段 `[(name, value), ...]`；
      - buttons：表单内按钮文字列表；
      - blocked_reason：页面上的限额 / 售罄 / 下架 / 库存不足提示或错误块，
        没有则为空串。
    """
    form = find_form(html, action_keyword=purchase_path or "/purchase")
    block = _form_block_html(html, action_keyword=purchase_path or "/purchase")
    buttons = []
    if block:
        for bm in re.finditer(r'<button\b[^>]*>(.*?)</button>', block[1], re.S | re.I):
            txt = _unescape_text(bm.group(1))
            if txt:
                buttons.append(txt)
    scope = html or ""
    # 拦截提示通常在正文靠前位置；限制扫描范围，避免把页脚等处的同名文字算进来。
    pm = re.search(r'<div\b[^>]*class="[^"]*p-body-pageContent[^"]*"[^>]*>', scope, re.I)
    if pm:
        scope = scope[pm.start():pm.start() + 15000]
    blocked = ""
    for pat in (r'已达限额[^<\n]{0,80}', r'已售罄', r'已下架', r'暂停购买', r'库存不足'):
        mm = re.search(pat, scope)
        if mm:
            blocked = _unescape_text(mm.group(0)).strip()
            break
    if not blocked:
        err = _page_error(scope) or _page_error(html)
        if err:
            blocked = err
    return {
        "form_found": bool(form),
        "uses_cart": any("购物车" in b for b in buttons),
        "action": form[0] if form else "",
        "fields": list(form[1]) if form else [],
        "buttons": buttons,
        "blocked_reason": blocked,
    }


def _xf_response_success(text):
    """判断 XenForo 响应是否带成功信号（JSON `status=ok`、成功提示块或文案）。

    这是结算后的辅助信号之一，不能单独证明到货：真正是否到背包还要看
    背包数量变化和钱包扣款。识别三种形式：
      - JSON 对象且 `status` 为 `ok`；
      - HTML 里出现 `blockMessage--success`；
      - 页面文字含「购买成功 / 兑换成功 / 成功购买」。
    """
    s = str(text or "")
    t = s.strip()
    if not t:
        return False
    if t.startswith("{"):
        try:
            d = json.loads(t)
            if isinstance(d, dict) and str(d.get("status") or "").lower() == "ok":
                return True
        except Exception:
            pass
    if "blockMessage--success" in s:
        return True
    return any(k in s for k in ("购买成功", "兑换成功", "成功购买"))
