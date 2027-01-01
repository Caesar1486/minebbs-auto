def human_pause(lo=0.8, hi=2.6):
    """两次操作之间随机停顿。

    实际时长 = [lo, hi] 里的随机数 × human.pause_scale；
    非彩色终端（重定向 / 测试）下缩到 0.3~0.5 倍，减少等待。
    """
    scale = float(_rt("pause_scale", 1.0) or 1.0)
    lo, hi = lo * scale, hi * scale
    if COLOR:
        time.sleep(random.uniform(lo, hi))
    else:
        time.sleep(random.uniform(lo * 0.3, hi * 0.5))


def typing_time(text):
    """按字数估一个像手机打字的时长（秒）：每字 typing_min~typing_max 秒，上限 typing_cap。"""
    tmin = float(_rt("typing_min", 0.16))
    tmax = float(_rt("typing_max", 0.32))
    cap = float(_rt("typing_cap", 14.0))
    tmin, tmax = min(tmin, tmax), max(tmin, tmax)
    return max(1.0, min(cap, len(text) * random.uniform(tmin, tmax)))


# ---------------------------------------------------------------------------
# 红包：找帖 → 找「开」表单 → 领 → 钱包前后对比
# ---------------------------------------------------------------------------

def _norm_thread(href):
    """把 /threads/xxx/post-xxx 这类链接归一到帖子首页 URL。"""
    m = re.match(r"(/threads/[^/?#]+)", href)
    if not m:
        return None
    return BASE + m.group(1) + "/"


def find_bonus_forms(html):
    """返回页面里所有可提交的红包表单：[{action, post_id, token}, ...]。

    同一主题可能有多楼红包，每个 openBonus 表单都要尝试；缺少 _xfToken 的表单
    跳过，按 action 去重并保持页面顺序。
    """
    out = []
    seen = set()
    for m in re.finditer(r'<form[^>]+action="(/posts/(\d+)/openBonus)"[^>]*>(.*?)</form>', html, re.S):
        action = m.group(1)
        if action in seen:
            continue
        inner = m.group(3)
        tm = re.search(r'name="_xfToken"[^>]*value="([^"]+)"', inner)
        if not tm:
            tm = re.search(r'value="([^"]+)"[^>]*name="_xfToken"', inner)
        if not tm:
            continue
        seen.add(action)
        out.append({"action": action, "post_id": m.group(2), "token": tm.group(1)})
    return out


def find_bonus_form(html):
    """兼容入口：返回页面里第一个可提交的红包表单，没有则返回 None。"""
    forms = find_bonus_forms(html)
    return forms[0] if forms else None


def parse_thread_links(html, keywords=None):
    """从主题列表页提取 [(url, title)]，按 URL 去重并保持页面顺序。

    优先匹配带 data-tp-primary="on" 的主题标题链接，标题内部允许嵌套
    span/strong 等标签；页面上没有该属性时退回到普通 /threads/ 链接。
    keywords 非空时只保留标题包含任一关键词的主题。
    """
    anchors = re.findall(
        r'<a href="(/threads/[^"#]+)"[^>]*data-tp-primary="on"[^>]*>(.*?)</a>',
        html, re.S)
    if not anchors:
        anchors = re.findall(
            r'<a href="(/threads/[^"#]+)"[^>]*>(.*?)</a>', html, re.S)
    out = []
    seen = set()
    for href, inner in anchors:
        u = _norm_thread(href)
        if not u or u in seen:
            continue
        title = _unescape_text(re.sub(r"<[^>]+>", " ", inner))
        title = re.sub(r"\s+", " ", title).strip()
        if keywords and not any(k in title for k in keywords):
            continue
        seen.add(u)
        out.append((u, title))
    return out


def search_threads(client, keyword, max_pages=20, deadline=None, title_only=False):
    """用站内搜索接口按关键词检索主题，翻完可用分页后返回 URL 列表。

    过程：读取搜索页表单 token → POST /search/search 拿第一页与搜索 ID →
    按页面导航继续请求 /search/<id>/?page=N&q=...，最多 max_pages 页。
    title_only=True 时附带 c[title_only]=1，只匹配标题，减少正文噪声并
    检出标题含「发金粒 / 送金粒 / 领金粒」但正文不含原有关键词的旧帖。
    搜索词按相关性排序，每页可能有多条链接指向同一主题，按 URL 去重。
    deadline 为 time.time() 时间戳时到点停止继续翻页，返回已有结果；
    WAF 抛 WafBlocked。
    """
    st, html = client.get("/search/")
    if is_waf(st, html):
        raise WafBlocked()
    m = re.search(r'name="_xfToken"\s+value="([^"]+)"', html)
    if not m:
        return []
    data = {"keywords": keyword, "_xfToken": m.group(1)}
    if title_only:
        data["c[title_only]"] = "1"
    st, html = client.post("/search/search", data,
                           headers={"Referer": BASE + "/search/"})
    if is_waf(st, html):
        raise WafBlocked()
    out = []
    seen = set()

    def collect(page_html):
        """收集一页搜索里的主题 URL，追加到 out 并去重。"""
        for u, _t in parse_thread_links(page_html):
            if u not in seen:
                seen.add(u)
                out.append(u)

    collect(html)
    sid_m = re.search(r'/search/(\d+)/', html)
    if not sid_m:
        return out
    sid = sid_m.group(1)
    q = urllib.parse.quote(str(keyword))
    for p in range(2, max(1, int(max_pages)) + 1):
        if deadline is not None and time.time() >= deadline:
            break
        if ("page=%d" % p) not in html:
            break
        st, html = client.get("/search/%s/?page=%d&q=%s&o=relevance" % (sid, p, q))
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            break
        collect(html)
    return out


def section_threads(client, section, page_from=1, page_to=2, keywords=None):
    """翻取指定版块路径的主题列表，返回 [(url, title)]。

    section 形如 /forums/questions/、/employ/、/servers/；page_from 与
    page_to 是 1 起始的页码，超出末页时该页返回空列表。keywords 为 None
    时保留整页主题，传入关键词列表时只保留标题包含任一关键词的主题。
    """
    base = "/" + str(section).strip("/") + "/"
    out = []
    seen = set()
    for p in range(int(page_from), int(page_to) + 1):
        path = base if p == 1 else f"{base}page-{p}/"
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            continue
        for u, title in parse_thread_links(html, keywords):
            if u not in seen:
                seen.add(u)
                out.append((u, title))
    return out


def forum_threads(client, forum="water", page_from=1, page_to=2, keywords=None):
    """翻取 /forums/<forum>/ 版块列表，可按标题关键词过滤主题。"""
    return section_threads(client, "/forums/%s/" % str(forum).strip("/"),
                           page_from, page_to, keywords)


def whats_new_threads(client, keywords, pages=2):
    """翻取 /whats-new/posts/ 最新回复列表，返回标题包含任一关键词的主题 [(url, title)]。"""
    out = []
    seen = set()
    for p in range(1, max(1, int(pages)) + 1):
        path = "/whats-new/posts/" if p == 1 else f"/whats-new/posts/{p}/"
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st != 200:
            continue
        for u, title in parse_thread_links(html, keywords):
            if u not in seen:
                seen.add(u)
                out.append((u, title))
    return out


def discover_red_threads(client, cfg, state=None, deadline=None, full=False, on_progress=None):
    """汇总红包候选：最新回复、关键词搜索、水区历史页和额外版块，返回 {url: title}。

    来源由 red_packet.sources.{whats_new,search,forum_pages} 控制；任何一路被
    WAF 拦都直接上抛，其他异常只跳过该路。full=False 时搜索每轮轮换一个关键词
    （翻完该关键词的全部搜索页），水区按 forum_cursor 翻 forum_pages_per_scan 页，
    额外版块按 extra_forum_index 和 extra_forum_cursors 轮转翻页；full=True 时
    遍历全部关键词的搜索页、水区 1..forum_total_pages 和每个额外版块
    1..extra_forums_total_pages（遇到空页停止），不移动游标。额外版块不按标题
    过滤，标题不含红包字眼的求助帖也会进入候选。deadline 是 time.time() 的时间戳，
    到点停止往后翻并返回已有候选。on_progress 为可选进度回调，接收一行阶段说明，
    回调异常不影响发现流程。
    """
    rp = cfg.get("red_packet", {})
    kws = list(rp.get("keywords") or ["红包"])
    title_kws = list(rp.get("title_keywords") or ["红包"])
    title_only = bool(rp.get("search_title_only", True))
    src = rp.get("sources") or {}
    forum = str(rp.get("forum") or "water")
    cands = {}
    st_s = state if state is not None else {}

    def late():
        """本轮发现截止时间是否已到；deadline 为 None 时永不超时。"""
        return deadline is not None and time.time() >= deadline

    def progress(msg):
        """调用 on_progress 汇报阶段进度，忽略回调异常。"""
        if on_progress is not None:
            try:
                on_progress(msg)
            except Exception:
                pass

    # 1) 全站最新回复里标题带关键词的（新红包基本都在这）
    if src.get("whats_new", True) and not late():
        try:
            for u, t in whats_new_threads(client, title_kws, pages=int(rp.get("whats_new_pages", 2) or 2)):
                cands.setdefault(u, t)
                if late():
                    break
        except WafBlocked:
            raise
        except Exception:
            pass

    # 2) 全站搜索：普通模式每轮换一个关键词，全量模式遍历全部关键词
    if src.get("search", True) and kws and not late():
        if full:
            kw_list = kws
        else:
            cur = int(st_s.get("search_cursor", 0) or 0)
            kw_list = [kws[cur % len(kws)]]
            st_s["search_cursor"] = cur + 1
        for kw_idx, kw in enumerate(kw_list, 1):
            if late():
                break
            try:
                for u in search_threads(client, kw, deadline=deadline, title_only=title_only):
                    cands.setdefault(u, "")
                    if late():
                        break
            except WafBlocked:
                raise
            except Exception:
                pass
            progress("关键词 %d/%d：%s · 候选 %d" % (kw_idx, len(kw_list), kw, len(cands)))

    # 3) 水区历史页：很早发但没领完的红包也能翻出来
    if src.get("forum_pages", True) and not late():
        total = max(1, int(rp.get("forum_total_pages", 125) or 125))
        if full:
            pages = list(range(1, total + 1))
        else:
            cur = int(st_s.get("forum_cursor", 1) or 1)
            per = int(rp.get("forum_pages_per_scan", 3) or 3)
            pages = [((cur - 1 + i) % total) + 1 for i in range(per)]
        moved = 0
        total_pages = len(pages)
        for pg_idx, pg in enumerate(pages, 1):
            if late():
                break
            try:
                for u, t in forum_threads(client, forum, pg, pg, title_kws):
                    cands.setdefault(u, t)
                    if late():
                        break
            except WafBlocked:
                raise
            except Exception:
                pass
            moved += 1
            if pg_idx % 20 == 0 or pg_idx == total_pages:
                progress("水区历史页 %d/%d · 候选 %d" % (pg_idx, total_pages, len(cands)))
        if not full:
            st_s["forum_cursor"] = ((cur - 1 + moved) % total) + 1

    # 4) 额外版块：不按标题过滤，标题里没写红包的求助帖同样进入候选
    extra = [str(x).strip() for x in (rp.get("extra_forums") or []) if str(x).strip()]
    if src.get("forum_pages", True) and extra and not late():
        total = max(1, int(rp.get("extra_forums_total_pages", 140) or 140))
        per = max(1, int(rp.get("extra_forums_pages_per_scan", 1) or 1))
        if full:
            for sec_idx, sec in enumerate(extra, 1):
                if late():
                    break
                base = "/" + sec.strip("/") + "/"
                for pg in range(1, total + 1):
                    if late():
                        break
                    try:
                        got = section_threads(client, base, pg, pg, None)
                    except WafBlocked:
                        raise
                    except Exception:
                        got = []
                    if not got:
                        break
                    for u, t in got:
                        cands.setdefault(u, t)
                    if pg % 20 == 0 or pg == total:
                        progress("补充版块 %d/%d 第 %d 页 · 候选 %d" % (sec_idx, len(extra), pg, len(cands)))
                progress("补充版块 %d/%d：%s 已翻完 · 候选 %d" % (sec_idx, len(extra), base, len(cands)))
        else:
            cursors = st_s.setdefault("extra_forum_cursors", {})
            idx = int(st_s.get("extra_forum_index", 0) or 0) % len(extra)
            for _ in range(per):
                if late():
                    break
                base = "/" + extra[idx].strip("/") + "/"
                cur = int(cursors.get(base, 1) or 1)
                if cur < 1 or cur > total:
                    cur = 1
                try:
                    got = section_threads(client, base, cur, cur, None)
                except WafBlocked:
                    raise
                except Exception:
                    got = []
                if got:
                    for u, t in got:
                        cands.setdefault(u, t)
                    cursors[base] = (cur % total) + 1
                    progress("补充版块 %s 第 %d 页 · 候选 %d" % (base, cur, len(cands)))
                else:
                    cursors[base] = 1
                    progress("补充版块 %s 第 %d 页为空 · 候选 %d" % (base, cur, len(cands)))
                idx = (idx + 1) % len(extra)
                st_s["extra_forum_index"] = idx

    return cands


def claim_red_packet(client, claim, thread_url, message):
    """给指定红包帖提交 openBonus 表单并对比钱包前后差额。

    返回 (ok, amount)：提交被 WAF 拦截抛 WafBlocked；页面错误或无表单
    返回 (False, 0.0)；钱包差值为 0 视为已领过或已领完。
    """
    w0 = current_wallet(client)
    human_pause(1.2, 3.8)
    st, html = client.post(claim["action"], {"_xfToken": claim["token"], "bonus_message": message},
                           headers={"Referer": thread_url, "X-Requested-With": "XMLHttpRequest"})
    if is_waf(st, html):
        raise WafBlocked()
    w1 = current_wallet(client)
    if w0 is None or w1 is None:
        return False, 0.0
    amt = round(w1 - w0, 2)
    return (amt > 0), max(amt, 0.0)


def thread_last_page_url(url, html):
    """从主题页的分页链接里取最大页码，返回该主题最后一页的 URL。

    页面没有分页链接时返回 None；用于全量巡检在首页没发现 openBonus
    表单时补查末页，避免红包发在回复楼里的帖子被漏掉。
    """
    path = urllib.parse.urlparse(url).path.rstrip('/')
    if not path:
        return None
    pages = []
    for m in re.finditer(re.escape(path) + r'/page-(\d+)', html or ""):
        try:
            pages.append(int(m.group(1)))
        except ValueError:
            pass
    if not pages:
        return None
    return url.rstrip('/') + '/page-%d' % max(pages)


def _thread_title(html):
    """从 <title> 提帖子标题：去掉「| MineBBS 我的世界中文论坛」后缀和「闲聊 - 」前缀。"""
    m = re.search(r"<title>\s*(.*?)\s*</title>", html, re.S)
    if not m:
        return ""
    t = re.sub(r"\s+", " ", m.group(1)).strip()
    t = re.sub(r"\s*[|\-–—]\s*MineBBS\s*(?:我的世界中文论坛)?\s*$", "", t).strip()
    t = re.sub(r"^闲聊\s*-\s*", "", t).strip()
    try:
        import html as _h
        t = _h.unescape(t)
    except Exception:
        pass
    return t


def scan_red_packets(client, cfg, state, limit=None, on_msg=None, full=False, on_progress=None):
    """巡检一轮红包。返回 {scanned, claimed:[{url,title,amount}], earned, skipped, elapsed, timed_out, queued}

    流程：discover_red_threads 汇总候选 → 新候选与 state["red_queue"] 合并 →
    逐个打开找 openBonus 表单 → 每个表单提交一次并对比钱包前后差额。
    limit 不传时取 red_packet.max_threads_per_scan；单轮总时长受
    red_packet.scan_timeout_seconds 限制（默认 60 秒，0 = 不限），到点就把
    timed_out 置 True 收工，没轮到的候选留在 red_queue 里下次继续。
    full=True 时做全量巡检：遍历全部关键词搜索页、水区与补充版块历史页，不限帖数、不限
    时间，只处理未检查过的候选（跳过 state["red_checked"] 里已有的主题）。
    on_progress 为可选进度回调，接收发现候选与检查候选的阶段说明。
    """
    rp = cfg.get("red_packet", {})
    res = {"scanned": 0, "claimed": [], "earned": 0.0, "skipped": 0,
           "elapsed": 0.0, "timed_out": False, "queued": 0}
    if not rp.get("enabled", True):
        res["disabled"] = True
        return res

    started = time.time()
    budget = 0.0 if full else float(rp.get("scan_timeout_seconds", 60) or 0)
    scan_deadline = started + budget if budget > 0 else None

    def late():
        """本轮巡检是否到达时间上限；full=True 或 scan_timeout_seconds=0 时永不超时。"""
        return scan_deadline is not None and time.time() >= scan_deadline

    checked = state.setdefault("red_checked", {})
    now = started
    # 清理太老的已检查记录，state 不会越滚越大（checked_keep_days=0 时不清）
    keep_days = float(rp.get("checked_keep_days", 30) or 0)
    if keep_days > 0:
        cutoff = now - keep_days * 86400
        checked = {u: t for u, t in checked.items() if float(t or 0) >= cutoff}
        state["red_checked"] = checked

    cands = discover_red_threads(client, cfg, state, deadline=scan_deadline, full=full,
                                 on_progress=on_progress)
    recheck = float(rp.get("recheck_hours", 6) or 6) * 3600
    claimed_keep = max(1, int(rp.get("claimed_keep", 200) or 200))
    msgs = rp.get("claim_message") or ["感谢楼主的红包！"]

    def skip_checked(url):
        """是否跳过这个主题：全量模式跳所有看过的，普通模式按 recheck_hours 重检。"""
        if url not in checked:
            return False
        if full:
            return True
        try:
            last = float(checked.get(url, 0) or 0)
        except Exception:
            last = 0
        return now - last < recheck

    # 读取/整理持久候选队列；旧字符串条目也兼容
    queue = state.setdefault("red_queue", [])
    norm = []
    qseen = set()
    for item in queue:
        if isinstance(item, str):
            entry = {"url": item, "title": ""}
        elif isinstance(item, dict):
            entry = {"url": str(item.get("url") or ""), "title": str(item.get("title") or "")}
        else:
            continue
        u = entry["url"]
        if not u or u in qseen or skip_checked(u):
            continue
        qseen.add(u)
        norm.append(entry)
    # 新发现的候选插到队首，旧队列排在后面继续消化
    fresh = []
    for u, t in cands.items():
        if not u or u in qseen or skip_checked(u):
            continue
        qseen.add(u)
        fresh.append({"url": u, "title": t or ""})
    queue[:] = fresh + norm

    limit = 10 ** 9 if full else int(limit or rp.get("max_threads_per_scan", 16) or 16)
    if on_progress is not None and queue:
        try:
            on_progress("检查候选 0/%d" % min(len(queue), limit))
        except Exception:
            pass
    tried = 0
    while queue and tried < limit:
        if late():
            res["timed_out"] = True
            break
        cand = queue[0]
        url = cand["url"]
        if skip_checked(url):
            queue.pop(0)
            continue
        queue.pop(0)
        tried += 1
        res["scanned"] += 1
        if on_progress is not None and (res["scanned"] == 1 or res["scanned"] % 10 == 0):
            try:
                on_progress("检查候选 %d/%d · 领到 %d 个" % (
                    res["scanned"], res["scanned"] + len(queue), len(res["claimed"])))
            except Exception:
                pass
        try:
            st, html = client.get(url)
            if is_waf(st, html):
                raise WafBlocked()
            if st != 200:
                # 页面暂时打不开不算已检查，放回队尾下次再试
                queue.append(cand)
                continue
            forms = find_bonus_forms(html)
            claim_page = url
            if not forms and full:
                # 全量模式：首页没有表单时补查主题末页（2 页及以上），
                # 红包发在回复楼里的帖子也能捡到。
                last_url = thread_last_page_url(url, html)
                if last_url:
                    st2, html2 = client.get(last_url)
                    if is_waf(st2, html2):
                        raise WafBlocked()
                    if st2 == 200:
                        forms2 = find_bonus_forms(html2)
                        if forms2:
                            forms = forms2
                            claim_page = last_url
                            html = html2
            title = _thread_title(html) or cand.get("title") or url
            if not forms:
                # 正常打开、确实没有可领表单，才记进「已检查」避免重复翻
                checked[url] = now
                continue
            aborted = False
            for claim in forms:
                if late():
                    res["timed_out"] = True
                    queue.insert(0, cand)
                    aborted = True
                    break
                try:
                    ok, amt = claim_red_packet(client, claim, claim_page, random.choice(msgs))
                except WafBlocked:
                    raise
                except Exception as e:  # noqa
                    # 网络异常 / 超时等没有完成提交，不标记已检查，下轮重试
                    res.setdefault("errors", []).append(str(e))
                    queue.insert(0, cand)
                    aborted = True
                    break
                if ok:
                    item = {"url": claim_page, "title": title, "amount": amt}
                    res["claimed"].append(item)
                    res["earned"] = round(res["earned"] + amt, 2)
                    state.setdefault("red_claimed", []).append(
                        {"ts": int(time.time()), "url": claim_page, "title": title, "amount": amt})
                    state["red_claimed"] = state["red_claimed"][-claimed_keep:]
                    if on_msg:
                        on_msg(f"领到 {amt:,.2f} 金粒 · {title[:18]}")
                else:
                    res["skipped"] += 1
            if aborted:
                if res.get("timed_out"):
                    break
                continue
            # 所有表单都提交并拿到页面（领到 / 已领完都算检查过）
            checked[url] = now
        except WafBlocked:
            raise
        except Exception as e:  # noqa
            res.setdefault("errors", []).append(str(e))
            queue.append(cand)
    res["queued"] = len(queue)
    res["elapsed"] = round(time.time() - started, 1)
    if scan_deadline is not None and time.time() >= scan_deadline:
        res["timed_out"] = True
    return res


# ---------------------------------------------------------------------------
# 官方水楼回帖
# ---------------------------------------------------------------------------

def do_water_reply(client, cfg, state, force=False):
    """去官方水楼回一帖。返回 {ok/skipped, message, reason}

    限制：water_reply.daily_max（每天最多几帖）和 min_gap_hours（两次最小间隔），
    force=True 时无视这两条。语料从 water_reply.messages 里随机挑，避开 recently used。
    """
    wr = cfg.get("water_reply", {})
    if not wr.get("enabled", True) and not force:
        return {"skipped": True, "reason": "水楼回帖已在设置里关掉"}
    today = time.strftime("%Y-%m-%d")
    dates = state.setdefault("water_dates", [])
    # 只留这个月的记录
    dates[:] = [d for d in dates if isinstance(d, str) and d[:7] == today[:7]][-40:]
    if not force:
        if dates.count(today) >= int(wr.get("daily_max", 1) or 1):
            return {"skipped": True, "reason": "今天水楼已经回过帖了"}
        gap = float(wr.get("min_gap_hours", 4) or 4) * 3600
        if time.time() - float(state.get("water_last", 0) or 0) < gap:
            return {"skipped": True, "reason": "离上次回帖还没隔够时间"}

    thread = wr.get("thread", "minebbs.1632")
    st, html = client.get(f"/threads/{thread}/latest")
    if is_waf(st, html):
        raise WafBlocked()
    if st != 200:
        raise RuntimeError(f"水楼打不开 HTTP {st}")

    m = re.search(r'<form[^>]+action="([^"]+/add-reply)"[^>]*>', html)
    if not m:
        raise RuntimeError("水楼页没找到回复表单（可能论坛改版了）")
    action = m.group(1)
    end = html.find("</form>", m.end())
    inner = html[m.end():end if end > 0 else len(html)]
    fields = dict(_form_fields(inner))
    if "_xfToken" not in fields:
        tm = re.search(r'data-csrf="([^"]+)"', html)
        if tm:
            fields["_xfToken"] = tm.group(1)
        else:
            raise RuntimeError("回帖表单缺 _xfToken")

    used_keep = max(1, int(wr.get("used_keep", 20) or 20))
    messages = [str(x) for x in (wr.get("messages") or WATER_REPLIES) if str(x).strip()] or WATER_REPLIES
    used = state.get("water_used", [])[-used_keep:]
    cand = [x for x in messages if x not in used] or messages
    msg = random.choice(cand)
    fields["message"] = msg

    # 先停留片刻再输入文字，节奏接近真人
    human_pause(1.5, 3.5)
    time.sleep(typing_time(msg))
    st, html = client.post(action, fields, headers={
        "Referer": BASE + f"/threads/{thread}/",
        "X-Requested-With": "XMLHttpRequest",
    })
    if is_waf(st, html):
        raise WafBlocked()

    # 判断是否成功：错误响应里也会把刚提交的原文回显在 textarea 里，
    # 所以不能只看「msg 在页面里」。先找错误块，再要求页面里有已发布帖子
    # 的结构（<article class="message..."> 或 XenForo 的 message--sent 标记）。
    err = ""
    em = re.search(r'blockMessage--error[^>]*>(.*?)</div>', html, re.S)
    if em:
        err = _unescape_text(em.group(1))
    posted_marker = bool(re.search(r'<article\b[^>]*class="[^"]*message[^"]*"', html, re.I)
                         or "message--sent" in html
                         or "data-content=\"message\"" in html)
    ok = (not err) and (msg[:10] in html) and posted_marker
    if ok:
        dates.append(today)
        state["water_last"] = time.time()
        used.append(msg)
        state["water_used"] = used[-used_keep:]
    elif not err:
        err = "提交后没看到已发布的回复，可能被审核 / 表单字段变了"
    return {"ok": ok, "message": msg, "error": err}
