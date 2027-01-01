def fetch_rank_rows(client, cfg, rank_key):
    """拉取指定榜单的完整成员列表（首屏），返回带名次的 rows。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 community.members_path。
        rank_key: 榜单键（如 brcb）。
    返回：
        dict：rows=[{"rank","uid","name","value"}]、pages_checked、has_next。
    异常：
        WAF 拦截抛 WafBlocked；HTTP >= 400 抛 RuntimeError。
    """
    cm = cfg.get("community") or {}
    path = str(cm.get("members_path") or "/members/")
    lp = path + "?key=%s" % urllib.parse.quote(str(rank_key))
    st, html = client.get(lp)
    if is_waf(st, html):
        raise WafBlocked()
    if st >= 400:
        raise RuntimeError("榜单成员页返回 HTTP %s" % st)
    rows, has_next = parse_member_list(html)
    out = []
    for i, row in enumerate(rows):
        item = dict(row)
        item["rank"] = i + 1
        out.append(item)
    return {"rows": out, "pages_checked": 1, "has_next": has_next}


def fetch_leaderboard(client, cfg, rank_key=None, uid=None, boards=None, search_rank=True):
    """拉取排行榜，按需查询当前账号在指定榜单里的排名。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 community.members_path / rank_max_pages。
        rank_key: 要查询的榜单键（如 brcb、brcd、most_messages）；为空时只
            拉首页榜单数据，不查排名。
        uid: 当前账号 UID；为空时不查排名。
        boards: 已解析的榜单字典。传入时跳过首页请求，只用缓存榜单判断
            前 5 名；UI 加载排行（首次、换榜、刷新后）都传入它跳过首页请求。
        search_rank: 为 True 且前 5 名没找到当前 UID 时，顺序翻成员列表页
            继续找；为 False 时只检查前 5 名，找不到直接返回原因，供 UI
            在用户按 m 时再触发完整查询。

    返回：
        dict：boards（榜单字典）、rank_key、my_rank（找到时为
        {"rank","name","value","key","title"}，否则 None）、pages_checked
        （翻过的成员列表页数）、reason（未找到时的说明）。
    异常：
        首页或成员列表遇到 WAF 抛 WafBlocked；首页 HTTP >= 400 抛
        RuntimeError；成员列表页 HTTP >= 400 时停止翻页并返回已有结果。
    """
    cm = cfg.get("community") or {}
    path = str(cm.get("members_path") or "/members/")
    if boards is None:
        status, html = client.get(path)
        if is_waf(status, html):
            raise WafBlocked()
        if status >= 400:
            raise RuntimeError("排行榜页返回 HTTP %s" % status)
        boards = parse_leaderboard(html)
    else:
        boards = boards or {}
    res = {"boards": boards, "rank_key": rank_key, "my_rank": None, "pages_checked": 0, "reason": ""}
    if not rank_key or not uid:
        return res
    key = str(rank_key)
    for b in boards.values():
        for it in b.get("top", []):
            if int(it.get("uid") or 0) == int(uid):
                res["my_rank"] = {"rank": it["rank"], "name": it["name"], "value": it.get("value", ""),
                                  "key": key, "title": b.get("title", key)}
                return res
    if not search_rank:
        res["reason"] = "未进前 5（按 m 查我的排名）"
        return res
    max_pages = max(1, int(cm.get("rank_max_pages", 6) or 6))
    offset = 0
    for page in range(1, max_pages + 1):
        lp = path + "?key=%s" % urllib.parse.quote(key)
        if page > 1:
            lp += "&page=%d" % page
        status, lhtml = client.get(lp)
        if is_waf(status, lhtml):
            raise WafBlocked()
        if status >= 400:
            break
        rows, has_next = parse_member_list(lhtml)
        res["pages_checked"] = page
        if not rows:
            break
        for i, row in enumerate(rows):
            if int(row.get("uid") or 0) == int(uid):
                res["my_rank"] = {"rank": offset + i + 1, "name": row["name"],
                                  "value": row.get("value", ""), "key": key,
                                  "title": (boards.get(key) or {}).get("title", key)}
                return res
        offset += len(rows)
        if not has_next:
            break
    res["reason"] = "翻了 %d 页没找到，可能未进前 %d 名" % (res["pages_checked"], offset)
    return res


def parse_my_resources(html, limit=20):
    """尽力解析「我的资源」页面：返回 [{title, href}]（去重）。

    没有存到真实页面样本，所以这里只抽稳定的资源链接（/resources/<slug>.<id>/）
    和链接文字；下载/购买等统计字段等拿到真实页面后再补。
    """
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href="(/resources/[^"/]+\.\d+/?)"[^>]*>(.*?)</a>', html, re.S):
        href = resolve_site_url(m.group(1))
        title = _unescape_text(m.group(2))
        if not href or len(title) < 2 or href in seen:
            continue
        seen.add(href)
        out.append({"title": title, "href": href})
        if len(out) >= limit:
            break
    return out


def fetch_community(client, cfg):
    """拉取社区动态：未读提醒、最近私信与我的资源。

    参数：
        client: MineBBS 会话实例。
        cfg: 完整配置；读取 community.alerts_path / dm_path /
            resources_path / alerts_limit / dm_limit，以及 Cookie 中的 UID。
    返回：
        dict：alerts（parse_alerts 结果）、dms（parse_dms 结果）、
        resources（parse_my_resources 结果）、errors（分区名 → 错误摘要）。
    异常：
        任一请求遇到 WAF 抛 WafBlocked；其他分区级异常只记入 errors，
        不影响其余分区返回。
    """
    cm = cfg.get("community") or {}
    res = {"alerts": [], "dms": [], "resources": [], "errors": {}}
    try:
        st, html = client.get(str(cm.get("alerts_path") or "/account/alerts"))
        if is_waf(st, html):
            raise WafBlocked()
        if st == 200:
            res["alerts"] = parse_alerts(html, int(cm.get("alerts_limit", 5) or 5))
        else:
            res["errors"]["alerts"] = "HTTP %s" % st
    except WafBlocked:
        raise
    except Exception as e:  # noqa
        res["errors"]["alerts"] = str(e)[:40]
    try:
        st, html = client.get(str(cm.get("dm_path") or "/direct-messages/"))
        if is_waf(st, html):
            raise WafBlocked()
        if st == 200:
            res["dms"] = parse_dms(html, int(cm.get("dm_limit", 5) or 5))
        else:
            res["errors"]["dms"] = "HTTP %s" % st
    except WafBlocked:
        raise
    except Exception as e:  # noqa
        res["errors"]["dms"] = str(e)[:40]
    uid = cookie_uid(cfg)
    if uid:
        try:
            rpath = str(cm.get("resources_path") or "/resources/authors/{uid}/").replace("{uid}", str(uid))
            st, html = client.get(rpath)
            if is_waf(st, html):
                raise WafBlocked()
            if st == 200:
                res["resources"] = parse_my_resources(html)
            else:
                res["errors"]["resources"] = "HTTP %s" % st
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            res["errors"]["resources"] = str(e)[:40]
    return res
