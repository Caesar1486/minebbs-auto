def load_requests():
    """返回 requests 模块；没装（或 MINEBBS_HTTP=urllib）时返回 None，改用内置 urllib 实现。"""
    if (os.environ.get("MINEBBS_HTTP") or "").strip().lower() == "urllib":
        return None
    try:
        import requests  # noqa
        return requests
    except ImportError:
        return None


class _UrllibCookies:
    """标准库 HTTP 后端使用的 Cookie 容器。

    对外提供与 requests.Session.cookies 相同的常用接口：set(name, value,
    domain, path) 写入或覆盖一条 Cookie，迭代时依次产出 Cookie 对象（含
    name / value 属性）。底层直接操作 http.cookiejar.CookieJar，服务端返回的
    Set-Cookie 与手工写入的 Cookie 共用同一个 jar。
    """

    def __init__(self, jar):
        """包一层 http.cookiejar.CookieJar。"""
        self._jar = jar

    def set(self, name, value, domain="", path="/"):
        """写入一条会话 cookie；服务端 Set-Cookie 会覆盖同一条。"""
        cookie = http.cookiejar.Cookie(
            version=0, name=name, value=value, port=None, port_specified=False,
            domain=domain or "", domain_specified=bool(domain),
            domain_initial_dot=str(domain).startswith("."), path=path or "/",
            path_specified=True, secure=False, expires=None, discard=True,
            comment=None, comment_url=None, rest={}, rfc2109=False,
        )
        self._jar.set_cookie(cookie)

    def __iter__(self):
        """按加入顺序迭代 cookie（元素有 name / value 属性）。"""
        return iter(list(self._jar))


class _UrllibResponse:
    """_UrllibSession 的返回值，只保留调用方用到的 status_code 和 text。"""

    def __init__(self, status_code, text):
        """记下状态码和解码后的正文。"""
        self.status_code = status_code
        self.text = text


class _UrllibSession:
    """未安装 requests 时使用的标准库 HTTP 会话。

    对外接口对齐 requests.Session 中用到的部分：
        headers        默认请求头字典，可在实例上直接更新；
        cookies        _UrllibCookies，支持 set() 与迭代；
        request(...)   发请求并返回 _UrllibResponse。
    基于 urllib.request.OpenerDirector + HTTPCookieProcessor 实现，自动处理
    Cookie 回传、302 重定向与 POST 表单编码；HTTP 4xx/5xx（包括 WAF 常用的
    468）不抛异常，而是与正常响应一样返回状态码和正文。
    """

    def __init__(self):
        """建 CookieJar 与 opener，暴露和 requests.Session 一样的 headers / cookies。"""
        self.headers = {}
        self._jar = http.cookiejar.CookieJar()
        self.cookies = _UrllibCookies(self._jar)
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._jar))

    def request(self, method, url, data=None, headers=None, timeout=None, **kw):
        """发请求返回 _UrllibResponse；HTTP 错误码（含 WAF 的 468）当普通响应返回。"""
        h = dict(self.headers)
        if headers:
            h.update(headers)
        body = None
        if data is not None:
            if isinstance(data, (dict, list)):
                body = urllib.parse.urlencode(data).encode("utf-8")
            elif isinstance(data, str):
                body = data.encode("utf-8")
            else:
                body = data
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        try:
            resp = self._opener.open(req, timeout=timeout)
            raw = resp.read()
            status = resp.getcode()
            charset = resp.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
            charset = (e.headers.get_content_charset() if e.headers else None) or "utf-8"
        return _UrllibResponse(status, raw.decode(charset, "replace"))


def env_report(quiet=False):
    """基础环境自检，返回 (ok, lines)；quiet 透传给 load_config()。"""
    lines = []
    ok = True
    v = sys.version_info
    lines.append(f"Python   {v.major}.{v.minor}.{v.micro}  ({sys.executable})")
    if (v.major, v.minor) < (3, 6):
        ok = False
        lines.append("  ✗ 需要 Python 3.6+")
    else:
        lines.append("  ✓ 版本够用")
    lines.append("终端     " + ("是（彩色界面）" if sys.stdout.isatty() else "否（纯文本模式）"))
    lines.append("平台     " + ("Termux" if os.environ.get("TERMUX_VERSION") else sys.platform))
    rq = load_requests()
    if rq is not None:
        lines.append(f"HTTP     requests {getattr(rq, '__version__', '')}（已装，自动使用）")
    else:
        lines.append("HTTP     标准库 urllib（无需装任何包）")
    lines.append("目录     " + APP_DIR)
    cfg = load_config(quiet=quiet)
    lines.append("Cookie   " + ("已配置" if cfg.get("cookies") else "未配置（面板里选「更新 Cookie」）"))
    return ok, lines


# ---------------------------------------------------------------------------
# 网络层
# ---------------------------------------------------------------------------







class MineBBS:
    """MineBBS 站内 HTTP 会话与安全边界。

    根据环境自动选择 requests.Session（已安装且未设置 MINEBBS_HTTP=urllib）
    或内置 _UrllibSession。所有请求经 _safe_url() 限定到 www.minebbs.com，
    经 _req() 统一应用超时、随机停顿和请求计数；Cookie 从 cfg["cookies"] 注入，
    服务端续期后的 Cookie 由 sync_cookies() 合并回配置。
    http.timeout / http.pace_min / http.pace_max 每次读取当前配置，修改后对
    后续请求生效。
    """

    def __init__(self, cfg):
        """从配置里取 UA / Cookie / http.* 参数，建 HTTP 会话（有 requests 用它，没有用标准库）。"""
        rq = load_requests()
        self.cfg = cfg
        http = cfg.get("http") or {}
        self.timeout = float(http.get("timeout", 30) or 30)
        self.pace_min = float(http.get("pace_min", 0.35) or 0)
        self.pace_max = float(http.get("pace_max", 1.2) or 0)
        self.ua = cfg.get("user_agent") or DEFAULT_UA
        if rq is not None:
            self.s = rq.Session()
            self.backend = "requests"
        else:
            self.s = _UrllibSession()
            self.backend = "urllib"
        self.s.headers.update({
            "User-Agent": self.ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        for name, value in (cfg.get("cookies") or {}).items():
            self.s.cookies.set(name, value, domain="www.minebbs.com", path="/")
        self.pace = True          # True = 每次请求后随机等待 pace_min~pace_max 秒，控制请求节奏
        self.request_count = 0

    def cookie_dict(self):
        """返回当前会话中的 Cookie 字典（name → value），供同步与脱敏展示使用。"""
        return {c.name: c.value for c in self.s.cookies}

    def sync_cookies(self):
        """把最新的 cookie（含服务端续期过的）写回配置。"""
        cur = self.cookie_dict()
        old = dict(self.cfg.get("cookies") or {})
        merged = dict(old)
        merged.update(cur)
        if merged != old:
            self.cfg["cookies"] = merged
            save_config(self.cfg)

    @staticmethod
    def _safe_url(path):
        """把请求路径收敛到本站：只接受 / 开头的站内路径或 www.minebbs.com 的 HTTPS URL。

        页面里解析出的 form action / 红包链接 / 跳转地址都不可信。如果直接
        把「https://别的站/...」交给会话，Cookie 虽然按域隔离，但请求本身
        会被带到站外（SSRF / 探测内网）。这里统一拦住，非本站一律报错。
        """
        raw = str(path or "").strip()
        if raw.startswith("/") and not raw.startswith("//"):
            return BASE + raw
        try:
            u = urllib.parse.urlsplit(raw)
        except Exception:
            raise ValueError("非法请求地址：%r" % (raw[:60],))
        if u.scheme == "https" and u.netloc == "www.minebbs.com":
            return raw
        raise ValueError("拒绝请求站外地址：%r" % (raw[:60],))

    def _req(self, method, path, **kw):
        """发送一次站内请求并返回原始响应对象。

        参数：
            method: "GET" / "POST" 等 HTTP 方法。
            path: 站内路径或 www.minebbs.com 的 HTTPS URL，先经 _safe_url() 校验；
                站外地址抛 ValueError。
            **kw: 透传给底层会话的 timeout / data / headers 等参数。
        异常：
            底层网络异常统一包装为 RuntimeError("网络错误：...")。
        副作用：
            request_count 加 1；pace 为真且 pace_max > 0 时，按配置区间随机等待。
        """
        url = self._safe_url(path)
        kw.setdefault("timeout", self.timeout)
        try:
            r = self.s.request(method, url, **kw)
        except Exception as e:  # noqa
            raise RuntimeError(f"网络错误：{e}")
        self.request_count += 1
        if self.pace and self.pace_max > 0:
            time.sleep(random.uniform(min(self.pace_min, self.pace_max), self.pace_max))
        return r

    def get(self, path, **kw):
        """发送 GET 请求，返回 (status_code, text)。路径校验与限速见 _req()。"""
        r = self._req("GET", path, **kw)
        return r.status_code, r.text

    def post(self, path, data=None, headers=None, **kw):
        """发送 POST 请求，返回 (status_code, text)。

        默认附带 Referer=https://www.minebbs.com/ 与 Origin=https://www.minebbs.com，
        调用方可通过 headers 覆盖；data 由底层会话按表单编码。
        """
        h = {"Referer": BASE + "/", "Origin": BASE}
        if headers:
            h.update(headers)
        r = self._req("POST", path, data=data, headers=h, **kw)
        return r.status_code, r.text


def is_waf(status, html):
    """判断响应是不是雷池 WAF 的验证页（HTTP 468 / 挑战页特征文本）。"""
    if status == 468:
        return True
    if "slg-title" in html or "challenge.rivers.chaitin.cn" in html:
        return True
    return "安全检测能力由" in html and "WAF" in html
