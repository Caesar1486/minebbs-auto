def _nav_badge(html, marker):
    """读导航栏某个入口的未读角标（data-badge）。

    marker 是入口链接 href（如 /account/alerts）。首页里同一个 href 会出现
    两次（带角标的图标按钮 + 下拉菜单第一项），只认带 data-badge 的那个。
    """
    pat = r'<a\b[^>]*href="' + re.escape(marker) + r'"[^>]*>'
    for m in re.finditer(pat, html):
        tag = m.group(0)
        bm = re.search(r'data-badge="(\d+)"', tag)
        if bm:
            return int(bm.group(1))
    return None


def _unescape_text(fragment):
    """把 HTML 片段去标签、反转义、清控制字符、压空白，得到可显示的纯文本。"""
    import html as _h
    txt = re.sub(r"<br\s*/?>", " ", str(fragment), flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = _h.unescape(txt)
    return re.sub(r"\s+", " ", clean_text(txt)).strip()


def parse_home(html):
    """解析首页 HTML：登录态、昵称、签到状态与次数、钱包余额、钻石 / 紫水晶和未读角标。

    返回 parse_home 快照字典；未出现的字段保留 None 或空串，不抛出解析异常。
    """
    d = {
        "logged_in": 'data-logged-in="true"' in html,
        "username": "",
        "signed": "今日签到已完成" in html,
        "signed_count": None,
        "sign_count": None,
        "month_reward": None,
        "wallet": None,
        "diamonds": None,       # 钻石余额（货币菜单里的 <dt>钻石</dt><dd>0 钻石</dd>）
        "crystals": None,       # 紫水晶余额
        "alerts_unread": None,  # 未读提醒数（data-badge）
        "pm_unread": None,      # 未读私信数
    }
    m = re.search(r'<span class="p-navgroup-linkText">(.*?)</span>', html, re.S)
    if m:
        d["username"] = _unescape_text(m.group(1))
    m = re.search(r"今日已有\s*<strong>\s*(\d+)\s*</strong>\s*人签到", html)
    if m:
        d["signed_count"] = int(m.group(1))
    m = re.search(r"签到次数</span>\s*<span class=\"mjc-stat-value\">\s*([\d,]+)", html)
    if m:
        d["sign_count"] = int(m.group(1).replace(",", ""))
    m = re.search(r"本月奖励</span>\s*<span class=\"mjc-stat-value\">\s*([\d,.]+)\s*金粒", html)
    if m:
        d["month_reward"] = _num(m.group(1))
    for label, key in (("金粒", "wallet"), ("钻石", "diamonds"), ("紫水晶", "crystals")):
        m = re.search(r"<dt>\s*" + label + r"\s*</dt>\s*<dd>\s*([\d,.]+)\s*" + label, html)
        if m:
            d[key] = _num(m.group(1))
    d["alerts_unread"] = _nav_badge(html, "/account/alerts")
    d["pm_unread"] = _nav_badge(html, "/direct-messages/")
    return d


def cookie_uid(cfg):
    """从 xf_user Cookie 里取当前账号 UID（xf_user 形如 136214%2C...）。"""
    raw = (cfg.get("cookies") or {}).get("xf_user") or ""
    try:
        raw = urllib.parse.unquote(str(raw))
    except Exception:
        pass
    m = re.match(r"^\s*(\d+)", raw)
    return int(m.group(1)) if m else None


def parse_member(html):
    """从个人主页 HTML 读资料栏（<dt>标签</dt><dd>值</dd>）。

    返回 {fields: [(标签, 值)], online, joined, messages, ...}，
    读不到的键不出现，调用方按存在与否显示。
    """
    import html as _h
    d = {"fields": []}
    seen = set()
    kmap = {
        "在线时长": "online",
        "注册时间": "joined", "注册日期": "joined", "加入日期": "joined", "注册": "joined",
        "消息": "messages", "帖子": "messages", "帖子数": "messages",
        "资源": "resources", "获赞": "likes", "分": "points", "积分": "points",
        "紫水晶": "crystals", "钻石": "diamonds", "勋章": "medals",
    }
    for m in re.finditer(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", html, re.S):
        label = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip()
        value = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        if not label or not value or len(label) > 12 or len(value) > 80:
            continue
        if label.startswith("最后浏览"):
            continue
        if label not in seen:
            seen.add(label)
            d["fields"].append((label, value))
        key = kmap.get(label)
        if key and key not in d:
            if key in ("crystals", "diamonds") and value.endswith(label):
                value = value[:-len(label)].strip()
            d[key] = value
    m = re.search(r'<h1[^>]*class="[^"]*username[^"]*"[^>]*>(.*?)</h1>', html, re.S)
    if m:
        d["username"] = re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", "", m.group(1)))).strip()
    return d




def parse_bank(html):
    """解析银行页 HTML：当前存款、日利率、上次结息时间与钱包金粒余额。

    返回 {deposit, rate, last_interest, wallet}；未识别字段为 None。
    """
    d = {"deposit": None, "rate": None, "last_interest": None, "wallet": None}
    m = re.search(r"当前存款</label>.*?</dt>\s*<dd>\s*([\d,.]+)\s*金粒", html, re.S)
    if m:
        d["deposit"] = _num(m.group(1))
    m = re.search(r"每日利息</label>.*?</dd>", html, re.S)
    if m:
        mm = re.search(r"([\d.]+)\s*%", m.group(0))
        if mm:
            d["rate"] = float(mm.group(1))
    m = re.search(r"上次收取：.*?<time[^>]*title=\"([^\"]+)\"", html, re.S)
    if m:
        d["last_interest"] = m.group(1)
    m = re.search(r"<dt>\s*金粒\s*</dt>\s*<dd>\s*([\d,.]+)\s*</dd>", html)
    if m:
        d["wallet"] = _num(m.group(1))
    return d


def _parse_tx_time(text):
    """把流水里的时间（2026/12/26， 12:14 或 2026-12-26 12:14）转成本地时间戳；失败返回 None。"""
    t = clean_text(text)
    m = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})[，,\s]+(\d{1,2}):(\d{2})", t)
    if not m:
        return None
    try:
        return time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)),
                            int(m.group(4)), int(m.group(5)), 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None


def parse_tx(html, limit=10):
    """从金粒流水页读最近 limit 条记录。

    返回的每条记录尽量带全下面这些字段（页面结构缺失时对应值留空/None，
    老调用方只读 event / amount / time 也不受影响）：
      event      事件名（页面上的中文，如「红包」「存入银行」「出售资源」）
      amount     金额，带正负（收入 +，支出 -）
      currency   货币名（金粒 / 钻石 / 紫水晶）
      time       原始时间文本
      ts         本地时间戳（解析不了为 None）
      key        事件接口 key（href 里 bonus.4034485 的 bonus）
      id         交易流水号（#4034485 里的数字）
      url        详情链接（站内相对路径）
      trigger    触发用户
      desc       描述（例如「出售了 VeinMiner｜连锁采集」）
    """
    import html as _h
    out = []
    for m in re.finditer(r'<tr class="dataList-row[^"]*">(.*?)</tr>', html, re.S):
        row = m.group(1)
        if "dataList-row--header" in row:
            continue
        tm = re.search(r'<a\b[^>]*href="(/credits/transactions/[^"]+)"[^>]*>(.*?)</a>', row, re.S)
        am = re.search(r"([+-])\s*([\d,]+(?:\.\d+)?)\s*(金粒|钻石|紫水晶)", row)
        if not (tm and am):
            continue
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        tim = re.search(r'<span class="dataList-secondRow">\s*([^<]+?)\s*</span>', row)
        time_text = _unescape_text(tim.group(1)) if tim else ""
        if not time_text:
            # 有的模板把时间放在 <time title="..."> 里
            tt = re.search(r'<time\b[^>]*title="([^"]+)"', row)
            if tt:
                time_text = _h.unescape(tt.group(1))
        href = _h.unescape(tm.group(1))
        km = re.match(r"/credits/transactions/([^/]+?)(?:\.(\d+))?/?$", href)
        key = km.group(1) if km else ""
        tid = None
        if km and km.group(2):
            tid = km.group(2)
        else:
            idm = re.search(r"#(\d+)", row)
            if idm:
                tid = idm.group(1)
        trigger = ""
        if len(cells) >= 4:
            trigger = _unescape_text(cells[3])
        desc = ""
        if len(cells) >= 6:
            desc = _unescape_text(cells[5])
        elif len(cells) >= 5:
            # 老模板 / 测试夹具只有 5 列：最后一列就是描述或空
            last = _unescape_text(cells[-1])
            if last and am.group(0).replace(" ", "") not in last.replace(" ", ""):
                desc = last
        amount = _num(am.group(1) + am.group(2))
        out.append({
            "event": _unescape_text(tm.group(2)),
            "amount": amount,
            "currency": am.group(3),
            "time": time_text,
            "ts": _parse_tx_time(time_text),
            "key": key,
            "id": tid,
            "url": href,
            "trigger": trigger,
            "desc": desc,
        })
        if len(out) >= limit:
            break
    return out


_ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")


def _tag_attrs(tag):
    """把 HTML 标签里的属性解析成小写 key 的字典（支持双引号、单引号、无引号）。"""
    d = {}
    for m in _ATTR_RE.finditer(tag):
        val = m.group(2) if m.group(2) is not None else (
            m.group(3) if m.group(3) is not None else (m.group(4) or ""))
        d[m.group(1).lower()] = val
    return d


def _form_fields(form_html):
    """从一段表单 HTML 里抽出所有带 name 的字段。

    支持 input / button / textarea / select，单双引号和无引号属性都能读；
    跳过 disabled 字段（浏览器不会提交它们）。返回 [(name, value)] 列表，
    顺序和页面一致。调用方一般转成 dict 再覆盖要填的值。
    """
    import html as _h
    fields = []
    tag_re = re.compile(r"<input\b[^>]*>|<button\b[^>]*>|<textarea\b[^>]*>|<select\b[^>]*>", re.I)
    for im in tag_re.finditer(form_html):
        raw = im.group(0)
        low = raw.lower()
        attrs = _tag_attrs(raw)
        name = attrs.get("name")
        if not name or "disabled" in attrs:
            continue
        if low.startswith("<input"):
            typ = (attrs.get("type") or "text").lower()
            if typ in ("submit", "button", "reset", "image", "file"):
                continue
            if typ in ("checkbox", "radio") and "checked" not in attrs:
                continue
            val = attrs.get("value", "")
            if typ in ("checkbox", "radio") and "value" not in attrs:
                val = "1"
            fields.append((name, _h.unescape(val)))
        elif low.startswith("<button"):
            typ = (attrs.get("type") or "submit").lower()
            if typ != "submit":
                continue
            fields.append((name, _h.unescape(attrs.get("value", ""))))
        elif low.startswith("<textarea"):
            end = re.search(r"</textarea\s*>", form_html[im.end():], re.I)
            body = form_html[im.end():im.end() + end.start()] if end else ""
            fields.append((name, _h.unescape(body).strip()))
        else:  # select：取 selected 的 option，没有就取第一个
            end = re.search(r"</select\s*>", form_html[im.end():], re.I)
            inner = form_html[im.end():im.end() + end.start()] if end else ""
            opts = re.findall(r"<option\b([^>]*)>(.*?)</option>", inner, re.S | re.I)
            chosen = ""
            for oattrs, otext in opts:
                oa = _tag_attrs(oattrs)
                if "selected" in oattrs.lower() or "selected" in oa:
                    chosen = oa.get("value", _unescape_text(otext))
                    break
            if not chosen and opts:
                oa = _tag_attrs(opts[0][0])
                chosen = oa.get("value", _unescape_text(opts[0][1]))
            fields.append((name, _h.unescape(chosen)))
    return fields


def find_form(html, class_keyword=None, action_keyword=None):
    """返回第一个匹配的表单 (action, fields) 或 None。

    同时支持双引号、单引号、无引号的 action 属性；缺 _xfToken 时退回用
    页面里的 data-csrf 补上（XenForo 两种写法都有）。
    """
    for fm in re.finditer(r"<form\b[^>]*>", html, re.I):
        tag = fm.group(0)
        if class_keyword and class_keyword not in tag:
            continue
        start = fm.end()
        end = html.lower().find("</form>", start)
        if end < 0:
            continue
        inner = html[start:end]
        if action_keyword and action_keyword not in (tag + inner[:400]):
            continue
        attrs = _tag_attrs(tag)
        action = attrs.get("action", "")
        fields = _form_fields(inner)
        if not any(k == "_xfToken" for k, _ in fields):
            cm = re.search(r'data-csrf="([^"]+)"', html)
            if cm:
                fields.append(("_xfToken", cm.group(1)))
        return action, fields
    return None


def iter_forms(html):
    """遍历页面里的所有表单，返回 [(action, method, fields, tag)]。"""
    out = []
    low = html.lower()
    for fm in re.finditer(r"<form\b[^>]*>", html, re.I):
        tag = fm.group(0)
        end = low.find("</form>", fm.end())
        if end < 0:
            continue
        attrs = _tag_attrs(tag)
        action = attrs.get("action", "")
        method = (attrs.get("method") or "get").lower()
        fields = _form_fields(html[fm.end():end])
        if not any(k == "_xfToken" for k, _ in fields):
            cm = re.search(r'data-csrf="([^"]+)"', html)
            if cm:
                fields.append(("_xfToken", cm.group(1)))
        out.append((action, method, fields, tag))
    return out


def resolve_site_url(path):
    """把页面里的相对路径或本站 URL 统一成以 / 开头的站内路径；站外地址返回 None。"""
    import html as _h
    raw = _h.unescape(str(path or "")).strip()
    if not raw:
        return None
    if raw.startswith("/") and not raw.startswith("//"):
        return raw
    try:
        u = urllib.parse.urlsplit(raw)
    except Exception:
        return None
    if u.scheme == "https" and u.netloc == "www.minebbs.com":
        return u.path + (("?" + u.query) if u.query else "")
    return None


def _page_error(html):
    """从 XenForo 响应里提取红色错误提示（blockMessage--error），没有返回空串。"""
    m = re.search(r'blockMessage--error[^>]*>(.*?)</div>', html, re.S)
    if not m:
        return ""
    return _unescape_text(m.group(1))



def _clean_attr(s):
    """把 HTML 属性片段反转义并合并连续空白，返回可用于比较或展示的纯文本。"""
    import html as _h
    return _unescape_text(_h.unescape(str(s or "")))

