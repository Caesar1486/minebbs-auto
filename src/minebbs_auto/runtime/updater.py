REPO = "Caesar1486/minebbs-auto"
UPDATE_ASSET = "https://github.com/Caesar1486/minebbs-auto/releases/latest/download/minebbs_auto.py"
MIRROR_HOSTS = (
    "cdn.jsdelivr.net",
    "gcore.jsdelivr.net",
    "fastly.jsdelivr.net",
    "testingcf.jsdelivr.net",
)
# 兜底用的 @2 浮动标签；各节点对它的缓存更新时间不一致，只在取不到精确版本时使用
UPDATE_MIRRORS = tuple(
    "https://%s/gh/%s@2/minebbs_auto.py" % (host, REPO) for host in MIRROR_HOSTS
)


def _jsdelivr_latest_tag(timeout=6):
    """向 jsDelivr 元数据接口取最新发布版本（如 v2.6.1）；失败返回空串。

    镜像的 @2 浮动标签在不同节点上可能缓存着不同旧版本，直接比 @2 会漏掉
    新版本；改用精确版本标签（@vX.Y.Z）后四个节点返回同一份文件。
    """
    url = "https://data.jsdelivr.com/v1/packages/gh/" + REPO
    data = json.loads(_http_get_bytes(url, timeout=timeout, limit=512 * 1024).decode("utf-8"))
    versions = []
    for item in data.get("versions") or []:
        ver = str(item.get("version") or "") if isinstance(item, dict) else ""
        if re.match(r"^\d+\.\d+\.\d+$", ver):
            versions.append(ver)
    if not versions:
        return ""
    return "v" + max(versions, key=_ver_tuple)


def _update_candidates():
    """返回更新候选列表：(标签, URL)。精确版本镜像排在浮动标签前面。"""
    candidates = [("GitHub", UPDATE_ASSET)]
    try:
        tag = _jsdelivr_latest_tag()
    except Exception:  # noqa
        tag = ""
    if tag:
        for host in MIRROR_HOSTS:
            candidates.append((
                "jsDelivr %s @%s" % (host, tag),
                "https://%s/gh/%s@%s/minebbs_auto.py" % (host, REPO, tag),
            ))
    for i, url in enumerate(UPDATE_MIRRORS, 1):
        candidates.append(("镜像%d" % i, url))
    return candidates


def _http_get_bytes(url, timeout=30, limit=4 * 1024 * 1024):
    """用标准库下载 url（不带 Cookie），超过 limit 抛错。"""
    req = urllib.request.Request(url, headers={"User-Agent": "minebbs-auto/" + VERSION})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("响应过大")
    return data


def _ver_tuple(s):
    """'v2.4.0' → (2, 4, 0)，不够三位补 0。"""
    nums = [int(x) for x in re.findall(r"\d+", str(s or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def _check_update_payload(data, tag=None):
    """校验下载到的 minebbs_auto.py：大小、关键标记、版本号和语法；返回版本号。tag 非空时要求版本一致。"""
    if len(data) < 20000:
        raise ValueError("文件太小，不像完整程序")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("不是 UTF-8 文本")
    if "MineBBS" not in text or "minebbs_auto" not in text:
        raise ValueError("内容不像 minebbs_auto.py")
    m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', text, re.M)
    if not m:
        raise ValueError("找不到 VERSION")
    ver = m.group(1)
    want = str(tag or "").lstrip("vV")
    if want and _ver_tuple(ver) != _ver_tuple(want):
        raise ValueError("版本号对不上：文件是 v%s，Release 是 v%s" % (ver, want))
    compile(text, "minebbs_auto.py", "exec")
    return ver


def _apply_update(data, path):
    """原子替换程序文件：先写同目录临时文件，再 os.replace，保留可执行位。"""
    tmp = path + ".update"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)
