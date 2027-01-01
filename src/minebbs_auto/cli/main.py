def main():
    """命令行入口：配置标准输出编码、解析子命令并分发处理函数。

    流程：
        1. Python 3.7+ 尝试 reconfigure UTF-8 输出；Windows + Python 3.6
           用 TextIOWrapper 包装 stdout，避免中文与框线字符编码失败。
        2. argparse 注册全部子命令（run / scan / deposit / water / online /
           status / history / cookie / update / autostart / daemon / doctor /
           withdraw / ledger / rank / vip / shop / transfer / community /
           report / config），--version 输出 VERSION。
        3. 无子命令时检查 stdin / stdout 都是 TTY：不是 TTY 则打印可用的一次性
           命令并返回 1；是 TTY 则启动 App().loop()，KeyboardInterrupt 时正常
           退出并返回 0。
        4. 有子命令时调用 args.func(args)，返回值转为进程退出码。
    返回：
        int 进程退出码。
    """
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    elif os.name == "nt":
        # Python 3.6 没有 reconfigure，重定向输出时包一层 UTF-8，免得中文和画框字符报编码错误
        try:
            import io
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                          errors="replace", line_buffering=True)
        except Exception:
            pass

    parser = argparse.ArgumentParser(
        prog="minebbs_auto.py",
        description="MineBBS 金粒管家 —— 签到 · 红包 · 水楼 · 银行 · 在线 · 守护进程",
    )
    parser.add_argument("--version", action="version", version=f"minebbs_auto {VERSION}")
    sub = parser.add_subparsers(dest="cmd")

    p_run = sub.add_parser("run", help="无人值守跑一轮每日流程")
    p_run.add_argument("--jitter", action="store_true", help="先随机等 0~N 秒（模拟人）")
    p_run.add_argument("--no-scan", action="store_true", help="这轮不巡检红包")
    p_run.add_argument("--no-water", action="store_true", help="这轮不去水楼")
    p_run.set_defaults(func=cmd_run)

    p_scan = sub.add_parser("scan", help="只巡检红包（--all 全量搜索所有关键词页与历史页）")
    p_scan.add_argument("--all", action="store_true", help="全量巡检：遍历全部关键词搜索页、水区与补充版块历史页，只处理未检查过的主题，不限帖数与时间")
    p_scan.set_defaults(func=cmd_scan)

    p_dep = sub.add_parser("deposit", help="立刻把钱包闲钱存进银行（按留零钱设置）")
    p_dep.set_defaults(func=cmd_deposit)

    p_water = sub.add_parser("water", help="只去水楼回一帖")
    p_water.add_argument("--force", action="store_true", help="无视每日上限和间隔")
    p_water.set_defaults(func=cmd_water)

    p_on = sub.add_parser("online", help="在线挂机：看状态 / 立刻发一次心跳")
    p_on.add_argument("--beat", action="store_true", help="立刻发一次在线心跳")
    p_on.set_defaults(func=cmd_online)

    p_st = sub.add_parser("status", help="打印账户概览")
    p_st.set_defaults(func=cmd_status)

    p_hist = sub.add_parser("history", help="查看最近执行与手动操作记录")
    p_hist.add_argument("limit", nargs="?", type=int, default=15, help="显示最近多少条（默认 15，最多 200）")
    p_hist.add_argument("--json", action="store_true", help="输出原始 JSON")
    p_hist.set_defaults(func=cmd_history)

    p_ck = sub.add_parser("cookie", help="更新或检查登录 Cookie")
    p_ck.add_argument("--check", action="store_true", help="检查当前 config.json 里的 Cookie 是否有效")
    p_ck.add_argument("raw", nargs="*", help='例如 "xf_user=...; xf_session=...; sl-session=..."')
    p_ck.set_defaults(func=cmd_cookie)

    p_up = sub.add_parser("update", help="更新到 GitHub 最新 Release")
    p_up.add_argument("--check", action="store_true", help="只检查有没有新版本，不下载")
    p_up.add_argument("--force", action="store_true", help="即使版本号相同也重新下载")
    p_up.set_defaults(func=cmd_update)

    p_as = sub.add_parser("autostart", help="配置开机自启（Termux:Boot / systemd / launchd / Windows 任务计划）")
    p_as.add_argument("action", nargs="?", default="status", choices=["enable", "disable", "status"])
    p_as.set_defaults(func=cmd_autostart)

    p_dm = sub.add_parser("daemon", help="全自动守护进程")
    p_dm.add_argument("action", nargs="?", default="status",
                      choices=["start", "stop", "status", "run", "log"])
    p_dm.set_defaults(func=cmd_daemon)

    p_doc = sub.add_parser("doctor", help="环境自检")
    p_doc.add_argument("--online", action="store_true",
                       help="额外发一次只读首页请求，检查 Cookie 与 WAF 状态")
    p_doc.set_defaults(func=cmd_doctor)

    p_wd = sub.add_parser("withdraw", help="从银行取款回钱包（--yes 才提交）")
    p_wd.add_argument("amount", nargs="?", type=float, help="取多少金粒（整数）")
    p_wd.add_argument("--all", action="store_true", help="把银行存款取整全部取出")
    p_wd.add_argument("--dry-run", action="store_true", help="只检查金额，不提交")
    p_wd.add_argument("--yes", action="store_true", help="确认提交取款")
    p_wd.set_defaults(func=cmd_withdraw)

    p_ld = sub.add_parser("ledger", help="金粒账本：收支统计 / 资源销售 / 导出 CSV")
    p_ld.add_argument("--pages", type=int, default=None, help="最多翻几页流水（默认按配置）")
    p_ld.add_argument("--csv", action="store_true", help="导出 CSV")
    p_ld.add_argument("--out", default=None, help="CSV 输出路径（默认 exports/ 自动命名）")
    p_ld.add_argument("--json", action="store_true", help="输出 JSON")
    p_ld.set_defaults(func=cmd_ledger)

    p_rk = sub.add_parser("rank", help="看排行榜 / 查自己的排名")
    p_rk.add_argument("--key", default=None, help="榜单 key，如 brcb（金粒榜）")
    p_rk.add_argument("--me", action="store_true", help="查我在这张榜的排名（不写 --key 用金粒榜）")
    p_rk.add_argument("--json", action="store_true", help="输出 JSON")
    p_rk.set_defaults(func=cmd_rank)

    p_vp = sub.add_parser("vip", help="VIP 状态、自动续费开关、手动续费")
    p_vp.add_argument("--auto", choices=["on", "off"], default=None, help="开启/关闭自动续费并保存")
    p_vp.add_argument("--plan", default=None, help="续费指定套餐（套餐名或升级 ID；默认当前/最便宜可用套餐）")
    p_vp.add_argument("--renew", action="store_true", help="立刻尝试续费（要 --yes 或 --dry-run）")
    p_vp.add_argument("--force", action="store_true", help="忽略剩余天数阈值（仍需页面有购买入口）")
    p_vp.add_argument("--dry-run", action="store_true", help="只检查购买入口，不提交")
    p_vp.add_argument("--yes", action="store_true", help="确认花金粒续费")
    p_vp.add_argument("--json", action="store_true", help="输出 JSON")
    p_vp.set_defaults(func=cmd_vip)

    p_sh = sub.add_parser("shop", help="工具商店：list / inventory / cart / buy <id> / clear")
    p_sh.add_argument("action", nargs="?", default="list",
                      choices=["list", "inventory", "cart", "buy", "clear"])
    p_sh.add_argument("item_id", nargs="?", type=int, help="buy 时的商品 ID")
    p_sh.add_argument("--quantity", type=int, default=1, help="buy 时买几个（默认 1）")
    p_sh.add_argument("--yes", action="store_true", help="确认购买（会花货币）")
    p_sh.add_argument("--json", action="store_true", help="输出 JSON")
    p_sh.set_defaults(func=cmd_shop)

    p_tr = sub.add_parser("transfer", help="给站内用户转金粒（--yes 才提交）")
    p_tr.add_argument("user", help="收款用户名")
    p_tr.add_argument("amount", type=float, help="金额（金粒）")
    p_tr.add_argument("--message", default=None, help="附言")
    p_tr.add_argument("--yes", action="store_true", help="确认转账")
    p_tr.add_argument("--json", action="store_true", help="输出 JSON")
    p_tr.set_defaults(func=cmd_transfer)

    p_cm = sub.add_parser("community", help="提醒 / 私信 / 我的资源")
    p_cm.add_argument("--json", action="store_true", help="输出 JSON")
    p_cm.set_defaults(func=cmd_community)

    p_rp = sub.add_parser("report", help="最近 N 天收支 / 执行周报")
    p_rp.add_argument("--days", type=int, default=7, help="统计最近多少天（默认 7）")
    p_rp.add_argument("--offline", action="store_true", help="只看本地历史，不联网")
    p_rp.add_argument("--save", action="store_true", help="同时保存成文本文件（exports/）")
    p_rp.add_argument("--json", action="store_true", help="输出 JSON")
    p_rp.set_defaults(func=cmd_report)

    p_cfg = sub.add_parser("config", help="查看或修改生效配置（config --set 键=值）")
    p_cfg.add_argument("--json", action="store_true", help="输出 JSON（Cookie 已脱敏）")
    p_cfg.add_argument("--set", action="append", default=None, metavar="KEY=VALUE",
                       help="修改一项配置并保存，可重复；如 --set vip.auto_renew=true")
    p_cfg.set_defaults(func=cmd_config)

    args = parser.parse_args()

    if args.cmd is None:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            say("交互面板要在真正的终端里跑（Termux / 电脑终端）。")
            say("当前没有交互终端（如 Pydroid 3、管道、计划任务），可以改用一次性命令：")
            say("  python3 minebbs_auto.py doctor   环境自检")
            say("  python3 minebbs_auto.py run      跑一轮每日流程")
            say("  python3 minebbs_auto.py status   账户概览")
            say("  python3 minebbs_auto.py cookie --check   检查 Cookie 是否有效")
            say("  python3 minebbs_auto.py update   更新到最新版")
            return 1
        try:
            App().loop()
        except KeyboardInterrupt:
            say("\n  已退出")
        return 0

    return args.func(args) or 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)