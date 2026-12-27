#!/bin/sh
# MineBBS 金粒管家 · 一键安装脚本（Linux / macOS / Android Termux / FreeBSD / OpenBSD）
#
# 用法：
#   curl -fsSL https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh
#   wget -qO- https://raw.githubusercontent.com/Caesar1486/minebbs-auto/main/install.sh | sh
#
# 传参数时在 sh 后面加 -s --：
#   curl -fsSL .../install.sh | sh -s -- --dir ~/apps/minebbs-auto
#
# 参数：
#   --dir PATH     安装目录（默认 ~/minebbs-auto）
#   --no-run       只下载程序、做环境自检，不进入向导、不启动守护进程
#   --no-daemon    进入向导 / 面板，但不自动启动守护进程
#   -h, --help     显示这段说明
#
# 流程：检查并安装 Python 3.6+ → 下载最新版到安装目录 → 环境自检 →
# 没有 Cookie 时进入向导 → 已有 Cookie 或向导完成后自动启动守护进程。
# 程序本身不用装第三方包。

set -u

REPO="Caesar1486/minebbs-auto"
RAW_BASE="https://raw.githubusercontent.com/$REPO/main"
REL_BASE="https://github.com/$REPO/releases/latest/download"
# jsDelivr 多节点兜底。具体版本标签在检查完 Python 后解析：优先取 jsDelivr
# 元数据里的最新版本（精确标签 @vX.Y.Z，各节点内容一致），取不到才用兜底版本。
MIRROR_TAG_FALLBACK="v2.6.18"
MIRROR_HOSTS="fastly.jsdelivr.net testingcf.jsdelivr.net gcore.jsdelivr.net cdn.jsdelivr.net"
MIRROR_BASES=""
FILES="minebbs_auto.py config.example.json config.schema.json"

DIR="${MINEBBS_DIR:-$HOME/minebbs-auto}"
RUN_WIZARD=1
START_DAEMON=1

# 终端里画下载进度条；重定向或日志里只打静态文字
TTY_UI=0
if [ -t 1 ] && [ "${TERM:-}" != "dumb" ]; then
    TTY_UI=1
fi

# 轮询间隔（毫秒）；进度行始终只占一行、原地刷新，列数探测不到时按 80 列处理
TICK_MS=100
sleep 0.1 2>/dev/null || TICK_MS=1000
COLS=80

term_cols() {  # 取终端列数：COLUMNS → tput → stty → Python shutil，取不到用 80
    c=""
    case "${COLUMNS:-}" in
        ''|*[!0-9]*) ;;
        *) [ "$COLUMNS" -ge 20 ] && c="$COLUMNS" ;;
    esac
    if [ -z "$c" ] && command -v tput >/dev/null 2>&1; then
        c=$(tput cols 2>/dev/null) || c=""
    fi
    if [ -z "$c" ] && command -v stty >/dev/null 2>&1; then
        for _sz in "$(stty size </dev/tty 2>/dev/null)" "$(stty size <&1 2>/dev/null)"; do
            _v=${_sz#* }
            case "$_v" in
                ''|*[!0-9]*) ;;
                *) [ "$_v" -ge 20 ] && [ "$_v" -le 1000 ] && c="$_v" && break ;;
            esac
        done
    fi
    if [ -z "$c" ] && [ -n "${PY:-}" ]; then
        c=$("$PY" - <<'PYEOF' 2>/dev/null
import os
try:
    print(os.get_terminal_size(2).columns)
except OSError:
    try:
        print(os.get_terminal_size(os.open("/dev/tty", os.O_RDONLY)).columns)
    except OSError:
        print(80)
PYEOF
) || c=""
    fi
    case "$c" in
        ''|*[!0-9]*) c=80 ;;
        *) [ "$c" -lt 20 ] || [ "$c" -gt 1000 ] && c=80 ;;
    esac
    printf '%s' "$c"
}

if [ "$TTY_UI" = "1" ]; then
    trap 'printf "\033[?25h"' EXIT
fi

info() { printf '  %s\n' "$*"; }
step() { printf '\n▸ %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }
die()  { printf '\n✗ %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
用法：install.sh [--dir PATH] [--no-run] [--no-daemon]
  --dir PATH     安装目录（默认 ~/minebbs-auto）
  --no-run       只下载程序、做环境自检，不进入向导、不启动守护进程
  --no-daemon    进入向导 / 面板，但不自动启动守护进程
  -h, --help     显示本说明
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dir)
            [ $# -ge 2 ] || die "--dir 后面要跟路径"
            DIR="$2"; shift 2 ;;
        --dir=*) DIR="${1#--dir=}"; shift ;;
        --no-run) RUN_WIZARD=0; START_DAEMON=0; shift ;;
        --no-daemon) START_DAEMON=0; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "不认识的参数：$1（--help 看用法）" ;;
    esac
done

case "$DIR" in
    "~") DIR="$HOME" ;;
    "~/"*) DIR="$HOME/${DIR#\~/}" ;;
esac

# ---------------------------------------------------------------------------
# 1. 平台与 Python
# ---------------------------------------------------------------------------
step "检查环境"
OS="linux"
UNAME_S="$(uname -s 2>/dev/null || echo unknown)"
if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux/files/usr ]; then
    OS="termux"
elif [ "$UNAME_S" = "Darwin" ]; then
    OS="macos"
elif [ "$UNAME_S" = "FreeBSD" ]; then
    OS="freebsd"
elif [ "$UNAME_S" = "OpenBSD" ]; then
    OS="openbsd"
fi
info "平台：$OS"

find_python() {
    for c in python3 python3.13 python3.12 python3.11 python3.10 python3.9 python3.8 python3.7 python3.6 python; do
        if command -v "$c" >/dev/null 2>&1 \
            && "$c" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 6) else 1)' >/dev/null 2>&1; then
            PY="$c"
            return 0
        fi
    done
    PY=""
    return 1
}

PY=""
if ! find_python; then
    info "没找到 Python 3.6+，尝试自动安装 …"
    SUDO=""
    if [ "$(id -u)" != "0" ]; then
        if command -v sudo >/dev/null 2>&1; then
            SUDO="sudo"
        elif command -v doas >/dev/null 2>&1; then
            SUDO="doas"
        fi
    fi
    if [ "$OS" = "termux" ]; then
        pkg update -y >/dev/null 2>&1 || true
        pkg install -y python || die "pkg install python 失败，请手动装好后重跑"
    elif [ "$OS" = "macos" ]; then
        if command -v brew >/dev/null 2>&1; then
            brew install python || die "brew install python 失败"
        else
            if command -v xcode-select >/dev/null 2>&1; then
                xcode-select --install >/dev/null 2>&1 || true
            fi
            die "缺少 Python 3.6+。请在弹出的窗口里安装 Xcode 命令行工具（或从 python.org 装 Python），完成后重跑本脚本"
        fi
    elif [ "$OS" = "freebsd" ]; then
        $SUDO env ASSUME_ALWAYS_YES=yes pkg install -y python3 || die "pkg install python3 失败"
    elif [ "$OS" = "openbsd" ]; then
        $SUDO pkg_add python%3 || die "pkg_add python%3 失败"
    elif command -v apt-get >/dev/null 2>&1; then
        $SUDO apt-get update -y >/dev/null 2>&1 || true
        $SUDO apt-get install -y python3 || die "apt-get install python3 失败"
    elif command -v dnf >/dev/null 2>&1; then
        $SUDO dnf install -y python3 || die "dnf install python3 失败"
    elif command -v yum >/dev/null 2>&1; then
        $SUDO yum install -y python3 || die "yum install python3 失败"
    elif command -v pacman >/dev/null 2>&1; then
        $SUDO pacman -Sy --noconfirm python || die "pacman 安装 python 失败"
    elif command -v zypper >/dev/null 2>&1; then
        $SUDO zypper -n install python3 || die "zypper 安装 python3 失败"
    elif command -v apk >/dev/null 2>&1; then
        $SUDO apk add --no-cache python3 || die "apk add python3 失败"
    elif command -v xbps-install >/dev/null 2>&1; then
        $SUDO xbps-install -Sy python3 || die "xbps-install python3 失败"
    elif command -v nix-env >/dev/null 2>&1; then
        nix-env -iA nixpkgs.python3 || die "nix-env 安装 python3 失败"
    else
        die "系统里没有可用的包管理器，请先从 https://www.python.org/downloads/ 安装 Python 3.6+"
    fi
    find_python || die "仍找不到 Python 3.6+，请手动安装后重跑本脚本"
fi
ok "Python $("$PY" -c 'import platform; print(platform.python_version())')（$PY）"

# ---------------------------------------------------------------------------
# 2. 下载程序
# ---------------------------------------------------------------------------
fetch() {  # fetch URL DEST
    if command -v curl >/dev/null 2>&1; then
        case "$1" in
            *github*)  # GitHub 不通时不要在单个地址上等太久，失败后很快走镜像
                curl -fsSL --connect-timeout 3 --max-time 8 -o "$2" "$1" 2>/dev/null && return 0 ;;
            *)
                curl -fsSL --connect-timeout 4 --max-time 30 --retry 1 --retry-delay 1 -o "$2" "$1" 2>/dev/null && return 0 ;;
        esac
        return 1
    fi
    if command -v wget >/dev/null 2>&1; then
        wget -q -T 5 -t 2 -O "$2" "$1" 2>/dev/null && return 0
        return 1
    fi
    if [ -n "${PY:-}" ]; then
        "$PY" - "$1" "$2" <<'PYEOF' 2>/dev/null && return 0
import sys, urllib.request
try:
    req = urllib.request.Request(sys.argv[1], headers={"User-Agent": "minebbs-auto-installer"})
    with urllib.request.urlopen(req, timeout=20) as r, open(sys.argv[2], "wb") as f:
        f.write(r.read(10 * 1024 * 1024))
except Exception:
    sys.exit(1)
PYEOF
    fi
    return 1
}

file_size() {  # 文件大小（字节），文件还没建出来时输出 0 且不报错
    if [ -f "$1" ]; then
        s=$(wc -c < "$1" 2>/dev/null) || s=0
        printf '%s' "$((s + 0))"
    else
        printf '0'
    fi
}

human_size() {  # 字节数 → 198 KB / 1.2 MB
    b="$1"
    if [ "$b" -ge 1048576 ]; then
        printf '%d.%d MB' $((b / 1048576)) $(( (b % 1048576) * 10 / 1048576 ))
    elif [ "$b" -ge 1024 ]; then
        printf '%d KB' $((b / 1024))
    else
        printf '%d B' "$b"
    fi
}

size_short() {  # 窄格式：198K / 1.2M / 512B
    b="$1"
    if [ "$b" -ge 1048576 ]; then
        printf '%d.%dM' $((b / 1048576)) $(( (b % 1048576) * 10 / 1048576 ))
    elif [ "$b" -ge 1024 ]; then
        printf '%dK' $((b / 1024))
    else
        printf '%dB' "$b"
    fi
}

size_pair() {  # 已下载 / 总大小，同单位：67/146 KB
    a="$1"; b="$2"
    if [ "$b" -ge 1048576 ]; then
        printf '%d.%d/%d.%d MB' $((a / 1048576)) $(( (a % 1048576) * 10 / 1048576 )) \
            $((b / 1048576)) $(( (b % 1048576) * 10 / 1048576 ))
    elif [ "$b" -ge 1024 ]; then
        printf '%d/%d KB' $((a / 1024)) $((b / 1024))
    else
        printf '%d/%d B' "$a" "$b"
    fi
}

size_pair_short() {  # 窄格式：67/146K
    a="$1"; b="$2"
    if [ "$b" -ge 1048576 ]; then
        printf '%d.%d/%d.%dM' $((a / 1048576)) $(( (a % 1048576) * 10 / 1048576 )) \
            $((b / 1048576)) $(( (b % 1048576) * 10 / 1048576 ))
    elif [ "$b" -ge 1024 ]; then
        printf '%d/%dK' $((a / 1024)) $((b / 1024))
    else
        printf '%d/%dB' "$a" "$b"
    fi
}

url_size() {  # 取下载地址的文件大小（字节），取不到输出 0
    n=""
    if command -v curl >/dev/null 2>&1; then
        n=$(curl -fsSIL --connect-timeout 3 --max-time 5 "$1" 2>/dev/null \
            | grep -i '^content-length:' | tail -n 1 | cut -d: -f2 | tr -cd '0-9')
    elif command -v wget >/dev/null 2>&1; then
        n=$(wget --spider -S -T 4 -t 1 "$1" 2>&1 \
            | grep -i '^ *content-length:' | tail -n 1 | cut -d: -f2 | tr -cd '0-9')
    elif [ -n "${PY:-}" ]; then
        n=$("$PY" - "$1" 2>/dev/null <<'PYEOF'
import sys, urllib.request
try:
    req = urllib.request.Request(sys.argv[1], method="HEAD",
                                 headers={"User-Agent": "minebbs-auto-installer"})
    with urllib.request.urlopen(req, timeout=5) as r:
        print(r.headers.get("Content-Length", "0") or 0)
except Exception:
    print(0)
PYEOF
)
    fi
    printf '%s' "${n:-0}"
}

spin_char() {  # 帧号 → 旋转一格：| / - \
    case $(( $1 % 4 )) in
        0) printf '|' ;;
        1) printf '/' ;;
        2) printf '-' ;;
        *) printf '%s' '\' ;;
    esac
}

draw_bar() {  # draw_bar 文件名 已下载字节 总字节 帧号；始终只画一行、原地覆盖
    label="$1"; now="$2"; total="$3"; frame="${4:-0}"
    spin=$(spin_char "$frame")

    pct=0; n=0
    if [ "$total" -gt 0 ]; then
        pct=$((now * 100 / total))
        [ "$pct" -gt 100 ] && pct=100
        [ "$pct" -lt 0 ] && pct=0
        n=$((pct * 5 / 100))  # 20% 一个点，最多 5 个
    fi
    dots=""
    i=0
    while [ "$i" -lt "$n" ]; do dots="${dots}."; i=$((i + 1)); done
    if [ -n "$dots" ]; then head="$dots $spin"; headw=$((n + 2)); else head="$spin"; headw=1; fi

    # 网速按轮询帧数估算：已下载字节 / 已过时间
    speed=0
    if [ "$frame" -gt 0 ]; then
        speed=$((now * 1000 / (frame * TICK_MS)))
    fi
    speed_txt="—"
    [ "$speed" -gt 0 ] && speed_txt="$(size_short "$speed")/s"

    eta=""
    if [ "$total" -gt 0 ] && [ "$speed" -gt 0 ]; then
        eta=$(( (total - now) / speed ))
        [ "$eta" -lt 0 ] && eta=0
        if [ "$eta" -ge 60 ]; then
            eta="$((eta / 60))m$((eta % 60))s"
        else
            eta="${eta}s"
        fi
    fi

    # 括号内容统一用紧凑写法，列宽按显示宽度估算（中文按 2 列计）
    if [ "$total" -gt 0 ]; then
        pair=$(size_pair_short "$now" "$total")
        if [ -n "$eta" ]; then
            body="(${pct}% · $pair · $speed_txt · 剩$eta)"
            bodyw=$((14 + ${#pct} + ${#pair} + ${#speed_txt} + ${#eta}))
        else
            body="(${pct}% · $pair · $speed_txt)"
            bodyw=$((9 + ${#pct} + ${#pair} + ${#speed_txt}))
        fi
    else
        now_txt=$(size_short "$now")
        body="(已下载 $now_txt · $speed_txt)"
        bodyw=$((12 + ${#now_txt} + ${#speed_txt}))
    fi

    base=$((2 + headw + 1 + bodyw))
    if [ $((base + ${#label} + 1)) -lt "$COLS" ]; then
        line="  $head $label $body"       # 放得下就带文件名
    elif [ "$base" -lt "$COLS" ]; then
        line="  $head $body"              # 窄终端省略文件名，其余信息保留
    elif [ "$total" -gt 0 ] && [ -n "$eta" ] && [ $((2 + headw + 1 + 9 + ${#pct} + ${#pair} + ${#speed_txt})) -lt "$COLS" ]; then
        line="  $head (${pct}% · $pair · $speed_txt)"   # 再窄就去掉剩余时间
    elif [ "$total" -gt 0 ] && [ $((2 + headw + 1 + 6 + ${#pct})) -lt "$COLS" ]; then
        line="  $head (${pct}%)"
    else
        line="  $head"
    fi
    [ "$line" = "${LAST_LINE:-}" ] && return 0
    LAST_LINE="$line"
    printf '\r%s\033[K' "$line"
}

draw_probe() {  # 探测文件大小时显示旋转提示，避免首次连接阶段看起来卡住
    label="$1"; frame="${2:-0}"
    spin=$(spin_char "$frame")
    line="  $spin $label 正在连接…"
    [ "$line" = "${LAST_LINE:-}" ] && return 0
    LAST_LINE="$line"
    printf '\r%s\033[K' "$line"
}

fetch_show() {  # 带进度下载：fetch_show URL DEST 文件名；成功返回 0
    url="$1"; dest="$2"; label="$3"
    if [ "$TTY_UI" != "1" ]; then
        info "下载 $label …"
        fetch "$url" "$dest" && [ -s "$dest" ]
        return $?
    fi
    rm -f "$dest"
    size_file="$dest.size"
    url_size "$url" >"$size_file" 2>/dev/null &
    ppid=$!
    frame=0
    LAST_LINE=""
    printf '\033[?25l'
    while kill -0 "$ppid" 2>/dev/null; do
        draw_probe "$label" "$frame"
        frame=$((frame + 1))
        sleep 0.1 2>/dev/null || sleep 1
    done
    wait "$ppid" 2>/dev/null || true
    total=$(tr -cd '0-9' <"$size_file" 2>/dev/null)
    rm -f "$size_file"
    [ -n "$total" ] || total=0
    fetch "$url" "$dest" </dev/null >/dev/null 2>&1 &
    dpid=$!
    frame=0
    LAST_LINE=""
    draw_bar "$label" 0 "$total" 0
    while kill -0 "$dpid" 2>/dev/null; do
        now=$(file_size "$dest")
        draw_bar "$label" "$now" "$total" "$frame"
        frame=$((frame + 1))
        sleep 0.1 2>/dev/null || sleep 1
    done
    wait "$dpid"
    rc=$?
    now=$(file_size "$dest")
    if [ "$rc" -eq 0 ] && [ "$now" -gt 0 ]; then
        draw_bar "$label" "$now" "$total" "$frame"
        printf '\033[?25h\r\033[K'
        return 0
    fi
    printf '\033[?25h\r\033[K'
    return 1
}

MIRROR_TAG=""
if [ -n "$PY" ] && command -v "$PY" >/dev/null 2>&1; then
    MIRROR_TAG="$("$PY" - "$REPO" "$MIRROR_TAG_FALLBACK" <<'PYEOF' 2>/dev/null || true
import json, re, sys, urllib.request
try:
    data = {}
    try:
        url = "https://data.jsdelivr.com/v1/packages/gh/" + sys.argv[1]
        req = urllib.request.Request(url, headers={"User-Agent": "minebbs-auto-installer"})
        with urllib.request.urlopen(req, timeout=6) as r:
            data = json.loads(r.read(300000).decode("utf-8"))
    except Exception:
        pass
    versions = [str(x.get("version") or "") for x in (data.get("versions") or []) if isinstance(x, dict)]
    # 元数据有延迟时仍不能低于脚本内置的当前版本
    versions.append(sys.argv[2].lstrip("v"))
    versions = [v for v in versions if re.match(r"^\d+\.\d+\.\d+$", v)]
    if versions:
        print("v" + max(versions, key=lambda v: tuple(int(n) for n in v.split(".")[:3])))
except Exception:
    pass
PYEOF
)"
fi
case "$MIRROR_TAG" in
    v[0-9]*.[0-9]*.[0-9]*) ;;
    *) MIRROR_TAG="$MIRROR_TAG_FALLBACK" ;;
esac
for host in $MIRROR_HOSTS; do
    MIRROR_BASES="$MIRROR_BASES https://$host/gh/$REPO@$MIRROR_TAG"
done
MIRROR_BASES="${MIRROR_BASES# }"

step "下载程序到 $DIR"
COLS=$(term_cols)
mkdir -p "$DIR" || die "创建目录失败：$DIR"
GITHUB_BROKEN=0
PREFERRED_BASE=""
for f in $FILES; do
    tmp="$DIR/.$f.download"
    fetched=0
    # 优先走 jsDelivr 精确版本镜像（移动网络访问 GitHub 经常超时），
    # 第一个成功的节点会记下来，后面的文件直接复用；全部镜像失败再试 GitHub。
    # 循环变量不能叫 base：draw_bar() 里也有同名宽度变量，会把它覆盖成数字
    for src_base in $PREFERRED_BASE $MIRROR_BASES; do
        [ -n "$src_base" ] || continue
        if fetch_show "$src_base/$f" "$tmp" "$f"; then
            mv -f "$tmp" "$DIR/$f"
            PREFERRED_BASE="$src_base"
            fetched=1
            break
        fi
    done
    if [ "$fetched" != "1" ] && [ "$GITHUB_BROKEN" != "1" ]; then
        if fetch_show "$REL_BASE/$f" "$tmp" "$f"; then
            mv -f "$tmp" "$DIR/$f"
            fetched=1
        elif fetch_show "$RAW_BASE/$f" "$tmp" "$f"; then
            mv -f "$tmp" "$DIR/$f"
            fetched=1
        else
            GITHUB_BROKEN=1
        fi
    fi
    if [ "$fetched" != "1" ]; then
        rm -f "$tmp"
        die "下载失败：$f（检查网络能否访问任一 jsDelivr 镜像或 github.com）"
    fi
    ok "$f（已下载完 · $(human_size "$(file_size "$DIR/$f")")）"
done
grep -q "MineBBS" "$DIR/minebbs_auto.py" || die "下载到的 minebbs_auto.py 不完整，请重试"
chmod +x "$DIR/minebbs_auto.py" 2>/dev/null || true

# ---------------------------------------------------------------------------
# 3. 环境自检（程序不用装第三方包）
# ---------------------------------------------------------------------------
step "环境自检"
cd "$DIR" || die "进不去 $DIR"
"$PY" minebbs_auto.py doctor || die "环境自检没通过，按上面的提示处理后再重跑"

has_cookie() {
    "$PY" - "$DIR" <<'PYEOF' >/dev/null 2>&1
import sys
sys.path.insert(0, sys.argv[1])
import minebbs_auto as m
raise SystemExit(0 if (m.load_config().get("cookies") or {}) else 1)
PYEOF
}

# ---------------------------------------------------------------------------
# 4. 首次运行：向导 → 启动守护
# ---------------------------------------------------------------------------
CAN_TTY=0
if ( : </dev/tty ) 2>/dev/null && ( : >/dev/tty ) 2>/dev/null; then
    CAN_TTY=1
fi

if [ "$RUN_WIZARD" = "1" ] && ! has_cookie; then
    step "首次运行：在向导里贴入 Cookie"
    if [ "$CAN_TTY" = "1" ]; then
        "$PY" minebbs_auto.py </dev/tty >/dev/tty 2>&1 || true
    else
        warn "当前没有交互终端，跳过向导。之后手动运行：cd \"$DIR\" && $PY minebbs_auto.py"
    fi
fi

if [ "$START_DAEMON" = "1" ]; then
    if has_cookie; then
        step "启动后台守护进程"
        "$PY" minebbs_auto.py daemon start \
            || warn "守护进程没启动成功，运行 $PY minebbs_auto.py daemon log 查看原因"
    else
        info "还没有配置 Cookie，暂不启动守护进程。"
    fi
fi

# ---------------------------------------------------------------------------
# 5. 收尾
# ---------------------------------------------------------------------------
printf '\n安装完成。\n'
info "安装目录  $DIR"
info "打开面板  cd \"$DIR\" && $PY minebbs_auto.py"
info "守护状态  cd \"$DIR\" && $PY minebbs_auto.py daemon status"
info "查看日志  cd \"$DIR\" && $PY minebbs_auto.py daemon log"
info "以后更新  重新运行本安装脚本即可，config.json 和 state.json 会保留"