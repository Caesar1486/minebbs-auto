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
# 程序本身不依赖第三方包，不需要 pip。

set -u

REPO="Caesar1486/minebbs-auto"
RAW_BASE="https://raw.githubusercontent.com/$REPO/main"
REL_BASE="https://github.com/$REPO/releases/latest/download"
FILES="minebbs_auto.py config.example.json config.schema.json"

DIR="${MINEBBS_DIR:-$HOME/minebbs-auto}"
RUN_WIZARD=1
START_DAEMON=1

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
        curl -fsSL --connect-timeout 15 --retry 2 -o "$2" "$1" 2>/dev/null && return 0
    fi
    if command -v wget >/dev/null 2>&1; then
        wget -q -T 15 -t 2 -O "$2" "$1" 2>/dev/null && return 0
    fi
    "$PY" - "$1" "$2" <<'PYEOF' 2>/dev/null
import sys, urllib.request
req = urllib.request.Request(sys.argv[1], headers={"User-Agent": "minebbs-auto-installer"})
with urllib.request.urlopen(req, timeout=20) as r, open(sys.argv[2], "wb") as f:
    f.write(r.read())
PYEOF
}

step "下载程序到 $DIR"
mkdir -p "$DIR" || die "创建目录失败：$DIR"
for f in $FILES; do
    tmp="$DIR/.$f.download"
    if fetch "$REL_BASE/$f" "$tmp" && [ -s "$tmp" ]; then
        mv -f "$tmp" "$DIR/$f"
    elif fetch "$RAW_BASE/$f" "$tmp" && [ -s "$tmp" ]; then
        mv -f "$tmp" "$DIR/$f"
    else
        rm -f "$tmp"
        die "下载失败：$f（检查网络能否访问 github.com）"
    fi
done
grep -q "MineBBS" "$DIR/minebbs_auto.py" || die "下载到的 minebbs_auto.py 不完整，请重试"
chmod +x "$DIR/minebbs_auto.py" 2>/dev/null || true
ok "minebbs_auto.py / config.example.json / config.schema.json"

# ---------------------------------------------------------------------------
# 3. 环境自检（程序不依赖第三方包，不需要 pip）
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