_VIP_PRICE_RE = re.compile(r"([\d,]+(?:\.\d+)?)\s*(金粒|钻石|紫水晶)\s*(?:/\s*([^\s<，,;；)）]+))?")
_VIP_PURCHASE_RE = re.compile(r'(?:href|action)=["\'](/account/upgrades/(\d+)/purchase[^"\']*)["\']')

# 官方公告里的 VIP 套餐档位。
# 来源：
#   - 2020-04-22《MineBBSのVIP会员正式推出》 https://www.minebbs.com/threads/minebbs-vip.3703/
#     月度会员 1000 金粒/月。
#   - 2021-02-18《增加半年、年度VIP套餐》 https://www.minebbs.com/threads/vip.6170/
#     公告截图列出：兑换月度会员 1000金粒/月、兑换半年会员 5000金粒/半年、
#     兑换年度会员 10000金粒/年；并注明「需等现有套餐过期后才能兑换新套餐」。
# 实测当前账号在会员有效期内打开 /account/upgrades 时，XenForo 只渲染
# 「已购买升级资格」区块，其他档位不出现在 HTML 里。因此当页面只解析出一个
# 有效中的已购套餐、没有任何购买入口时，用这份官方公告目录补齐展示；补出的
# 条目只显示参考价，不设置购买入口。等会员过期、页面重新列出可购套餐后，解析结果会按
# 套餐名合并并采用页面上的最新价格与真实入口。
KNOWN_VIP_PLANS = (
    {"name": "兑换月度会员", "cost": 1000.0, "currency": "金粒", "period": "月"},
    {"name": "兑换半年会员", "cost": 5000.0, "currency": "金粒", "period": "半年"},
    {"name": "兑换年度会员", "cost": 10000.0, "currency": "金粒", "period": "年"},
)


def _vip_option_price_text(opt):
    """把套餐字典的 cost / currency / period 拼成「1,000.00 金粒 / 月」文本；无价格返回「价格未知」。"""
    if not opt or opt.get("cost") is None:
        return "价格未知"
    txt = "%s %s" % (fmt_money(opt.get("cost")), opt.get("currency") or "金粒")
    if opt.get("period"):
        txt += " / " + str(opt["period"])
    return txt


def _vip_headings(html):
    """返回所有 block-header 的位置和文本，用来判断某个升级项属于已购还是可购区。"""
    out = []
    for m in re.finditer(r'<h[1-6]\b[^>]*class="[^"]*block-header[^"]*"[^>]*>(.*?)</h[1-6]>', html, re.S):
        out.append((m.start(), _unescape_text(m.group(1))))
    return out


def _vip_heading_at(heads, pos):
    """返回 pos 位置之前最近的一个分区标题。

    参数：
        heads: _vip_headings() 的结果，元素为 (起始偏移, 标题文本)。
        pos: 当前套餐块或表单在 HTML 中的起始偏移。
    返回：
        str：该位置所属的最近标题（如「已购买升级资格」）；pos 在第一个标题
        之前时返回空串。用于判断套餐属于已购区还是可购区。
    """
    text = ""
    for hpos, htxt in heads:
        if hpos > pos:
            break
        text = htxt
    return text


def _iter_vip_li_blocks(html):
    """按 li 深度切出每个升级项的外层 <li> 块。

    页面里套餐说明还嵌着 <ul><li>特权…</li></ul>，不能用非贪婪正则切 li，
    这里做一次简单的标签深度扫描，拿到完整的外层块。
    """
    depth = 0
    start = None
    for m in re.finditer(r'<li\b[^>]*>|</li>', html, re.I):
        tok = m.group(0).lower()
        if tok.startswith("</"):
            if depth > 0:
                depth -= 1
            if depth == 0 and start is not None:
                yield start, html[start:m.end()]
                start = None
        else:
            if depth == 0:
                start = m.start()
            depth += 1


def _parse_vip_option_block(block, heading=""):
    """解析单个 VIP 升级项 HTML，返回套餐字典；不是升级项时返回 None。

    参数：
        block: 单个外层 <li> 或 formRow <dl> 的 HTML 片段。
        heading: 该片段所属分区标题，用来判断是否为已购区。
    解析顺序：
        1. formRow-label 取套餐名；不是升级项则返回 None；
        2. formRow-hint 或「价格 / 续费价」行匹配「金额 + 币种 + 周期」；
        3. 购买链接或 name=upgrade_id 取升级 ID 与购买入口；
        4. <time data-timestamp> 取到期时间。
    返回字段：
        name / cost / currency / period / upgrade_id / purchase_url /
        expires_ts / expires_text / purchased / available。没有价格、没有
        购买入口且没有到期时间的片段视为非套餐块并返回 None。
    """
    nm = re.search(r'<label[^>]*class="[^"]*formRow-label[^"]*"[^>]*>(.*?)</label>', block, re.S)
    if not nm:
        return None
    name = _unescape_text(nm.group(1)).strip(" ：:")
    hint = re.search(r'<dfn[^>]*class="[^"]*formRow-hint[^"]*"[^>]*>(.*?)</dfn>', block, re.S)
    hint_txt = _unescape_text(hint.group(1)) if hint else ""
    cost = currency = period = None
    pm = _VIP_PRICE_RE.search(hint_txt)
    if not pm:
        pm = re.search(r'<dt>\s*(?:价格|续费价)\s*</dt>\s*<dd[^>]*>(.*?)</dd>', block, re.S)
        if pm:
            pm = _VIP_PRICE_RE.search(_unescape_text(pm.group(1)))
    if pm:
        cost, currency = _num(pm.group(1)), pm.group(2)
        period = (pm.group(3) or "").strip() or None
    purchase_url = upgrade_id = None
    ur = _VIP_PURCHASE_RE.search(block)
    if ur:
        purchase_url = ur.group(1)
        upgrade_id = int(ur.group(2))
    if upgrade_id is None:
        im = re.search(r'name="upgrade_id"[^>]*value="(\d+)"', block)
        if im:
            upgrade_id = int(im.group(1))
    tm = re.search(r'<time\b[^>]*data-timestamp="(\d+)"[^>]*>(.*?)</time>', block, re.S)
    expires_ts = int(tm.group(1)) if tm else None
    expires_text = _unescape_text(tm.group(2)) if tm else ""
    purchased = ("已购买" in heading) or ("已购" in heading) or (expires_ts is not None)
    if cost is None and not purchase_url and expires_ts is None:
        return None
    return {
        "name": name, "cost": cost, "currency": currency or "", "period": period,
        "upgrade_id": upgrade_id, "purchase_url": purchase_url,
        "expires_ts": expires_ts, "expires_text": expires_text,
        "purchased": bool(purchased), "available": bool(purchase_url),
    }


def _vip_plan_core_name(name):
    """把套餐名压成核心词，用于匹配公告目录与页面上的同名档位。

    「兑换月度会员」「月度会员」「月度VIP」都归一成「月度」；只做名称匹配，
    价格和购买入口始终以页面解析结果为准。
    """
    s = re.sub(r"\s+", "", str(name or ""))
    for token in ("兑换", "VIP", "vip", "会员"):
        s = s.replace(token, "")
    return s


def _fill_active_vip_catalog(options, now):
    """会员有效期内页面只显示已购套餐时，补齐官方公告里的其他档位。

    仅在「页面只解析出一个已购且未到期、没有购买入口的套餐」时补齐，避免在
    已经能列出可购套餐的页面上多塞条目；补出来的项带 catalog=True，
    不设置 purchase_url，续费流程只使用页面上的真实购买入口。
    """
    if len(options) != 1:
        return options
    only = options[0]
    if only.get("purchase_url"):
        return options
    ts = only.get("expires_ts")
    if ts is None or ts <= now:
        return options
    out = list(options)
    for plan in KNOWN_VIP_PLANS:
        core = _vip_plan_core_name(plan["name"])
        exists = False
        for o in out:
            oc = _vip_plan_core_name(o.get("name"))
            if oc and (oc == core or (plan["period"] and oc == plan["period"])):
                exists = True
                break
            if (o.get("period") == plan["period"] and o.get("currency") == plan["currency"]
                    and o.get("cost") == plan["cost"]):
                exists = True
                break
        if not exists:
            out.append({
                "name": plan["name"], "cost": plan["cost"],
                "currency": plan["currency"], "period": plan["period"],
                "upgrade_id": None, "purchase_url": None,
                "expires_ts": None, "expires_text": "",
                "purchased": False, "available": False,
                "catalog": True, "source": "official_announcement",
            })
    return out


def _dedupe_vip_options(options):
    """同名或同升级 ID 的项合并。

    已购区通常不写升级 ID、可购区带 ID，同一套餐在已到期页面会同时出现
    两块；这里按「ID 对得上或名字相同」合并成一项，保留到期时间并补上
    购买入口，避免界面重复列出同一个套餐。
    """
    out = []
    for o in options:
        o = dict(o)
        base = None
        for cand in out:
            same_id = (o.get("upgrade_id") is not None
                       and cand.get("upgrade_id") is not None
                       and o["upgrade_id"] == cand["upgrade_id"])
            same_name = (o.get("name") and cand.get("name")
                         and o["name"] == cand["name"])
            if same_id or same_name:
                base = cand
                break
        if base is None:
            o["available"] = bool(o.get("purchase_url"))
            out.append(o)
            continue
        purchase_src = base if base.get("purchase_url") else (
            o if o.get("purchase_url") else None)
        expiry_src = base if base.get("expires_ts") is not None else (
            o if o.get("expires_ts") is not None else None)
        for k, v in o.items():
            if base.get(k) in (None, "", False) and v not in (None, "", False):
                base[k] = v
        if purchase_src is not None:
            # 价格/入口以带购买链接的区块为准（可能是站点刚调过价）
            for k in ("purchase_url", "upgrade_id", "cost", "currency", "period"):
                if purchase_src.get(k) not in (None, ""):
                    base[k] = purchase_src[k]
            # 页面给出真实入口后，这一项不再是公告参考价
            base["catalog"] = False
            base["source"] = "page"
        if expiry_src is not None:
            base["expires_ts"] = expiry_src.get("expires_ts")
            base["expires_text"] = expiry_src.get("expires_text") or ""
        base["purchased"] = bool(base.get("purchased") or o.get("purchased"))
        base["available"] = bool(base.get("purchase_url"))
    return out

def _current_vip_option(options, vip=None):
    """在套餐列表中按升级 ID、套餐名、到期或已购标记依次匹配当前套餐；找不到返回 None。"""
    vip = vip or {}
    opts = options or []
    vid = vip.get("upgrade_id")
    vname = vip.get("name") or ""
    for o in opts:
        if vid is not None and o.get("upgrade_id") is not None and o.get("upgrade_id") == vid:
            return o
    for o in opts:
        if vname and o.get("name") == vname:
            return o
    for o in opts:
        if o.get("purchased") or o.get("expires_ts") is not None:
            return o
    return None


def pick_vip_option(vip, preferred=None, require_purchase=False):
    """从解析出的套餐里挑一个。

    - preferred 可以填套餐名或升级 ID；填了就按它选，找不到返回 None。
    - require_purchase=True 时只考虑有购买入口的套餐：优先当前套餐；当前套餐
      在有效期内且没有入口时保持当前套餐；已到期或没有当前套餐时，选最便宜的
      可购买套餐。
    - require_purchase=False 用于界面展示：优先当前套餐，其次最便宜的套餐。
    """
    vip = vip or {}
    opts = list(vip.get("options") or [])
    if not opts and vip.get("purchase_url"):
        opts = [{
            "name": vip.get("name") or "", "cost": vip.get("cost"),
            "currency": vip.get("currency") or "金粒", "period": vip.get("period"),
            "upgrade_id": vip.get("upgrade_id"), "purchase_url": vip.get("purchase_url"),
            "expires_ts": vip.get("expires_ts"), "expires_text": vip.get("expires_text"),
            "purchased": bool(vip.get("expires_ts") is not None), "available": True,
        }]
    if not opts:
        return None
    pref = "" if preferred is None else str(preferred).strip()
    if pref:
        for o in opts:
            if pref == str(o.get("name") or "") or pref == str(o.get("upgrade_id") or ""):
                if require_purchase and not o.get("purchase_url"):
                    return None
                return o
        return None
    if require_purchase:
        cands = [o for o in opts if o.get("purchase_url")]
        if not cands:
            return None
        cur = _current_vip_option(opts, vip)
        if cur and cur.get("purchase_url"):
            return cur
        if cur and vip.get("active"):
            # 当前套餐有效且没有续费入口，不擅自换成其他档位
            return None
        return min(cands, key=lambda o: (o.get("cost") is None, o.get("cost") or 0))
    cur = _current_vip_option(opts, vip)
    if cur:
        return cur
    return min(opts, key=lambda o: (o.get("cost") is None, o.get("cost") or 0))


def parse_vip(html, now=None):
    """解析 /account/upgrades 页面里的 VIP 状态与所有可识别套餐。

    页面结构：每个套餐是 listPlain 里的一个 <li>，里面用 formRow-label 放
    套餐名、formRow-hint 放价格（如「1000金粒 / 月」），已购套餐带到期时间，
    可购买套餐带 /account/upgrades/<id>/purchase 链接。解析时把所有套餐都
    收进 options，解析页面上的全部套餐档位；顶部字段保持旧版兼容，指向当前
    套餐（没有当前套餐时指向最便宜的可购买套餐）。

    返回 dict 字段：
      active / expired / days_left / expires_ts / expires_text / name / cost /
      upgrade_id / purchase_url / renewable  兼容旧字段
      currency / period                       当前套餐的币种与周期
      options   所有套餐：[{name, cost, currency, period, upgrade_id,
                 purchase_url, expires_ts, expires_text, purchased, available}]
    """
    now = time.time() if now is None else float(now)
    options = []
    heads = _vip_headings(html)
    for st, block in _iter_vip_li_blocks(html):
        opt = _parse_vip_option_block(block, _vip_heading_at(heads, st))
        if opt:
            options.append(opt)
    if not options:
        # 兼容没有外层 li 的旧模板 / 测试夹具：按 formRow 的 dl 块再找一遍
        for m in re.finditer(r'<dl\b[^>]*class="[^"]*formRow[^"]*"[^>]*>(.*?)</dl>', html, re.S):
            opt = _parse_vip_option_block(m.group(0), _vip_heading_at(heads, m.start()))
            if opt:
                options.append(opt)
    if not options:
        # 更老的纯 div 模板：直接从「已购买升级资格」往后截一段找标签/价格/到期时间
        idx = html.find("已购买升级资格")
        if idx >= 0:
            opt = _parse_vip_option_block(html[idx:idx + 6000], "已购买升级资格")
            if opt:
                options.append(opt)
    options = _dedupe_vip_options(options)

    # 全局购买入口：部分模板把购买按钮放在 formRow 外面，旧版也是整页搜一次
    gurl = gid = None
    gm = _VIP_PURCHASE_RE.search(html)
    if gm:
        gurl, gid = gm.group(1), int(gm.group(2))
    if gurl:
        # 页面只有一个套餐或能按 ID 对上时补到对应套餐上
        attached = [o for o in options if o.get("purchase_url") == gurl or o.get("upgrade_id") == gid]
        if attached:
            for o in attached:
                if not o.get("purchase_url"):
                    o["purchase_url"] = gurl
                if o.get("upgrade_id") is None:
                    o["upgrade_id"] = gid
                o["available"] = True
        elif len(options) == 1 and not options[0].get("purchase_url"):
            options[0]["purchase_url"] = gurl
            options[0]["upgrade_id"] = gid
            options[0]["available"] = True

    # 没有 formRow-label 的老页面：用整页价格/购买链接兜底
    fallback_cost = fallback_cur = fallback_period = None
    fm = re.search(r'([\d,]+)\s*(金粒|钻石|紫水晶)\s*/\s*月', html)
    if fm:
        fallback_cost, fallback_cur, fallback_period = _num(fm.group(1)), fm.group(2), "月"
    if not options and (fallback_cost is not None or gurl):
        opt = {
            "name": "", "cost": fallback_cost, "currency": fallback_cur or "",
            "period": fallback_period, "upgrade_id": gid, "purchase_url": gurl,
            "expires_ts": None, "expires_text": "", "purchased": False,
            "available": bool(gurl),
        }
        options.append(opt)
    options = _dedupe_vip_options(options)
    options = _fill_active_vip_catalog(options, now)

    d = {
        "active": False, "name": "", "expires_ts": None, "expires_text": "",
        "days_left": None, "expired": False, "cost": None, "currency": "",
        "period": None, "upgrade_id": None, "purchase_url": None,
        "renewable": False, "options": options,
    }
    cur = _current_vip_option(options, {})
    if cur is None and options:
        buys = [o for o in options if o.get("purchase_url")]
        cur = min(buys, key=lambda o: (o.get("cost") is None, o.get("cost") or 0)) if buys else options[0]
    if cur:
        d["name"] = cur.get("name") or ""
        d["expires_ts"] = cur.get("expires_ts")
        d["expires_text"] = cur.get("expires_text") or ""
        d["cost"] = cur.get("cost")
        d["currency"] = cur.get("currency") or ""
        d["period"] = cur.get("period")
        d["upgrade_id"] = cur.get("upgrade_id")
        d["purchase_url"] = cur.get("purchase_url")
    if d["cost"] is None:
        d["cost"] = fallback_cost
        d["currency"] = fallback_cur or ""
        d["period"] = fallback_period
    if d["expires_ts"] is not None:
        d["expired"] = d["expires_ts"] <= now
        d["active"] = not d["expired"]
        d["days_left"] = max(0, int((d["expires_ts"] - now) // 86400))
    if d["purchase_url"] is None and options:
        # 当前套餐没有入口时，仅已到期或无当前套餐才用可购买套餐兜底；
        # 有效期内不把其他档位的入口当作当前套餐的续费入口。
        if d["expires_ts"] is None or d["expired"]:
            buys = [o for o in options if o.get("purchase_url")]
            if buys:
                cand = None
                for o in buys:
                    if (d["name"] and o.get("name") == d["name"]) or \
                            (d["upgrade_id"] is not None and o.get("upgrade_id") == d["upgrade_id"]):
                        cand = o
                        break
                if cand is None:
                    cand = min(buys, key=lambda o: (o.get("cost") is None, o.get("cost") or 0))
                d["purchase_url"] = cand.get("purchase_url")
                d["upgrade_id"] = cand.get("upgrade_id")
                if cand.get("cost") is not None:
                    d["cost"] = cand.get("cost")
                    d["currency"] = cand.get("currency") or d.get("currency") or ""
                    d["period"] = cand.get("period")
    if d["purchase_url"] is None and gurl:
        # 没有任何套餐块的老模板里页面唯一入口仍可当作续费入口
        if not options and d["expires_ts"] is None:
            d["purchase_url"] = gurl
            if d["upgrade_id"] is None:
                d["upgrade_id"] = gid
    d["renewable"] = bool(d["purchase_url"])
    return d
