def parse_leaderboard(html, limit=5):
    """解析 /members/ 首页的各个排行榜前 limit 名。

    返回 {key: {"key","title","href","top":[{"rank","uid","name","value"}]}}；
    key 是榜单链接里的 ?key= 参数（如 brcb = 金粒榜）。
    """
    out = {}
    starts = [m.start() for m in re.finditer(r'<li\b[^>]*class="memberOverviewBlock"', html)]
    for i, st in enumerate(starts):
        block = html[st:starts[i + 1] if i + 1 < len(starts) else len(html)]
        hm = re.search(r'<a\b[^>]*href="/members/\?key=([^"&]+)"[^>]*>(.*?)</a>', block, re.S)
        if not hm:
            continue
        key = hm.group(1)
        title = _unescape_text(hm.group(2))
        href = "/members/?key=" + key
        ol = re.search(r'<ol[^>]*class="[^"]*memberOverviewBlock-list[^"]*"[^>]*>(.*?)</ol>', block, re.S)
        if not ol:
            continue
        items = []
        for li in re.findall(r"<li\b[^>]*>(.*?)</li>", ol.group(1), re.S):
            um = re.search(r'href="/members/(?:[^"/]+\.)?(\d+)/"', li)
            nm = re.search(r'<a\b[^>]*class="username[^"]*"[^>]*>(.*?)</a>', li, re.S)
            vm = re.search(r'contentRow-extra[^>]*>(.*?)</div>', li, re.S)
            if not um or not nm:
                continue
            items.append({
                "rank": len(items) + 1,
                "uid": int(um.group(1)),
                "name": _unescape_text(nm.group(1)),
                "value": _unescape_text(vm.group(1)) if vm else "",
            })
            if len(items) >= limit:
                break
        out[key] = {"key": key, "title": title, "href": href, "top": items}
    return out


def parse_member_list(html, limit=50):
    """解析榜单成员列表页的成员行，返回 (rows, has_next)。

    兼容两种结构：
    - 首页榜单块 / 旧夹具：`<ol class="memberOverviewBlock-list"><li>...`；
    - `/members/?key=xxx` 的真实榜单页：`<ol class="block-body">` 下的
      `<li class="block-row block-row--separated">`，用户名链接带 slug
      （如 `/members/yyt.1/`），值在 `contentRow-extra` 中。
    每行返回 {"uid","name","value"}，不猜测名次；名次由调用方按顺序补。
    """
    ol = re.search(r'<ol[^>]*class="[^"]*memberOverviewBlock-list[^"]*"[^>]*>(.*?)</ol>', html, re.S)
    if not ol:
        ol = re.search(r'<ol[^>]*class="[^"]*block-body[^"]*"[^>]*>(.*?)</ol>', html, re.S)
    area = ol.group(1) if ol else ""
    rows = []
    # 真实列表的每个 <li class="block-row"> 内还有嵌套 <li>（用户资料项），
    # 不能直接用非贪婪 <li>...</li> 切分，按 block-row 起点切片。
    starts = [m.start() for m in re.finditer(r'<li\b[^>]*class="[^"]*block-row[^"]*"', area)]
    if starts:
        items = [area[starts[i]:starts[i + 1] if i + 1 < len(starts) else len(area)]
                 for i in range(len(starts))]
    else:
        items = re.findall(r"<li\b[^>]*>(.*?)</li>", area, re.S)
    for li in items:
        um = re.search(r'href="/members/(?:[^"/]+\.)?(\d+)/"', li)
        nm = re.search(r'<a\b[^>]*class="username[^"]*"[^>]*>(.*?)</a>', li, re.S)
        vm = re.search(r'contentRow-extra[^>]*>(.*?)</div>', li, re.S)
        if not um or not nm:
            continue
        rows.append({"uid": int(um.group(1)), "name": _unescape_text(nm.group(1)),
                     "value": _unescape_text(vm.group(1)) if vm else ""})
        if len(rows) >= limit:
            break
    has_next = bool(re.search(r'class="[^"]*pageNav-jump--next[^"]*"', html)) or ("page-" in html and "pageNav" in html)
    return rows, has_next


def format_rank_value(value):
    """格式化排行榜数值文本。

    纯数字（含很长的浮点数，如 1186826.64439290）按千位分隔并最多保留两位
    小数；时间（2379:48）与带单位文本（12,000 金粒）原样返回。这样列表里
    不会因为 8 位小数被宽度截成「…」。
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    if ":" in raw or any(ch in raw for ch in ("万", "亿", "千", "金粒", "钻石", "紫水晶")):
        return raw
    try:
        num = float(raw.replace(",", ""))
    except (TypeError, ValueError):
        return raw
    if abs(num) >= 1e15:
        return raw
    txt = "{:,.2f}".format(num).rstrip("0").rstrip(".")
    return txt or "0"
