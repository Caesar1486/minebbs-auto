class App:
    """交互面板：主菜单、账户中心与各子页面的状态容器和事件循环。

    职责划分：
        bootstrap()        首次连接：拉首页 / 银行 / 资料 / VIP，执行启动自动任务；
        refresh_quietly()  空闲时的静默刷新，失败只更新 self.err，不清屏；
        draw()             主菜单整帧绘制，按终端行数在完整双卡与紧凑卡间切换；
        action_*()         9 个菜单项对应的交互流程；
        action_overview()  6 分页账户中心（总览 / 账本 / VIP / 社区 / 排行 / 商店）；
        loop()             读键、切换菜单、触发动作与定时刷新。
    状态字段：
        cfg / state        当前配置与运行状态；
        client             已连接的 MineBBS 会话；
        snap / bank        首页快照与银行页解析结果；
        profile / vip      个人主页资料与 VIP 解析结果；
        community          社区动态缓存（按需懒加载）；
        err                连接错误类别（no_cookie / waf / login / error:...）；
        notice             启动自动任务留下的提示文本；
        last_live          最近一次成功拉取数据的时刻，用于静默刷新计时。
    说明：
        面板内所有写操作在提交前都有确认步骤；读取型页面缓存到切换或刷新为止，
        每次修改配置后由对应 action 重新读取，避免使用过期配置。
    """

    def __init__(self):
        """加载配置和状态；client / snap / bank / profile / vip / err 等连上后再填。"""
        self.cfg = load_config()
        self.state = load_state()
        self.client = None
        self.snap = None
        self.bank = None
        self.profile = {}
        self.vip = None               # parse_vip() 的结果（账户中心 / VIP 页共用）
        self.community = None         # 提醒 / 私信 / 我的资源（社区页懒加载）
        self.last_live = 0.0
        self.err = None
        self.notice = ""              # 启动时自动任务留下的提示（如 VIP 自动续费成功）
        self._vip_auto_done = False   # 本次运行是否已经检查过启动自动续费

    # ---- 初始连接 -------------------------------------------------------
    def _apply_bank_result(self, bk):
        """把 do_deposit 的结果同步到面板缓存（钱包、存款、利率）。"""
        if not isinstance(bk, dict):
            return
        if isinstance(self.snap, dict) and bk.get("wallet_after") is not None:
            self.snap["wallet"] = bk["wallet_after"]
        b = dict(self.bank or {}) if isinstance(self.bank, dict) else {}
        if bk.get("deposit_after") is not None:
            b["deposit"] = bk["deposit_after"]
        if bk.get("wallet_after") is not None:
            b["wallet"] = bk["wallet_after"]
        if bk.get("rate") is not None:
            b["rate"] = bk["rate"]
        self.bank = b

    def _auto_sweep_bank(self):
        """面板加载 / 静默刷新时一并把钱包闲钱存银行（开启 auto_deposit 且金额达到 1 金粒才执行）。"""
        bkcfg = self.cfg.get("bank") or {}
        if not bkcfg.get("auto_deposit", True):
            return None
        wallet = (self.bank or {}).get("wallet") if isinstance(self.bank, dict) else None
        if wallet is None and isinstance(self.snap, dict):
            wallet = self.snap.get("wallet")
        reserve = float(bkcfg.get("deposit_reserve", 0) or 0)
        if not isinstance(wallet, (int, float)) or wallet - reserve < 1:
            return None
        bk = do_deposit(self.client, self.cfg)
        self._apply_bank_result(bk)
        try:
            self.client.sync_cookies()
        except Exception:
            pass
        return bk

    def _fetch_vip(self):
        """读一次 VIP 状态到 self.vip；WAF 上抛，其他失败保留旧值。"""
        vc = self.cfg.get("vip") or {}
        try:
            st, html = self.client.get(str(vc.get("upgrades_path") or "/account/upgrades"))
            if is_waf(st, html):
                raise WafBlocked()
            if st == 200:
                self.vip = parse_vip(html)
        except WafBlocked:
            raise
        except Exception:
            pass
        return self.vip

    def _auto_vip_on_start(self, wallet=None):
        """「开始的时候」检查一次 VIP 自动续费：只当天一次、默认关闭、余额不够不动。

        bootstrap 会调用；返回 maybe_auto_renew_vip 的结果（没开 / 已检查过返回 None）。
        """
        if getattr(self, "_vip_auto_done", False):
            return None
        self._vip_auto_done = True
        vc = self.cfg.get("vip") or {}
        if not vc.get("auto_renew", False):
            return None
        self.state = load_state()
        vr = None
        try:
            vr = maybe_auto_renew_vip(self.client, self.cfg, self.state, wallet=wallet, on_msg=None)
            if vr.get("renewed"):
                self.notice = "VIP 自动续费成功：" + str(vr.get("reason") or "")
            elif vr.get("reason") and not vr.get("skipped"):
                self.notice = "VIP 自动续费未完成：" + str(vr.get("reason") or "")
            save_state(self.state)
        except WafBlocked:
            raise
        except Exception:
            pass
        return vr

    def _reload_after_vip(self):
        """VIP 续费成功后同步首页 / 银行缓存，让面板余额立刻更新。"""
        html, snap = fetch_home(self.client)
        self.snap = snap
        st, bh = self.client.get(bank_page_path(self.cfg))
        if st == 200 and not is_waf(st, bh):
            self.bank = parse_bank(bh)

    def bootstrap(self):
        """连一次 MineBBS：首页 → 银行 → 启动自动任务（VIP 续费）→ 存闲钱 → VIP 状态 → 资料。"""
        screen_clear()
        say()
        say("  " + gradient("✦ MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
        say()
        if not self.cfg.get("cookies"):
            self.err = "no_cookie"
            return
        try:
            self.client = MineBBS(self.cfg)
            self.state = load_state()
            html, snap = spin("正在连接 MineBBS …", lambda: fetch_home(self.client))
            self.snap = snap
            self.err = None
            bank_ok = False
            try:
                st, bh = self.client.get(bank_page_path(self.cfg))
                if not is_waf(st, bh) and st == 200:
                    self.bank = parse_bank(bh)
                    bank_ok = True
            except WafBlocked:
                raise
            except Exception:
                pass
            # 启动时的自动续费要先于「闲钱存银行」：不然钱包被清空就不够续费了
            wallet_now = (self.bank or {}).get("wallet") if bank_ok else snap.get("wallet")
            try:
                vr = self._auto_vip_on_start(wallet=wallet_now if wallet_now is not None else snap.get("wallet"))
                if vr and vr.get("renewed"):
                    self._reload_after_vip()
                    bank_ok = True
            except WafBlocked:
                raise
            except Exception:
                pass
            if bank_ok:
                try:
                    self._auto_sweep_bank()
                except WafBlocked:
                    raise
                except Exception:
                    pass
            try:
                self._fetch_vip()
            except WafBlocked:
                raise
            except Exception:
                pass
            self.profile = fetch_profile(self.client, self.cfg)
            self.client.sync_cookies()
            self.state = load_state()
            self.last_live = time.time()
        except WafBlocked:
            self.err = "waf"
        except NotLoggedIn:
            self.err = "login"
        except Exception as e:  # noqa
            self.err = f"error: {e}"

    def refresh_quietly(self):
        """主菜单空闲时的静默刷新：重新拉首页 / 银行 / 个人资料 / VIP，失败只记原因不清屏。"""
        if not self.cfg.get("cookies"):
            return
        try:
            self.client = MineBBS(self.cfg)
            html, snap = fetch_home(self.client)
            self.snap = snap
            self.err = None
            try:
                st, bh = self.client.get(bank_page_path(self.cfg))
                if st == 200 and not is_waf(st, bh):
                    self.bank = parse_bank(bh)
                    self._auto_sweep_bank()
            except WafBlocked:
                raise
            except Exception:
                pass
            try:
                self._fetch_vip()
            except WafBlocked:
                raise
            except Exception:
                pass
            self.profile = fetch_profile(self.client, self.cfg)
            self.client.sync_cookies()
            self.state = load_state()
        except WafBlocked:
            self.err = "waf"
        except NotLoggedIn:
            self.err = "login"
        except Exception as e:  # noqa
            self.err = f"error: {e}"
        self.last_live = time.time()

    # ---- 画面 -----------------------------------------------------------
    def _status_box(self, W, compact=False):
        """主菜单上方的状态卡：账户资产 + 签到 + 在线 + 守护。

        compact=True 时压成一张不到 8 行的小卡，给行数较少的手机终端用。
        """
        if self.err == "no_cookie":
            return hbox("还没配置 Cookie", [
                "先去 www.minebbs.com 登录，把整串 cookie 贴进来：",
                "命令行也可以：",
                "  " + fg("python3 minebbs_auto.py cookie \"...\"", MINT),
                "或者直接在面板里选「更新 Cookie」。",
            ], W)
        if self.err == "waf":
            return hbox("被安全盾拦了一下", [
                "雷池 WAF 的 JS 验证过期了（cookie 里的 sl_*）。",
                "浏览器打开一次 www.minebbs.com 过验证，",
                "再选「更新 Cookie」把新 cookie 贴进来。",
            ], W)
        if self.err == "login":
            return hbox("登录态失效了", [
                "cookie 被踢了 / 过期了。",
                "选「更新 Cookie」重新贴一串。",
            ], W)
        if self.err and self.err.startswith("error"):
            return hbox("出错了", [self.err[:50]], W)
        if not self.snap:
            return ""
        s = self.snap
        b = self.bank or {}
        p = self.profile or {}
        maxw = max(10, W - 4)

        def cut(text, n=None):
            """按状态卡可用宽度截断文本；n 指定时使用 n 列。"""
            return clip(str(text), n or maxw)

        def row(left, right, color=MINT):
            """拼一行「标签 · 值」，标签限宽 12 列，右侧按剩余列宽截断。"""
            l = clip(str(left), 12)
            return fg(l, color) + " · " + cut(right, max(4, maxw - dw(l) - 3))

        if compact:
            uid = cookie_uid(self.cfg)
            name = clip(s.get("username") or "已登录", 12)
            right = ("UID %d" % uid) + " · " + ("✓ 今日已签" if s.get("signed") else "○ 今日未签") if uid else (
                "✓ 今日已签" if s.get("signed") else "○ 今日未签")
            cl = [fg(name, MINT) + " · " + cut(right, max(4, maxw - dw(name) - 3))]
            wallet = s.get("wallet")
            deposit = b.get("deposit")
            if deposit is not None:
                cl.append(row("资产", f"钱包 {fmt_money(wallet)} · 银行 {fmt_money(deposit)}", GOLD))
                total = fmt_money(float(wallet) + float(deposit)) if isinstance(wallet, (int, float)) else "—"
                rate = b.get("rate") or 0
                if rate:
                    cl.append(row("利息", f"总资产 {total} · +{float(deposit) * float(rate) / 100:.2f}/天", GOLD))
                else:
                    cl.append(row("总资产", f"{total} 金粒", GOLD))
            else:
                cl.append(row("钱包", f"{fmt_money(wallet)} 金粒", GOLD))
            bits = []
            if p.get("online"):
                bits.append("在线 " + re.sub(r"\s+", "", str(p["online"])))
            if s.get("sign_count") is not None:
                bits.append("已签 " + str(s["sign_count"]) + " 次")
            unread = []
            if s.get("alerts_unread"):
                unread.append("提醒%d" % s["alerts_unread"])
            if s.get("pm_unread"):
                unread.append("私信%d" % s["pm_unread"])
            if unread:
                bits.append(" ".join(unread))
            if bits:
                cl.append(row("资料", " · ".join(bits), MINT))
            ds = daemon_status()
            on_cfg = self.cfg.get("online") or {}
            if not on_cfg.get("enabled", True):
                on_txt = "挂机未开"
            elif online_window(self.cfg)["online"]:
                on_txt = "挂机中"
            else:
                on_txt = "挂机休息"
            vip = getattr(self, "vip", None)
            vip_txt = ""
            if vip and vip.get("expires_ts") is not None:
                vip_txt = (" · VIP剩%d天" % vip.get("days_left", 0)) if vip.get("active") else " · VIP已到期"
            cl.append(row("状态", on_txt + " · " + ("守护运行中" if ds["running"] else "守护未启动") + vip_txt,
                          GREEN if ds["running"] else MINT))
            live = int((self.cfg.get("ui") or {}).get("live_refresh_seconds", 60) or 0)
            stamp = time.strftime("%H:%M:%S", time.localtime(self.last_live or time.time()))
            tail = f" · 巡检 {_fmt_clock(ds['next_scan'])}" if ds.get("next_scan") else ""
            cl.append(dim(cut(f"更新 {stamp}{tail} · " + (f"{live}s 自动" if live else "r 刷新"))))
            return hbox("今日状态", cl, W)

        uid = cookie_uid(self.cfg)
        name = s.get("username") or "已登录"
        main = [row(name, ("UID %d" % uid) if uid else "已登录", MINT)]
        wallet = s.get("wallet")
        deposit = b.get("deposit")
        if deposit is not None:
            main.append(row("钱包/银行", f"{fmt_money(wallet)} / {fmt_money(deposit)} 金粒", GOLD))
            if isinstance(wallet, (int, float)):
                main.append(row("总资产", f"{fmt_money(float(wallet) + float(deposit))} 金粒", GOLD))
            rate = b.get("rate") or 0
            if rate:
                main.append(row("每日利息", f"{rate}% · +{float(deposit) * float(rate) / 100:.2f}/天", GOLD))
        else:
            main.append(row("钱包", f"{fmt_money(wallet)} 金粒", GOLD))
        if s.get("signed"):
            t = "✓ 今日已签到"
            if s.get("signed_count"):
                t += f" · {s['signed_count']} 人已签"
            main.append(fg(cut("签到 · " + t), GREEN))
        else:
            main.append(fg(cut("签到 · ○ 今日未签"), GOLD))
        if s.get("sign_count") is not None:
            main.append(row("本月", f"{s['sign_count']} 次 · 奖励 {fmt_money(s.get('month_reward'))} 金粒", GOLD))
        # 钻石 / 紫水晶（首页货币菜单优先，读不到用个人主页字段兜底）
        dia = s.get("diamonds")
        cry = s.get("crystals")
        if dia is None and p.get("diamonds"):
            dia = p.get("diamonds")
        if cry is None and p.get("crystals"):
            cry = p.get("crystals")
        if dia is not None or cry is not None:
            others = "钻石 %s · 紫水晶 %s" % (
                fmt_money(dia) if isinstance(dia, (int, float)) else (dia or "—"),
                fmt_money(cry) if isinstance(cry, (int, float)) else (cry or "—"))
            main.append(row("其他货币", others, BLUE))
        vip = getattr(self, "vip", None)
        if vip:
            if vip.get("active"):
                vtxt = "● 有效"
                if vip.get("days_left") is not None:
                    vtxt += " · 剩 %d 天" % vip["days_left"]
                if vip.get("expires_text"):
                    vtxt += " · 至 " + short_time(vip["expires_text"])
            elif vip.get("expires_ts"):
                vtxt = "○ 已到期 · " + short_time(vip.get("expires_text") or "")
            else:
                vtxt = "○ 未开通"
            rem = vip_reminder(vip, self.cfg)
            if rem and vip.get("active"):
                main.append(row("VIP", vtxt, GOLD))
                main.append(fg(cut("        " + rem), AMBER))
            else:
                main.append(row("VIP", vtxt, GREEN if vip.get("active") else DIMC))
        unread = []
        if s.get("alerts_unread") is not None:
            unread.append("提醒 %d" % s["alerts_unread"])
        if s.get("pm_unread") is not None:
            unread.append("私信 %d" % s["pm_unread"])
        if unread:
            hot = bool(s.get("alerts_unread") or s.get("pm_unread"))
            main.append(row("未读", " · ".join(unread), GOLD if hot else DIMC))
        if getattr(self, "notice", ""):
            main.append(fg(cut("提示 · " + self.notice), GREEN))
        if p.get("online"):
            main.append(row("资料", "在线 " + re.sub(r"\s+", "", str(p["online"])), MINT))
        community = []
        if p.get("messages"):
            community.append("发帖 " + p["messages"])
        if p.get("resources"):
            community.append("资源 " + p["resources"])
        if p.get("likes"):
            community.append("获赞 " + p["likes"])
        if community:
            main.append(row("社区", " · ".join(community), MINT))

        auto = []
        ds = daemon_status()
        on_cfg = self.cfg.get("online") or {}
        if not on_cfg.get("enabled", True):
            auto.append(dim(cut("在线 · ○ 未开启（菜单 06 开启）")))
        elif online_window(self.cfg)["online"]:
            nxt = self.state.get("online_next")
            auto.append(fg(cut("在线 · ● 挂机中" + (f" · 下次 {_fmt_clock(nxt)}" if nxt else "")), GREEN))
        else:
            win = online_window(self.cfg)
            auto.append(dim(cut("在线 · ◌ 休息中 · " + _fmt_clock(win.get("next_online")) + " 再上")))
        if ds["running"]:
            auto.append(fg(cut("守护 · ● 运行中 · 下次 " + fmt_ts(ds.get("next_daily"))), GREEN))
        else:
            auto.append(dim(cut("守护 · ○ 未启动（菜单 05 开启）")))
        if ds.get("next_scan"):
            auto.append(dim(cut("巡检 · 下次 " + fmt_ts(ds.get("next_scan")))))
        live = int((self.cfg.get("ui") or {}).get("live_refresh_seconds", 60) or 0)
        stamp = time.strftime("%H:%M:%S", time.localtime(self.last_live or time.time()))
        auto.append(dim(cut(f"更新 {stamp} · " + (f"每 {live}s 自动刷新" if live > 0 else "r 手动刷新"))))
        return hbox("账户", main, W) + "\n\n" + hbox("自动运行", auto, W)

    def draw(self, idx):
        """画主菜单一帧：整帧一次写出；完整版装不下终端时自动换紧凑卡片。"""
        cols = term_cols()
        W = ui_width()
        rows = term_rows()

        def build(compact):
            """组装主菜单帧文本；compact 为紧凑单卡，极矮终端再去掉空行。"""
            tight = compact and rows < 23
            out = []
            if not compact:
                out.append("")
            out.append("  " + gradient("✦ MineBBS 金粒管家", GOLD, MINT) + dim(f"  v{VERSION}"))
            if not compact:
                out.append("  " + dim("签到 · 红包 · 银行 · 水楼 —— 金粒自己会长大"))
            if not tight:
                out.append("")
            box = self._status_box(W, compact=compact)
            if box:
                out.append(box)
            if not tight:
                out.append("")
            gap_base = max(dw(m[0]) for m in MENU) + 2
            for i, (label, desc) in enumerate(MENU):
                gap = " " * max(2, gap_base - dw(label))
                content = f" {i + 1:02d}  {label}{gap}{desc}"
                if i == idx:
                    out.append("  " + style(pad(content, W - 4), FG_SEL, BG_SEL, b=True))
                else:
                    out.append("  " + dim(f" {i + 1:02d}  ") + label + gap + dim(desc))
            if not compact:
                out.append("")
                h = load_history(1)
                if h:
                    last = h[-1]
                    bits = []
                    if last.get("signed"):
                        reward = float((self.cfg.get("signin") or {}).get("reward", 50) or 0)
                        bits.append(f"签到+{reward:g}")
                    if last.get("red_earned"):
                        bits.append(f"红包+{last['red_earned']:.2f}")
                    if last.get("deposited"):
                        bits.append(f"存{last['deposited']:.0f}")
                    if bits:
                        out.append("  " + dim("上次 " + str(last.get("date", "")) + "  " + " · ".join(bits)))
            hint = "↑↓ / 1-9 · Enter 确认 · r 刷新 · q 退出"
            if dw(hint) > cols - 2:
                hint = "↑↓/1-9 · Enter · r 刷新 · q 退出"
            if dw(hint) > cols - 2:
                hint = "↑↓ 选 · Enter · q 退出"
            out.append("  " + dim(clip(hint, max(8, cols - 2))))
            return out

        def height(lines):
            """统计帧内所有字符串按换行拆分后的总行数。"""
            return sum(len(str(x).splitlines()) for x in lines)

        compact = rows < 38
        out = build(compact)
        if not compact and height(out) > rows:
            out = build(True)
        draw_frame(out)

    # ---- 动作：一键执行 --------------------------------------------------
    def action_run_all(self):
        """菜单 01：签到 → 红包巡检 → 水楼回帖 → 存银行，逐步出动画和回执。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 一键执行", GOLD, MINT) + dim("   签到 → 红包 → 水楼 → 存银行"))
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "回主菜单选「更新 Cookie」")
            self._pause()
            return
        sign_reward = float((self.cfg.get("signin") or {}).get("reward", 50) or 0)
        rep = {"signed": False, "sign_earned": 0.0, "red_earned": 0.0, "red_claimed": [],
               "red_timed_out": False, "red_elapsed": 0.0,
               "deposited": 0.0, "deposit_after": None, "rate": None, "water": None}
        try:
            html, snap = spin("① 校验登录态 …", lambda: fetch_home(self.client))
            self.snap = snap
            step_ok("① 登录态有效", snap.get("username") or "")
            # 开头先处理花钱的自动任务（默认关）：VIP 自动续费、自动转账。
            try:
                vr = self._auto_vip_on_start(wallet=snap.get("wallet"))
                if vr and vr.get("renewed"):
                    step_ok("VIP 自动续费成功", str(vr.get("reason") or "")[:28])
                    self._reload_after_vip()
                    html, snap = fetch_home(self.client)
                    self.snap = snap
                elif vr and vr.get("reason") and not vr.get("skipped"):
                    step_ok("VIP 自动续费未完成", str(vr.get("reason") or "")[:28])
            except WafBlocked:
                raise
            except Exception:
                pass
            if (self.cfg.get("transfer") or {}).get("auto_enabled", False):
                try:
                    tr = spin("自动转账 …", lambda: maybe_auto_transfer(
                        self.client, self.cfg, self.state, wallet=self.snap.get("wallet")))
                    if tr.get("ok"):
                        step_ok("自动转账成功", "给 %s 转 %s 金粒" % (tr.get("to", ""), tr.get("amount", "")))
                        html, snap = fetch_home(self.client)
                        self.snap = snap
                    elif tr.get("reason") and "未开启" not in str(tr.get("reason")):
                        step_ok("自动转账跳过", str(tr.get("reason") or "")[:28])
                    save_state(self.state)
                except WafBlocked:
                    raise
                except Exception:
                    pass
            shop_cfg = self.cfg.get("shop") or {}
            if shop_cfg.get("enabled", False) and (shop_cfg.get("auto_bump") or shop_cfg.get("auto_highlight")):
                try:
                    sr = spin("自动顶贴 / 高亮 …", lambda: maybe_auto_shop(
                        self.client, self.cfg, self.state))
                    done = int(sr.get("bumped", 0) or 0) + int(sr.get("highlighted", 0) or 0)
                    if done:
                        step_ok("自动顶贴 / 高亮", "完成 %d 项" % done)
                        html, snap = fetch_home(self.client)
                        self.snap = snap
                    elif sr.get("reasons"):
                        step_ok("自动顶贴 / 高亮跳过", str(sr["reasons"][0] or "")[:28])
                    save_state(self.state)
                except WafBlocked:
                    raise
                except Exception:
                    pass
            if snap.get("signed"):
                step_ok("② 今日已签到", f"今日 {snap.get('signed_count') or '?'} 人已签")
            else:
                did, snap2 = spin("② 正在签到 …", lambda: do_signin(self.client, html, snap))
                self.snap = snap2
                if did:
                    step_ok("② 签到成功", f"+{sign_reward:g} 金粒 · 累计 {snap2.get('sign_count')} 次")
                    rep["signed"] = True
                    rep["sign_earned"] = sign_reward
                else:
                    step_ok("② 今日已签到")
            self.client.sync_cookies()

            if self.cfg.get("red_packet", {}).get("enabled", True):
                human_pause(0.8, 1.8)
                rr = spin(lambda: "③ 巡检红包帖 … " + scan_spin_label(self.cfg),
                          lambda: scan_red_packets(self.client, self.cfg, self.state))
                rep["red_earned"] = rr.get("earned", 0.0)
                rep["red_claimed"] = rr.get("claimed", [])
                rep["red_timed_out"] = bool(rr.get("timed_out"))
                rep["red_elapsed"] = rr.get("elapsed", 0.0)
                scan_budget = float((self.cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0)
                if rr.get("claimed"):
                    for c in rr["claimed"]:
                        step_ok("③ 领到红包", f"+{c['amount']:.2f} 金粒 · {c['title'][:16]}")
                    if rr.get("timed_out"):
                        step_ok("③ 巡检到上限", f"用时 {rr.get('elapsed', 0)} 秒，自动收工")
                elif rr.get("timed_out"):
                    step_ok("③ 红包巡检完", f"到 {scan_budget:g} 秒上限，本轮没有新红包")
                else:
                    step_ok("③ 红包巡检完", f"翻了 {rr.get('scanned', 0)} 帖，没有新的可领")

            if self.cfg.get("water_reply", {}).get("enabled", True):
                human_pause(0.8, 1.8)
                wr = spin("④ 水楼回帖 …", lambda: do_water_reply(self.client, self.cfg, self.state))
                rep["water"] = wr
                if wr.get("skipped"):
                    step_ok("④ 水楼", wr.get("reason", ""))
                elif wr.get("ok"):
                    step_ok("④ 水楼回帖", wr.get("message", "")[:16])
                else:
                    step_fail("④ 水楼回帖失败", str(wr.get("error") or "")[:20])

            if (self.cfg.get("bank") or {}).get("auto_deposit", True):
                human_pause(0.6, 1.6)
                bk = spin("⑤ 打理银行 …", lambda: do_deposit(self.client, self.cfg))
                rep["deposited"] = bk.get("deposited", 0.0)
                rep["deposit_after"] = bk.get("deposit_after")
                rep["rate"] = bk.get("rate")
                self._apply_bank_result(bk)
                if rep["deposited"] > 0:
                    step_ok("⑤ 已存银行", f"+{rep['deposited']:,.2f} → 存款 {fmt_money(rep['deposit_after'])} · 钱包 {fmt_money(bk.get('wallet_after'))}")
                else:
                    step_ok("⑤ 银行", "钱包没余额可存")

            self.client.sync_cookies()
            save_state(self.state)
            self._history(rep)
        except WafBlocked:
            step_fail("被雷池 WAF 拦了", "cookie 里的 sl_* 过期，去「更新 Cookie」")
            self.err = "waf"
            self._pause()
            return
        except NotLoggedIn:
            step_fail("登录态失效", "去「更新 Cookie」")
            self.err = "login"
            self._pause()
            return
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
            self._pause()
            return

        self._receipt(rep)
        self._pause()

    @staticmethod
    def _history(r):
        """把「一键执行」这一轮的摘要追加进 history.jsonl（失败不影响主流程）。"""
        try:
            append_history({
                "ts": int(time.time()), "date": time.strftime("%Y-%m-%d"),
                "signed": bool(r.get("signed")),
                "red_earned": r.get("red_earned", 0.0),
                "deposited": r.get("deposited", 0.0),
                "deposit_after": r.get("deposit_after"),
                "water": bool(r.get("water") and r["water"].get("ok")),
            })
        except Exception:
            pass

    @staticmethod
    def _receipt(r):
        """打印「今日汇总」盒子：汇总签到、红包、水楼与银行操作结果。"""
        lines = []
        sign_reward = float(r.get("sign_earned", 50.0) or 0)
        lines.append("每日签到  " + (fg(f"+{sign_reward:.2f} 金粒", GREEN) if r.get("signed") else dim("今日已签")))
        if r.get("red_claimed"):
            lines.append("红包      " + fg(f"+{r['red_earned']:.2f} 金粒", GREEN) + dim(f"（{len(r['red_claimed'])} 个）"))
        else:
            tail = " · 到点收工" if r.get("red_timed_out") else ""
            lines.append("红包      " + dim("没捡到" + tail))
        w = r.get("water")
        if w and w.get("ok"):
            lines.append("水楼回帖  " + fg("✓ 已发出", GREEN))
        elif w and w.get("skipped"):
            lines.append("水楼回帖  " + dim(w.get("reason", "跳过")))
        elif w:
            lines.append("水楼回帖  " + fg("✘ 没发出去", RED))
        if r.get("deposit_after") is not None:
            lines.append("存入银行  " + fg(f"+{r.get('deposited', 0):,.2f} 金粒", GOLD))
            lines.append(f"当前存款  {fmt_money(r['deposit_after'])} 金粒")
            if r.get("rate"):
                lines.append("明天利息  " + fg(f"+{r['deposit_after'] * r['rate'] / 100:.2f} 金粒", GOLD))
        say()
        say(hbox(f"今日汇总 · {time.strftime('%m 月 %d 日')}", lines))

    # ---- 动作：红包巡检 --------------------------------------------------
    def action_scan(self):
        """菜单 02：执行一轮红包巡检，展示翻帖 / 领取 / 用时回执，并同步钱包与巡检时间。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 红包巡检", GOLD, MINT) + dim("   搜帖 → 看有没有红包 → 点「开」"))
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "回主菜单选「更新 Cookie」")
            self._pause()
            return
        try:
            rr = spin(lambda: "正在翻帖子 … " + scan_spin_label(self.cfg),
                      lambda: scan_red_packets(self.client, self.cfg, self.state))
        except WafBlocked:
            self.err = "waf"
            step_fail("被 WAF 拦了", "更新 Cookie")
            self._pause()
            return
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
            self._pause()
            return
        save_state(self.state)
        if rr.get("claimed"):
            for c in rr["claimed"]:
                step_ok("领到红包", f"+{c['amount']:.2f} 金粒 · {c['title'][:18]}")
        say()
        lines = [
            f"翻帖      {rr.get('scanned', 0)} 个",
            f"领到      {len(rr.get('claimed', []))} 个 · " + fg(f"+{rr.get('earned', 0):.2f} 金粒", GREEN),
            f"用时      {rr.get('elapsed', 0)} 秒",
        ]
        if (self.cfg.get("bank") or {}).get("auto_deposit", True):
            try:
                bk = spin("闲钱存银行 …", lambda: do_deposit(self.client, self.cfg))
                self._apply_bank_result(bk)
                self.client.sync_cookies()
                if bk.get("deposited", 0) > 0:
                    lines.append("存银行    " + fg(f"+{bk['deposited']:,.2f} 金粒", GOLD)
                                 + f" · 钱包 {fmt_money(bk.get('wallet_after'))} · 存款 {fmt_money(bk.get('deposit_after'))}")
                elif bk.get("wallet_before") is not None:
                    lines.append("银行      " + dim(f"钱包 {fmt_money(bk.get('wallet_before'))} 金粒，留着当零钱"))
            except Exception as e:  # noqa
                lines.append(fg("银行      自动存没成：" + str(e)[:24], RED))
        if rr.get("timed_out"):
            budget = float((self.cfg.get("red_packet") or {}).get("scan_timeout_seconds", 60) or 0)
            lines.append(fg(f"到上限    {budget:g} 秒，自动收工", GOLD))
            if not rr.get("claimed"):
                lines.append("结果      本轮没有红包")
        else:
            lines.append("上限      " + dim(f"{float((self.cfg.get('red_packet') or {}).get('scan_timeout_seconds', 60) or 0):g} 秒"))
        say(hbox("这一轮", lines))
        self._pause()

    # ---- 动作：水楼回帖 --------------------------------------------------
    def action_water(self):
        """菜单 03：向官方水楼提交一条回帖，输出成功、跳过或失败原因。"""
        screen_clear()
        say()
        say("  " + gradient("✦ 水楼回帖", GOLD, MINT))
        say()
        say(hbox("说明", [
            "官方水楼，版规允许灌水的地方。",
            "一天最多一帖，随机挑一句日常话。",
            "提交前按页面读取时间与打字延迟执行。",
        ]))
        say()
        say("  现在回一帖？  Enter 确认 / q 取消")
        try:
            k = read_key()
        except KeyboardInterrupt:
            return
        if k not in ("enter", "\r", "\n"):
            return
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "")
            self._pause()
            return
        try:
            wr = spin("正在水楼打字 …", lambda: do_water_reply(self.client, self.cfg, self.state))
            save_state(self.state)
            if wr.get("skipped"):
                step_ok("水楼", wr.get("reason", ""))
            elif wr.get("ok"):
                step_ok("回帖成功", "「" + wr.get("message", "")[:16] + "」")
            else:
                step_fail("没发出去", str(wr.get("error") or "")[:30])
        except WafBlocked:
            self.err = "waf"
            step_fail("被 WAF 拦了", "更新 Cookie")
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
        self._pause()

    # ---- 动作：账户概览 --------------------------------------------------
    def action_overview(self):
        """菜单 04：账户中心（6 个分页的完整动态看板）。

        分页：1 总览 / 2 账本 / 3 VIP / 4 社区 / 5 排行 / 6 商店。
        键位：← → / h l / Tab / PgUp PgDn / Home End 切页，其他分页也可用
             1-6 切页；↑ ↓ 选择条目并自动滚动（排行页滑动查看当前榜完整
             排名，VIP 多套餐页换套餐）；r 刷新当前页；m 在排行页查询我的
             排名；排行页数字 1-9 进入选榜待选，回车按缓存换榜并加载该榜
             完整排名，无待选时回车返回主菜单；
             总览页 d 立刻存银行、w 从银行取款；
             账本页 c 导出 CSV；VIP 页 v 开关自动续费、n 立刻尝试续费；
             商店页 b 买商品（必须二次确认）；q / Esc 返回主菜单。
        总览页按 ui.live_refresh_seconds 自动刷新，其他分页按需拉取并缓存。
        整个交互期间保持终端 raw 模式，刷新或等待网络时按键不会被回显。
        """
        with raw_terminal():
            return self._action_overview()

    def _action_overview(self):
        """账户中心实现；终端 raw 模式由 action_overview() 进入并在退出时恢复。"""
        screen_clear()
        say()
        if self.err:
            step_fail("先解决登录 / Cookie 问题", "")
            self._pause()
            return
        W = ui_width()
        cols = term_cols()
        maxw = max(10, W - 4)
        ui_cfg = self.cfg.get("ui") or {}
        live_n = max(0, int(ui_cfg.get("live_refresh_seconds", 60) or 0))
        rank_keys = list((self.cfg.get("community") or {}).get("rank_keys") or ["brcb"])
        if not rank_keys:
            rank_keys = ["brcb"]
        TABS = [("overview", "总览"), ("ledger", "账本"), ("vip", "VIP"),
                ("community", "社区"), ("rank", "排行"), ("shop", "商店")]
        meta = {
            "tab": "overview", "loaded": set(), "err": "", "note": "",
            "tx": [], "rows": [], "ledger": None, "export_path": "",
            "rank": None, "rank_key": rank_keys[0], "shop": None, "inventory": None,
            "cart": None, "last_fetch": 0.0, "comm": None, "vip_plan": "",
            "shop_page": 0, "shop_detail": None,
            "scroll": {}, "cursor": {}, "sel_count": 0, "sel_lines": [],
            "rank_boards": None, "rank_cache": {}, "rank_pick": None,
            "rank_rows": {}, "rank_pos": 0,
        }

        # ---- 各分页的数据加载（不发动画，safe_load 负责包 try / spin） ----
        def _load_overview():
            """总览：首页 + 银行（自动结算闲钱）+ VIP + 资料 + 最近流水。

            主面板刚在 live_refresh_seconds 内拉过数据时，直接复用
            self.snap / self.bank / self.vip / self.profile，只补一次流水请求；
            进入账户中心或自动刷新间隔已到时才重新拉首页、银行、VIP 与资料。
            在分页按 r 或主循环按 r 会清空 self.last_live 强制全量刷新。
            """
            cli = self.client
            live_sec = max(0, int(ui_cfg.get("live_refresh_seconds", 60) or 0))
            age = time.time() - (self.last_live or 0)
            reuse = (bool(self.last_live) and live_sec > 0 and age < live_sec
                     and bool(self.snap)
                     and isinstance(self.bank, dict)
                     and self.bank.get("deposit") is not None
                     and isinstance(self.profile, dict))
            if not reuse:
                html, snap = fetch_home(cli)
                self.snap = snap
                try:
                    st, bh = cli.get(bank_page_path(self.cfg))
                    if st == 200 and not is_waf(st, bh):
                        nb = parse_bank(bh)
                        if nb.get("deposit") is not None:
                            self.bank = nb
                except WafBlocked:
                    raise
                except Exception:
                    pass
                try:
                    self._auto_sweep_bank()
                except WafBlocked:
                    raise
                except Exception:
                    pass
                try:
                    self._fetch_vip()
                except WafBlocked:
                    raise
                except Exception:
                    pass
                self.profile = fetch_profile(cli, self.cfg)
            try:
                meta["tx"] = get_transactions(cli, self.cfg)
            except WafBlocked:
                raise
            except Exception:
                meta["tx"] = []
            try:
                cli.sync_cookies()
            except Exception:
                pass
            self.last_live = time.time()

        def _load_ledger():
            """账本：翻 ledger.max_pages 页流水并汇总。"""
            rows = fetch_transactions(self.client, self.cfg)
            meta["rows"] = rows
            meta["ledger"] = summarize_ledger(rows, self.cfg)

        def _load_vip():
            """请求兑换页并刷新 self.vip；解析结果写入 meta 供 VIP 分页使用。"""
            vc = self.cfg.get("vip") or {}
            st, html = self.client.get(str(vc.get("upgrades_path") or "/account/upgrades"))
            if is_waf(st, html):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("兑换 VIP 页面返回 HTTP %s" % st)
            self.vip = parse_vip(html)

        def _load_community():
            """社区：提醒、私信、我的资源（一次三页，各自容错）。"""
            meta["comm"] = fetch_community(self.client, self.cfg)
            self.community = meta["comm"]

        def _load_rank_rows(key):
            """读取指定榜单的完整成员列表并写入 meta["rank_rows"]，返回该条缓存。

            每个榜单只请求一次 /members/?key=xxx；失败（非 WAF）时回退到
            榜单首页块的前 5 名，保证排行页仍能画出已有数据。结果含
            {"rows","has_next","pages_checked","error"}，rows 每项带 rank。
            """
            cache = meta.setdefault("rank_rows", {})
            if key in cache:
                return cache[key]
            boards = meta.get("rank_boards") or {}
            top = (boards.get(key) or {}).get("top") or []
            fallback = []
            for i, it in enumerate(top):
                fallback.append({"rank": int(it.get("rank") or i + 1), "uid": it.get("uid"),
                                 "name": it.get("name") or "—", "value": it.get("value") or ""})
            entry = {"rows": fallback, "has_next": False, "pages_checked": 0, "error": ""}
            try:
                data = fetch_rank_rows(self.client, self.cfg, key)
                if data.get("rows"):
                    entry.update(data)
            except WafBlocked:
                raise
            except Exception as e:  # noqa
                entry["error"] = str(e)[:60]
            cache[key] = entry
            return entry

        def _load_rank():
            """排行榜：首次拉榜单首页 + 当前榜完整成员列表，换榜读缓存。

            榜单首页块缓存在 meta["rank_boards"]，各榜完整排名缓存在
            meta["rank_rows"]（每榜首次进入多拉 1 次 /members/?key=xxx，之后
            切回不重复请求）。若当前账号出现在完整列表里，直接写入名次缓存；
            否则按 m 才顺序翻最多 community.rank_max_pages 页查排名。
            """
            uid = cookie_uid(self.cfg)
            key = meta["rank_key"]
            res = fetch_leaderboard(
                self.client, self.cfg, rank_key=key, uid=uid,
                boards=meta.get("rank_boards"), search_rank=False)
            meta["rank_boards"] = res.get("boards") or {}
            res["rank_key"] = key
            cache = meta.setdefault("rank_cache", {})
            cached = cache.get(key) or {}
            if cached.get("searched"):
                # 已手动查过：无论找到名次还是确认没进前 N 页，都沿用结果。
                res["my_rank"] = cached.get("my_rank")
                res["pages_checked"] = cached.get("pages_checked", 0)
                if res.get("my_rank"):
                    res["reason"] = ""
                else:
                    res["reason"] = cached.get("reason") or (
                        "翻了 %s 页没找到，可能未进前 N 名" % res.get("pages_checked", 0))
            elif res.get("my_rank"):
                cache[key] = {"searched": True, "my_rank": res["my_rank"],
                              "pages_checked": 0, "reason": ""}
            else:
                res["reason"] = "未进前 5（按 m 查我的排名）"
            rows_entry = _load_rank_rows(key)
            rows = rows_entry.get("rows") or []
            if uid and not res.get("my_rank"):
                for row in rows:
                    if int(row.get("uid") or 0) == int(uid):
                        res["my_rank"] = {"rank": int(row.get("rank") or 0),
                                          "name": row.get("name") or "",
                                          "value": row.get("value") or "",
                                          "key": key,
                                          "title": (meta.get("rank_boards", {}).get(key) or {}).get("title", key)}
                        res["reason"] = ""
                        cache[key] = {"searched": True, "my_rank": res["my_rank"],
                                      "pages_checked": 1, "reason": ""}
                        break
            try:
                pos = int(meta.get("rank_pos") or 0)
            except (TypeError, ValueError):
                pos = 0
            meta["rank_pos"] = max(0, min(pos, len(rows) - 1)) if rows else 0
            meta["rank"] = res

        def _load_shop():
            """商店分页数据：在售商品 + 背包 + 付款台购物车。

            商品列表是必需数据，失败直接向上抛；背包和付款台是附加信息，
            单项失败时保留空值 / None，不影响商店页其余内容显示。
            重新拉取商店数据时清掉已打开的商品详情，避免展示过期价格或库存。
            """
            st, html = self.client.get("/tool-shop/")
            if is_waf(st, html):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("工具商店返回 HTTP %s" % st)
            meta["shop"] = parse_shop_items(html)
            # 背包用于显示已购道具；读取失败时按空列表展示。
            inv = []
            try:
                st2, ih = self.client.get("/tool-shop/inventory/")
                if is_waf(st2, ih):
                    raise WafBlocked()
                if st2 == 200:
                    inv = parse_inventory(ih)
            except WafBlocked:
                raise
            except Exception:
                inv = []
            meta["inventory"] = inv
            # 付款台用于显示购物车件数与金额；读取失败时 meta["cart"] 为
            # None，商店页走“没有购物车提示”的分支。
            cart_data = None
            try:
                st3, ch = self.client.get("/tool-shop/checkout")
                if is_waf(st3, ch):
                    raise WafBlocked()
                if st3 == 200:
                    cart_data = parse_shop_checkout(ch)
            except WafBlocked:
                raise
            except Exception:
                cart_data = None
            meta["cart"] = cart_data
            meta["shop_detail"] = None

        LOADERS = {"overview": _load_overview, "ledger": _load_ledger, "vip": _load_vip,
                   "community": _load_community, "rank": _load_rank, "shop": _load_shop}
        LABELS = dict(TABS)

        def safe_load(tab, first=False):
            """加载一个分页；失败把原因写 meta['err']，WAF / 登录失效写到 self.err。"""
            def work():
                """调用当前分页的加载器，成功后记录已加载集合与拉取时间。"""
                LOADERS[tab]()
                meta["loaded"].add(tab)
                meta["last_fetch"] = time.time()

            try:
                if first:
                    spin("正在读取%s …" % LABELS.get(tab, tab), work)
                else:
                    work()
                meta["err"] = ""
                return True
            except WafBlocked:
                self.err = "waf"
                meta["err"] = "WAF 拦截，去更新 Cookie"
                return False
            except NotLoggedIn:
                self.err = "login"
                meta["err"] = "登录态失效，去更新 Cookie"
                return False
            except Exception as e:  # noqa
                meta["err"] = str(e)[:60]
                return False

        def exit_if_auth():
            """WAF / 登录失效时给提示并退回主菜单。返回 True 表示已退出。"""
            if self.err == "waf":
                step_fail("被 WAF 拦了", "更新 Cookie")
                self._pause()
                return True
            if self.err == "login":
                step_fail("登录态失效", "更新 Cookie")
                self._pause()
                return True
            return False

        if not safe_load("overview", first=True):
            if exit_if_auth():
                return
            self._pause()
            return

        # ---- 画面小组件 ----
        def cut(t, n=None):
            """把纯文本按显示列宽截断，超过宽度时以省略号结尾。"""
            return clip(str(t if t is not None else "—"), n or maxw)

        def kv(k, v, color=MINT):
            """生成「标签：值」一行文本，按 maxw 截断并保留标签颜色。"""
            l = clip(str(k), 8)
            return fg(l, color) + "  " + cut(v, max(4, maxw - dw(l) - 3))

        def line2(left, right, lcolor=None, rcolor=DIMC, lw=None):
            """把左右两段文本拼成一整行，右侧对齐，总显示宽度不超过 maxw。"""
            r = clip(str(right), max(4, maxw // 2))
            use = max(4, (lw or maxw) - dw(r) - 1)
            l = clip(str(left), use)
            padn = max(1, maxw - dw(l) - dw(r))
            lt = fg(l, lcolor) if lcolor else l
            rt = fg(r, rcolor) if rcolor else r
            return lt + " " * padn + rt

        def spark(vals, width=7):
            """把 7 个净额画成 ▁▂▃▄▅▆▇█ 迷你柱状图（带正负色）。"""
            blocks = "▁▂▃▄▅▆▇█"
            vals = [float(x or 0) for x in vals][-width:]
            if not vals:
                return ""
            mx = max(abs(x) for x in vals) or 1.0
            out = ""
            for x in vals:
                idx = min(7, int(round((abs(x) / mx) * (len(blocks) - 1))))
                ch = blocks[idx] if abs(x) > 0.0001 else "·"
                out += fg(ch, GREEN if x >= 0 else RED)
            return out

        # ---- 各分页的 sections：[{title, lines}] ----
        def sections_overview():
            """总览分页：账号资产、签到、在线时长与最近流水摘要。"""
            s = self.snap or {}
            b = self.bank or {}
            p = self.profile or {}
            v = getattr(self, "vip", None)
            uid = cookie_uid(self.cfg)
            acc = [kv("账号", (s.get("username") or "—") + (" · UID %d" % uid if uid else ""), MINT)]
            wallet, dep = s.get("wallet"), b.get("deposit")
            if dep is not None:
                acc.append(kv("资产", "钱包 %s · 银行 %s 金粒" % (fmt_money(wallet), fmt_money(dep)), GOLD))
                if isinstance(wallet, (int, float)):
                    acc.append(kv("总资产", "%s 金粒" % fmt_money(float(wallet) + float(dep)), GOLD))
                rate = b.get("rate") or 0
                if rate:
                    tail = ""
                    if b.get("last_interest"):
                        tail = " · 结息 " + short_time(b["last_interest"])
                    acc.append(kv("利息", "%s%% · +%.2f 金粒/天%s" % (rate, float(dep) * float(rate) / 100, tail), GOLD))
            else:
                acc.append(kv("钱包", "%s 金粒" % fmt_money(wallet), GOLD))
            dia = s.get("diamonds")
            cry = s.get("crystals")
            if dia is None and p.get("diamonds"):
                dia = p.get("diamonds")
            if cry is None and p.get("crystals"):
                cry = p.get("crystals")
            if dia is not None or cry is not None:
                acc.append(kv("货币", "钻石 %s · 紫水晶 %s" % (
                    fmt_money(dia) if isinstance(dia, (int, float)) else (dia or "—"),
                    fmt_money(cry) if isinstance(cry, (int, float)) else (cry or "—")), BLUE))
            sg = ("✓ 已签" if s.get("signed") else "○ 未签")
            if s.get("signed_count"):
                sg += " %s人" % s["signed_count"]
            if s.get("sign_count") is not None:
                mr = s.get("month_reward")
                mrt = fmt_money(mr).replace(".00", "") if isinstance(mr, (int, float)) else str(mr)
                sg += " · 本月%s次/%s" % (s["sign_count"], mrt)
            acc.append(kv("签到", sg, GREEN if s.get("signed") else GOLD))
            if v:
                if v.get("active"):
                    vt = "● 有效"
                    if v.get("days_left") is not None:
                        vt += " · %d天" % v["days_left"]
                    if v.get("expires_text"):
                        vt += " · 至 " + short_time(v["expires_text"])
                    acc.append(kv("VIP", vt, GREEN))
                elif v.get("expires_ts"):
                    acc.append(kv("VIP", "○ 已到期 · " + short_time(v.get("expires_text") or ""), GOLD))
                rem = vip_reminder(v, self.cfg)
                if rem:
                    acc.append(fg(cut("        " + rem), AMBER))
            un = []
            if s.get("alerts_unread") is not None:
                un.append("提醒 %d" % s["alerts_unread"])
            if s.get("pm_unread") is not None:
                un.append("私信 %d" % s["pm_unread"])
            if un:
                acc.append(kv("未读", " · ".join(un), GOLD if (s.get("alerts_unread") or s.get("pm_unread")) else DIMC))
            prof = []
            if p.get("online"):
                prof.append("在线 " + re.sub(r"\s+", "", str(p["online"])))
            if p.get("joined"):
                prof.append("注册 " + p["joined"])
            if prof:
                acc.append(kv("资料", " · ".join(prof), MINT))
            comm = []
            if p.get("messages"):
                comm.append("发帖 " + str(p["messages"]))
            if p.get("resources"):
                comm.append("资源 " + str(p["resources"]))
            if p.get("likes"):
                comm.append("获赞 " + str(p["likes"]))
            if comm:
                acc.append(kv("社区", " · ".join(comm), MINT))
            if getattr(self, "notice", ""):
                acc.append(fg(cut("提示 · " + self.notice), GREEN))

            ds = daemon_status()
            st = load_state()
            today = time.strftime("%Y-%m-%d")
            red_today = sum(float(x.get("amount", 0)) for x in st.get("red_claimed", [])
                            if time.strftime("%Y-%m-%d", time.localtime(_claim_ts(x))) == today)
            dyn = []
            on_cfg = self.cfg.get("online") or {}
            if not on_cfg.get("enabled", True):
                dyn.append(kv("在线", "○ 未开启", DIMC))
            elif online_window(self.cfg)["online"]:
                nxt = st.get("online_next")
                dyn.append(kv("在线", "● 挂机中" + (" · 下次 %s" % _fmt_clock(nxt) if nxt else ""), GREEN))
            else:
                win = online_window(self.cfg)
                dyn.append(kv("在线", "◌ 休息中 · %s 再上" % _fmt_clock(win.get("next_online")), DIMC))
            dyn.append(kv("守护", ("● 运行中 · pid %s" % ds["pid"]) if ds.get("running") else "○ 未运行",
                          GREEN if ds.get("running") else DIMC))
            dyn.append(kv("日程", "每日 %s · 巡检 %s" % (fmt_ts(ds.get("next_daily")), fmt_ts(ds.get("next_scan"))), MINT))
            if st.get("last_daily"):
                dyn.append(kv("上次每日", fmt_ts(st.get("last_daily")), DIMC))
            if ds.get("last_error"):
                dyn.append(kv("上次出错", str(ds["last_error"])[:36], RED))
            dyn.append(kv("今日红包", ("+%.2f 金粒" % red_today) if red_today else "0", GREEN if red_today else DIMC))
            stamp = time.strftime("%H:%M:%S", time.localtime(meta["last_fetch"] or time.time()))
            dyn.append(kv("最近更新", stamp + (" · 每 %ds 自动刷新" % live_n if live_n else " · r 刷新"), DIMC))
            secs = [("账户", acc), ("动态", dyn)]
            if meta["tx"]:
                tl = []
                for t in meta["tx"][:5]:
                    ev = clip(t.get("event") or "—", 8)
                    amt = float(t.get("amount") or 0)
                    atxt = clip("%+.2f" % amt, 8)
                    tl.append(pad(ev, 8) + " " + fg(pad(atxt, 8), GREEN if amt >= 0 else RED)
                              + " " + dim(short_time(t.get("time") or "")))
                secs.append(("最近金粒流水", tl))
            return secs

        def sections_ledger():
            """账本分页：汇总、近 7 日走势、按事件统计、资源销售与明细。"""
            led = meta["ledger"]
            rows = meta["rows"]
            if not led:
                return [("积分账本", [dim("还没拉取到流水")])]
            secs = []
            lk = self.cfg.get("ledger") or {}
            sum_lines = [
                kv("范围", "最近 %d 条流水 · 最多翻 %s 页" % (
                    led.get("count", 0), lk.get("max_pages", 3)), DIMC),
                kv("总收支", "收入 +%.2f · 支出 -%.2f" % (led["total_in"], led["total_out"]), MINT),
                kv("净增", "%+.2f 金粒" % led["net"], GREEN if led["net"] >= 0 else RED),
                kv("今日", "+%.2f / -%.2f" % (led["today_in"], led["today_out"]), GOLD),
                kv("本月", "+%.2f / -%.2f" % (led["month_in"], led["month_out"]), GOLD),
            ]
            nights = [d["net"] for d in led.get("recent7", [])]
            if nights:
                last_net = nights[-1]
                sum_lines.append("近7日 " + spark(nights) + "  今日 " + fg(
                    "%+.2f" % last_net, GREEN if last_net >= 0 else RED))
            if meta.get("export_path"):
                sum_lines.append(fg(cut("已导出 " + meta["export_path"]), GREEN))
            secs.append(("汇总", sum_lines))
            ev_lines = []
            for e in (led.get("by_event") or [])[:6]:
                nm = clip(e["event"], 8)
                val = clip("%+.2f" % e["total"], 10)
                ev_lines.append(fg(pad(nm, 8), MINT) + dim(" %d次 " % e["count"]) +
                                fg(pad(val, 10), GREEN if e["total"] >= 0 else RED))
            if not ev_lines:
                ev_lines = [dim("（没有流水）")]
            secs.append(("按事件汇总", ev_lines))
            sale_lines = []
            for so in (led.get("sales") or [])[:5]:
                right = "%d笔 +%.2f" % (so["count"], so["revenue"])
                sale_lines.append(line2(so["name"], right, MINT, GREEN))
            if not sale_lines:
                sale_lines = [dim("最近几页里没有资源销售记录")]
            secs.append(("资源销售", sale_lines))
            if rows:
                tail = []
                for r in rows[:8]:
                    ev = clip(r.get("event") or "—", 8)
                    amt = float(r.get("amount") or 0)
                    atxt = clip("%+.2f" % amt, 8)
                    tail.append(pad(ev, 8) + " " + fg(pad(atxt, 8), GREEN if amt >= 0 else RED)
                                + " " + dim(short_time(r.get("time") or "")))
                secs.append(("流水明细（最近 8 条）", tail))
            return secs

        def sections_vip():
            """VIP 分页：当前状态、到期提醒、套餐列表与自动续费开关。"""
            v = getattr(self, "vip", None) or {}
            vc = self.cfg.get("vip") or {}
            if not v:
                return [("VIP 会员", [dim("还没读取到 VIP 状态，按 r 重试")])]
            opts = v.get("options") or []
            pref = meta.get("vip_plan") or vc.get("preferred_plan")
            sel = pick_vip_option(v, preferred=pref) if opts else None
            if sel is None:
                # 旧数据/夹具没有 options 时，用顶部字段拼一个展示用套餐
                sel = {"name": v.get("name") or "", "cost": v.get("cost"),
                       "currency": v.get("currency") or "金粒",
                       "period": v.get("period"), "upgrade_id": v.get("upgrade_id"),
                       "purchase_url": v.get("purchase_url"),
                       "expires_ts": v.get("expires_ts")}
            cur_opt = _current_vip_option(opts, v) if opts else None
            lines = []
            if v.get("active"):
                lines.append(kv("状态", "● 有效中", GREEN))
            elif v.get("expires_ts"):
                lines.append(kv("状态", "○ 已到期", RED))
            else:
                lines.append(kv("状态", "○ 未开通 / 页面没有记录", DIMC))
            if v.get("name"):
                lines.append(kv("当前套餐", v["name"] + (" · 升级 ID %s" % v["upgrade_id"] if v.get("upgrade_id") else ""), MINT))
            if v.get("expires_text"):
                lines.append(kv("到期", v["expires_text"], GOLD))
            if v.get("days_left") is not None:
                dl = v["days_left"] if v.get("active") else 0
                lines.append(kv("剩余", "%d 天" % dl, GREEN if dl > 1 else AMBER))
            cost = sel.get("cost")
            if cost is None:
                cost = v.get("cost") or vc.get("cost_gold", 1000)
            if sel.get("period"):
                price_label = _vip_option_price_text(sel)
            else:
                price_label = "%s %s / 月" % (fmt_money(float(cost)), sel.get("currency") or "金粒")
            label = "续费价" if len(opts) <= 1 else "套餐价"
            lines.append(kv(label, price_label, GOLD))
            auto_on = bool(vc.get("auto_renew", False))
            lines.append(kv("自动续费", "● 已开启" if auto_on else "○ 已关闭（默认）", GREEN if auto_on else DIMC))
            lines.append(kv("续费窗口", "剩 ≤ %s 天；续后保留 ≥ %s 金粒" % (
                vc.get("renew_days_before", 2), fmt_money(float(vc.get("min_gold_reserve", 100) or 0))), MINT))
            rem = vip_reminder(v, self.cfg)
            if rem:
                lines.append(fg(cut("提醒 " + rem), AMBER))
            wallet = (self.snap or {}).get("wallet")
            if isinstance(wallet, (int, float)):
                reserve = float(vc.get("min_gold_reserve", 100) or 0)
                lines.append(kv("钱包", "%s 金粒%s" % (
                    fmt_money(wallet),
                    "（够续费）" if wallet >= float(cost) + reserve
                    else "（不够：续费需 %s + 保留 %s）" % (
                        fmt_money(float(cost)), fmt_money(reserve))),
                    GREEN if wallet >= float(cost) + reserve else GOLD))
            entry = sel.get("purchase_url") or v.get("purchase_url")
            if entry and (len(opts) <= 1 or sel.get("purchase_url")):
                lines.append(kv("入口", entry, MINT))
            if sel.get("catalog"):
                lines.append(fg(cut("提示 该档为官方公告参考价（有效期内页面不展示）"), AMBER))
                lines.append(fg(cut("到期后以兑换页实际价格与入口为准"), AMBER))
            secs = [("VIP 会员", lines)]
            # 多套餐时把页面里的所有档位都列出来，可用 ↑↓ 切换；单套餐不重复占屏
            if len(opts) > 1:
                olines = []
                for o in opts[:8]:
                    is_sel = (sel is not None and o is sel) or (
                        sel is not None and o.get("name") == sel.get("name")
                        and o.get("upgrade_id") == sel.get("upgrade_id"))
                    mark = "●" if is_sel else "○"
                    tags = []
                    if cur_opt is not None and o is cur_opt:
                        tags.append("当前")
                    if o.get("purchase_url"):
                        tags.append("可购")
                    elif o.get("catalog"):
                        tags.append("公告价")
                    elif o.get("expires_ts") is not None and o.get("purchased"):
                        tags.append("有效期内无入口")
                    name = o.get("name") or "未命名套餐"
                    txt = "%s %s · %s" % (mark, name, _vip_option_price_text(o))
                    if tags:
                        txt += " · " + " / ".join(tags)
                    olines.append(fg(cut(txt), GOLD if is_sel else MINT))
                if not olines:
                    olines = [dim("（页面没有解析出套餐）")]
                secs.append(("可选套餐（%d 个 · ↑↓ 切换）" % len(opts), olines))
            note = [
                "开启自动续费后，面板启动和每日流程开头会检查一次。",
                "有效期内当前套餐没有续费按钮时只记录原因，不提交续费；",
                "页面给出购买入口才会花金粒续费；多套餐时按所选套餐续费。",
                "站点每日 VIP 登录奖励在访问首页时自动到账，不需要额外操作。",
            ]
            secs.append(("说明", [dim(cut(x)) for x in note]))
            return secs

        def sections_community():
            """社区分页：未读提醒、最近私信与我的资源，空项显示原因。"""
            cm = meta.get("comm")
            if cm is None:
                return [("社区动态", [dim("还没拉取到社区数据")])]
            secs = []
            al = cm.get("alerts") or []
            if al:
                lines = []
                for a in al:
                    mark = "●" if a.get("unread") else "○"
                    txt = "%s %s%s" % (mark, a.get("title") or "提醒",
                                       (" · " + a["time"]) if a.get("time") else "")
                    lines.append(fg(cut(txt), GOLD if a.get("unread") else MINT))
                secs.append(("提醒（最近 %d 条）" % len(al), lines))
            else:
                err = (cm.get("errors") or {}).get("alerts")
                secs.append(("提醒", [dim(cut("（没有提醒可显示%s）" % ("，" + err if err else "，或页面结构没解析出条目")))]))
            dms = cm.get("dms") or []
            if dms:
                lines = []
                for d in dms:
                    txt = ("● " if d.get("unread") else "○ ") + (d.get("title") or "私信")
                    if d.get("time"):
                        txt += " · " + d["time"]
                    lines.append(fg(cut(txt), GOLD if d.get("unread") else MINT))
                secs.append(("私信（最近 %d 条）" % len(dms), lines))
            else:
                err = (cm.get("errors") or {}).get("dms")
                secs.append(("私信", [dim(cut("（没有私信可显示%s）" % ("，" + err if err else "，或页面结构没解析出条目")))]))
            rs = cm.get("resources") or []
            if rs:
                secs.append(("我的资源（%d 个）" % len(rs),
                             [fg(cut("• " + r["title"]), MINT) for r in rs]))
            else:
                err = (cm.get("errors") or {}).get("resources")
                secs.append(("我的资源", [dim(cut("（没解析到资源%s）" % ("：" + err if err else "，可能页面结构变了")))]))
            return secs

        RANK_WINDOW = 5

        def sections_rank():
            """排行分页：当前榜可滚动排名、我的排名与带序号的榜单列表。

            当前榜展示 meta["rank_rows"][key]["rows"] 的完整列表，窗口固定
            RANK_WINDOW 行；↑↓ 移动 meta["rank_pos"]，窗口跟随并让选中行保持
            可见，选中行由 draw() 统一金底高亮。榜单列表最多展示前 9 个并带
            序号，当前榜标「当前」，数字待选榜标「回车查看」；数字键选榜后
            按回车换榜。
            """
            rk = meta.get("rank")
            keys = rank_keys
            cur_key = meta.get("rank_key") or keys[0]
            if cur_key not in keys:
                cur_key = keys[0]
            idx = keys.index(cur_key)
            if not rk:
                return [("排行榜", [dim("还没拉取到榜单，按 r 重试")])]
            boards = rk.get("boards") or {}
            board = boards.get(cur_key) or {}
            title = board.get("title") or cur_key
            rows_entry = (meta.get("rank_rows") or {}).get(cur_key) or {}
            rows = list(rows_entry.get("rows") or [])
            if not rows:
                rows = [{"rank": int(it.get("rank") or i + 1), "uid": it.get("uid"),
                         "name": it.get("name") or "—", "value": it.get("value") or ""}
                        for i, it in enumerate(board.get("top") or [])]
            total = len(rows)
            try:
                pos = int(meta.get("rank_pos") or 0)
            except (TypeError, ValueError):
                pos = 0
            pos = max(0, min(pos, total - 1)) if total else 0
            meta["rank_pos"] = pos
            win = RANK_WINDOW
            start = max(0, min(total - win, pos - win // 2)) if total > win else 0
            shown = rows[start:start + win]
            lines = [{"text": fg(cut("榜单 %d/%d · %s（数字+回车换榜）" % (
                idx + 1, len(keys), title)), GOLD), "select": False}]
            if not total:
                lines.append({"text": dim("（这个榜没解析出成员）"), "select": False})
            for off, it in enumerate(shown):
                rank_no = int(it.get("rank") or (start + off + 1))
                val = format_rank_value(it.get("value") or "")
                val = clip(val, max(4, min(16, maxw - 10)))
                col = (GOLD, BLUE, AMBER)[rank_no - 1] if 1 <= rank_no <= 3 else MINT
                rank_txt = "#%d" % rank_no
                nm_w = max(4, maxw - dw(rank_txt) - dw(val) - 2)
                lines.append({
                    "text": fg(rank_txt, col) + " " + pad(clip(it.get("name") or "—", nm_w), nm_w)
                            + " " + dim(val),
                    "select": True,
                })
            if shown:
                meta.setdefault("cursor", {})["rank"] = pos - start
            my = rk.get("my_rank")
            if my:
                lines.append({"text": fg(cut("我的排名：第 %d 名 · %s" % (
                    my["rank"], format_rank_value(my.get("value") or ""))), GREEN), "select": False})
            else:
                lines.append({"text": dim(cut("我的排名：" + (rk.get("reason") or "按 m 查询"))), "select": False})
            if total > win:
                box_title = "排行榜 · %d-%d/%d" % (start + 1, start + len(shown), total)
            elif total:
                box_title = "排行榜 · 共 %d 名" % total
            else:
                box_title = "排行榜"
            secs = [(box_title, lines)]
            pick = meta.get("rank_pick")
            board_lines = []
            for i, k in enumerate(keys[:9]):
                b = boards.get(k) or {}
                b_title = b.get("title") or ""
                if b_title and b_title != k:
                    label = "%s (%s)" % (b_title, k)
                else:
                    label = b_title or k
                if pick == i:
                    txt = fg(cut("→ %d. %s · 回车查看" % (i + 1, label)), GOLD)
                elif k == cur_key:
                    txt = fg(cut("● %d. %s · 当前" % (i + 1, label)), GREEN)
                else:
                    txt = dim(cut("  %d. %s" % (i + 1, label)))
                board_lines.append({"text": txt, "select": False})
            if not board_lines:
                board_lines = [{"text": dim("（没有配置榜单）"), "select": False}]
            if len(keys) > 9:
                board_lines.append({
                    "text": dim(cut("… 另有 %d 个榜单未显示" % (len(keys) - 9))),
                    "select": False,
                })
            secs.append(("全部榜单（数字选榜，回车查看）", board_lines))
            return secs

        SHOP_PAGE_SIZE = 10

        def sections_shop():
            """商店分页内容：背包、每页 10 个在售商品、可选商品详情与操作提示。

            meta["shop_page"] 保存当前页码（从 0 开始），商品数量变化后这里
            会把越界页码夹回最后一页；meta["shop_detail"] 是面板按 v 查看
            某个商品时保存的预检结果，刷新或翻页后清空。
            """
            goods = meta.get("shop")
            inv = meta.get("inventory")
            if goods is None:
                return [("工具商店", [dim("还没拉取到商品列表，按 r 重试")])]
            secs = []
            bag_lines = []
            if inv:
                for x in inv[:6]:
                    extra = (" x" + str(x.get("count"))) if x.get("count") else ""
                    bag_lines.append(fg(cut("• " + (x.get("title") or "道具") + extra), MINT))
            else:
                bag_lines.append(dim("（空背包，或页面没解析出条目）"))
            # 购物车是独立于背包的附加块，只在付款台读到商品时追加一行。
            cart_data = meta.get("cart") or {}
            if cart_data.get("items"):
                tot = " + ".join("%s %s" % (fmt_money(v), k)
                                 for k, v in (cart_data.get("total") or {}).items())
                bag_lines.append(fg(cut("购物车：%d 件%s" % (
                    cart_data.get("count") or len(cart_data["items"]),
                    (" · " + tot) if tot else "")), GOLD))
            secs.append(("背包", bag_lines))

            # 商品详情：只在用户按 v 查看某个商品后出现，展示预检拿到的
            # 价格、库存、用户组、限购、钱包余额和可购买状态。
            det = meta.get("shop_detail") or {}
            pre = det.get("pre") or {}
            if det and pre:
                sid = int(det.get("id") or 0)
                title = pre.get("item") or ("商品 #%d" % sid)
                price = pre.get("price")
                if price is not None:
                    price_txt = "%s %s" % (fmt_money(price), pre.get("currency") or "")
                else:
                    price_txt = "价格未显示"
                d_lines = [line2("#%d %s" % (sid, title), price_txt, MINT, GOLD)]
                stock_txt = str(pre.get("stock") or "").strip() or "页面未显示"
                lim_n = pre.get("stock_limit")
                if lim_n is not None:
                    stock_txt += "（最多可买 %d 件）" % int(lim_n)
                d_lines.append(dim(cut("库存：" + stock_txt)))
                group = str(pre.get("group") or "").strip() or "未显示"
                limit = str(pre.get("limit") or "").strip() or "未显示"
                d_lines.append(dim(cut("用户组：" + group)))
                d_lines.append(dim(cut("限购：" + limit)))
                wallet = pre.get("wallet") or {}
                if wallet:
                    w_parts = []
                    for k in ("金粒", "钻石", "紫水晶"):
                        if k in wallet:
                            w_parts.append("%s %s" % (k, fmt_money(wallet[k])))
                    for k, v in wallet.items():
                        if k not in ("金粒", "钻石", "紫水晶"):
                            w_parts.append("%s %s" % (k, fmt_money(v)))
                    w_txt = " · ".join(w_parts)
                else:
                    w_txt = "页面未显示"
                d_lines.append(dim(cut("钱包：" + w_txt)))
                if pre.get("available") is False:
                    st_txt, st_col = "当前已售罄或已下架", RED
                elif pre.get("stock_ok") is False:
                    st_txt, st_col = "库存不足，当前数量买不了", RED
                elif pre.get("balance_ok") is False:
                    st_txt, st_col = "余额不足", RED
                elif group not in ("", "无限制", "不限"):
                    st_txt, st_col = "可购买（需符合上面的用户组）", GOLD
                else:
                    st_txt, st_col = "可购买", GREEN
                d_lines.append(fg(cut("状态：" + st_txt), st_col))
                secs.append(("商品详情 #%d" % sid, d_lines))

            total = len(goods)
            pages = max(1, (total + SHOP_PAGE_SIZE - 1) // SHOP_PAGE_SIZE)
            try:
                page = int(meta.get("shop_page") or 0)
            except (TypeError, ValueError):
                page = 0
            page = min(max(page, 0), pages - 1)
            meta["shop_page"] = page
            start = page * SHOP_PAGE_SIZE
            page_items = goods[start:start + SHOP_PAGE_SIZE]
            # 售罄 / 下架 / 无价格的商品显示状态文字，不可购买。
            gl = []
            for it in page_items:
                available = it.get("available", True) is not False and it.get("price") is not None
                if available:
                    right = "%s %s" % (fmt_money(it.get("price")), it.get("currency") or "")
                else:
                    right = it.get("status") or "暂不可购买"
                extra = ""
                if it.get("stock"):
                    extra = " 库存" + str(it["stock"])
                title = it.get("title") or ("商品 %d" % int(it.get("id") or 0))
                txt = line2("#%d %s%s" % (it["id"], title, extra), right,
                            MINT if available else DIMC, GOLD if available else DIMC)
                gl.append(txt)
            if total == 0:
                gl = [dim("（没解析到在售商品）")]
                shop_title = "在售商品（0 个）"
            elif pages > 1:
                shop_title = "在售商品（%d/%d 页）" % (page + 1, pages)
                gl.append(dim("第 %d-%d 个 / 共 %d 个" % (
                    start + 1, start + len(page_items), total)))
            else:
                shop_title = "在售商品（共 %d 个）" % total
            secs.append((shop_title, gl))
            secs.append(("提示", [
                dim(cut("n/p 翻页 · v 详情 · b 买 · x 清车。")),
                dim(cut("售罄/下架不能买。")),
                dim(cut("b 支持 17 或 17x2；v 输入商品 ID，留空关闭详情。")),
                dim(cut("常买：17 金粒顶贴卡 100 金粒；9 蓝高亮卡 500 金粒。")),
                dim(cut("自动顶贴/高亮在偏好设置里另有开关，默认关闭。")),
            ]))
            return secs

        SECTIONS = {"overview": sections_overview, "ledger": sections_ledger, "vip": sections_vip,
                    "community": sections_community, "rank": sections_rank, "shop": sections_shop}

        def hint_for(tab):
            """按当前分页和终端列数选择完整或缩短版底部按键提示。"""
            vip_opts = (getattr(self, "vip", None) or {}).get("options") or []
            vip_full = "←→/1-6 切页 · ↑↓ 滚动 · v 自动续费 · n 立即续费 · r 刷新 · q 返回"
            vip_short = "←→ 切页 · ↑↓ 滚动 · v 自动续费 · n 续费 · q 返回"
            if len(vip_opts) > 1:
                vip_full = "←→/1-6 切页 · ↑↓ 换套餐 · v 自动续费 · n 续费 · r 刷新 · q 返回"
                vip_short = "←→ 切页 · ↑↓ 换套餐 · v 续费开关 · n 续费 · q 返回"
            full = {
                "overview": "←→/1-6 切页 · ↑↓ 选择 · d 存钱 · w 取款 · r 刷新 · q 返回",
                "ledger": "←→/1-6 切页 · ↑↓ 选择 · c 导出 CSV · r 重算 · q 返回",
                "vip": vip_full,
                "community": "←→/1-6 切页 · ↑↓ 滚动 · r 刷新 · q 返回",
                "rank": "←→ 切页 · 数字选榜+回车 · ↑↓ 看排名 · m 查我 · r 刷新 · q 返回",
                "shop": "←→/1-6 切页 · ↑↓ 选择 · n/p 翻页 · v 详情 · b 买 · x 清车 · q 返回",
            }[tab]
            short = {
                "overview": "←→ 切页 · ↑↓ 选择 · d 存钱 · w 取款 · r 刷新 · q 返回",
                "ledger": "←→ 切页 · ↑↓ 选择 · c 导出 · r 刷新 · q 返回",
                "vip": vip_short,
                "community": "←→ 切页 · ↑↓ 滚动 · r 刷新 · q 返回",
                "rank": "←→切页 · 数字+回车 · ↑↓看排名 · q返回",
                "shop": "←→切页 · ↑↓选择 · n/p翻页 · v详情 · b买 · q返回",
            }[tab]
            return full if dw(full) <= cols - 2 else short

        def draw():
            """拼出账户中心当前帧，并按选中项自动滚动内容区。

            固定区域：标题、分页条、提示 / 错误行、底部按键提示。
            内容区：把当前分页各分区的盒子展开成完整行列表，不截断数据；
            普通文字行作为可选行，↑↓ 移动 cursor 并由 scroll 保证选中行可见。
            选中行用整行金底黑字高亮，宽度保持与普通行一致，避免小终端破框。
            """
            tab = meta["tab"]
            out = ["", "  " + gradient("✦ 账户中心", GOLD, MINT) + dim("  v%s" % VERSION)]
            # 分页条：选中的用金底黑字，其余变暗
            tab_parts = []
            for i, (key, label) in enumerate(TABS):
                txt = "%d%s" % (i + 1, label)
                if key == tab:
                    tab_parts.append(style(txt, FG_SEL, BG_SEL, b=True))
                else:
                    tab_parts.append(dim(txt))
            bar = " ".join(tab_parts)
            if dw(bar) > W:
                bar = " ".join(("%d%s" % (i + 1, lb)) if key == tab else ("%d%s" % (i + 1, lb[0]))
                                for i, (key, lb) in enumerate(TABS))
            out.append("  " + bar)
            if meta.get("note"):
                out.append("  " + fg(cut(meta["note"], maxw), GREEN))
            if meta.get("err"):
                out.append("  " + fg(cut("读取失败：" + meta["err"], maxw), RED))
            out.append("")
            header_len = len(out)
            footer_lines = 2
            max_total = max(14, term_rows() - 1)
            viewport = max(1, max_total - header_len - footer_lines)
            secs = SECTIONS[tab]()
            inner = W - 2
            inner_w = max(4, inner - 2)
            body = []

            def add_box(title, lines):
                """把标题和内容行展开为带盒框的 body 项；分隔线不可选中。

                内容行可以是字符串，也可以是 {"text": ..., "select": bool}
                字典；后者用于标题、说明、榜单列表等只展示不参与 ↑↓ 选择的
                行，避免排行页表头被默认金底高亮。
                """
                head = "─ " + clip(title, max(4, inner - 4)) + " "
                k = inner - dw(head)
                top_border = "╭" + head + "─" * max(k, 0) + "╮"
                bottom = "╰" + "─" * inner + "╯"
                body.append({"text": "  " + fg(top_border, DIMC), "select": False})
                for ln in lines:
                    if isinstance(ln, dict):
                        raw_ln = str(ln.get("text") or "")
                        selectable = bool(ln.get("select", True))
                    else:
                        raw_ln = str(ln)
                        selectable = True
                    plain = clip(_ANSI_RE.sub("", raw_ln), inner_w)
                    normal = ("  " + fg("│", DIMC) + " " + pad(clip_keep_ansi(raw_ln, inner_w), inner_w)
                              + " " + fg("│", DIMC))
                    selected = ("  " + fg("│", DIMC) + " "
                                + style(pad(plain, inner_w), FG_SEL, BG_SEL, b=True)
                                + " " + fg("│", DIMC))
                    body.append({"text": normal, "sel_text": selected,
                                 "select": selectable and bool(plain.strip())})
                body.append({"text": "  " + fg(bottom, DIMC), "select": False})
                body.append({"text": "", "select": False})

            for title, lines in secs:
                add_box(title, lines)

            sel_lines = [i for i, item in enumerate(body) if item["select"]]
            cursors = meta.setdefault("cursor", {})
            scrolls = meta.setdefault("scroll", {})
            cur_line = -1
            if sel_lines:
                try:
                    ci = int(cursors.get(tab, 0))
                except (TypeError, ValueError):
                    ci = 0
                ci = max(0, min(ci, len(sel_lines) - 1))
                cursors[tab] = ci
                cur_line = sel_lines[ci]
            meta["sel_lines"] = sel_lines
            meta["sel_count"] = len(sel_lines)

            try:
                top = int(scrolls.get(tab, 0))
            except (TypeError, ValueError):
                top = 0
            if cur_line >= 0:
                if cur_line < top:
                    top = cur_line
                elif cur_line >= top + viewport:
                    top = cur_line - viewport + 1
            max_top = max(0, len(body) - viewport)
            top = max(0, min(top, max_top))
            scrolls[tab] = top

            hint = hint_for(tab)
            if len(body) > viewport and dw(hint) > 24:
                pos = "第 %d-%d/%d 行 · " % (top + 1, min(top + viewport, len(body)), len(body))
                if dw(pos + hint) > cols - 2:
                    pos = "%d-%d/%d · " % (top + 1, min(top + viewport, len(body)), len(body))
                if dw(pos + hint) <= cols - 2:
                    hint = pos + hint
            out.extend(item["sel_text"] if (item["select"] and i == cur_line) else item["text"]
                       for i, item in enumerate(body[top:top + viewport], start=top))
            out.append("  " + dim(clip(hint, max(8, cols - 2))))
            out.append("")
            draw_frame(out)

        # ---- 交互循环 ----
        cur = "overview"
        cur_idx = 0

        def refresh_current(first=False):
            """刷新当前分页；遇到 WAF / 登录失效返回 False 并由调用方退出。"""
            ok = safe_load(cur, first=first)
            if self.err in ("waf", "login"):
                return False
            return ok

        def switch_to(new_idx):
            """切换分页；第一次进入某分页时带转圈加载。返回 False 表示要退出。"""
            nonlocal cur, cur_idx
            cur_idx = new_idx % len(TABS)
            cur = TABS[cur_idx][0]
            meta["tab"] = cur
            meta["note"] = ""
            meta["err"] = ""
            meta["rank_pick"] = None
            if cur not in meta["loaded"]:
                if not safe_load(cur, first=True):
                    if exit_if_auth():
                        return False
            return True

        def ask(prompt):
            """在整帧界面里临时读一行输入（Ctrl+C 返回空串）；提示太长就按屏宽截断。"""
            try:
                return read_line("  " + clip(prompt, max(8, term_cols() - 6))).strip()
            except (Exception, KeyboardInterrupt):
                return ""

        while True:
            if self.err in ("waf", "login"):
                exit_if_auth()
                return
            try:
                draw()
            except Exception as e:  # noqa
                step_fail("画账户中心出错", str(e)[:40])
                self._pause()
                return
            key = None
            try:
                if cur == "overview" and live_n > 0:
                    remain = live_n - (time.time() - (meta["last_fetch"] or 0))
                    if remain <= 0:
                        if not refresh_current(False):
                            exit_if_auth()
                            return
                        continue
                    key = read_key(timeout=remain)
                    if key is None:
                        continue
                else:
                    key = read_key(timeout=None)
            except KeyboardInterrupt:
                return
            if key is None:
                continue
            if key in ("q", "esc"):
                return
            if key == "enter":
                # 排行页有数字待选时提交换榜（读缓存）；其余情况回车沿用返回主菜单。
                if cur == "rank" and meta.get("rank_pick") is not None:
                    try:
                        idx = int(meta.get("rank_pick"))
                    except (TypeError, ValueError):
                        idx = -1
                    meta["rank_pick"] = None
                    if 0 <= idx < len(rank_keys):
                        cur_key = meta.get("rank_key") or rank_keys[0]
                        if idx == (rank_keys.index(cur_key) if cur_key in rank_keys else 0):
                            title = (((meta.get("rank") or {}).get("boards") or {})
                                     .get(cur_key) or {}).get("title") or cur_key
                            meta["note"] = "当前已是：%s" % title
                        else:
                            meta["rank_key"] = rank_keys[idx]
                            meta["rank_pos"] = 0
                            if meta.get("rank_boards"):
                                _load_rank()
                            else:
                                refresh_current(False)
                            title = (((meta.get("rank") or {}).get("boards") or {})
                                     .get(meta["rank_key"]) or {}).get("title") or meta["rank_key"]
                            meta["note"] = "已切到：%s" % title
                    continue
                return
            if key == "k":
                key = "up"
            elif key == "j":
                key = "down"
            if key in ("left", "right", "h", "l", "tab", "backtab",
                       "pgup", "pgdn", "home", "end"):
                if key in ("left", "h", "backtab", "pgup"):
                    target = cur_idx - 1
                elif key in ("right", "l", "tab", "pgdn"):
                    target = cur_idx + 1
                elif key == "home":
                    target = 0
                else:
                    target = len(TABS) - 1
                if not switch_to(target):
                    return
                continue
            if len(str(key)) == 1 and str(key).isdigit():
                # 排行页数字 1-9 用于选榜，不切分页；其他分页数字 1-6 仍切页。
                if cur == "rank":
                    idx = int(str(key)) - 1
                    if 0 <= idx < min(len(rank_keys), 9):
                        meta["rank_pick"] = idx
                        b = ((meta.get("rank") or {}).get("boards") or {}).get(rank_keys[idx]) or {}
                        title = b.get("title") or rank_keys[idx]
                        meta["note"] = "已选第 %d 个：%s，按回车查看" % (idx + 1, title)
                    else:
                        meta["note"] = "没有第 %s 个榜单（共 %d 个）" % (str(key), len(rank_keys))
                    continue
                if str(key) in "123456":
                    if not switch_to(int(key) - 1):
                        return
                    continue
            if key == "r":
                # 排行榜刷新重新拉榜单首页并清掉手动查排名缓存；总览强制全量刷新。
                if cur == "rank":
                    meta["rank_boards"] = None
                    meta["rank_cache"] = {}
                    meta["rank_rows"] = {}
                    meta["rank_pick"] = None
                    meta["rank_pos"] = 0
                if cur == "overview":
                    self.last_live = 0
                if not refresh_current(False):
                    exit_if_auth()
                    return
                continue
            # ---- 各分页的专属按键 ----
            vip_opts_now = (getattr(self, "vip", None) or {}).get("options") or []
            if (key in ("up", "down") and cur != "rank"
                    and not (cur == "vip" and len(vip_opts_now) > 1)):
                sel = meta.get("sel_lines") or []
                if sel:
                    cursors = meta.setdefault("cursor", {})
                    try:
                        ci = int(cursors.get(cur, 0))
                    except (TypeError, ValueError):
                        ci = 0
                    ci = max(0, min(len(sel) - 1, ci))
                    ci2 = max(0, min(len(sel) - 1, ci + (1 if key == "down" else -1)))
                    cursors[cur] = ci2
                continue
            if cur == "rank" and key == "m":
                uid = cookie_uid(self.cfg)
                if not uid:
                    meta["note"] = "没有读到当前账号 UID，查不了我的排名"
                    continue
                try:
                    res = spin("翻成员列表查我的排名 …", lambda: fetch_leaderboard(
                        self.client, self.cfg, rank_key=meta["rank_key"], uid=uid,
                        boards=meta.get("rank_boards"), search_rank=True))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "查排名失败：" + str(e)[:50]
                    continue
                meta["rank_boards"] = res.get("boards") or meta.get("rank_boards") or {}
                key_now = meta["rank_key"]
                meta.setdefault("rank_cache", {})[key_now] = {
                    "searched": True, "my_rank": res.get("my_rank"),
                    "pages_checked": res.get("pages_checked", 0),
                    "reason": res.get("reason") or "",
                }
                res["rank_key"] = key_now
                meta["rank"] = res
                my = res.get("my_rank")
                if my:
                    meta["note"] = "我的排名：第 %d 名 · %s" % (my["rank"], my.get("value") or "")
                else:
                    meta["note"] = res.get("reason") or "没找到我的排名"
                continue
            if cur == "overview" and key == "d":
                try:
                    bk = spin("把闲钱存进银行 …", lambda: do_deposit(self.client, self.cfg, force=True))
                    self._apply_bank_result(bk)
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                    if bk.get("deposited", 0) > 0:
                        meta["note"] = "已存银行 +%.2f · 存款 %s · 钱包 %s" % (
                            bk["deposited"], fmt_money(bk.get("deposit_after")), fmt_money(bk.get("wallet_after")))
                    else:
                        meta["note"] = "钱包没有超过保留零钱的可存金额"
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "存银行没成：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "overview" and key == "w":
                raw = ask("从银行取多少金粒到钱包（整数，留空取消）：")
                if not raw:
                    continue
                try:
                    amt = float(raw)
                except ValueError:
                    meta["note"] = "取款金额要是数字"
                    continue
                if amt <= 0:
                    meta["note"] = "取款金额要大于 0"
                    continue
                dep_now = (self.bank or {}).get("deposit")
                if dep_now is not None and amt > float(dep_now):
                    meta["note"] = "存款只有 %s，取不出 %s" % (fmt_money(dep_now), fmt_money(amt))
                    continue
                if not ask_yn("确定从银行取 %s 金粒到钱包？" % fmt_money(amt), True):
                    continue
                try:
                    wr = spin("取款中 …", lambda: do_withdraw(self.client, self.cfg, amt))
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                    record_withdraw(amt, wr)
                    if wr.get("wallet_after") is not None and isinstance(self.snap, dict):
                        self.snap["wallet"] = wr["wallet_after"]
                    if wr.get("deposit_after") is not None and isinstance(self.bank, dict):
                        self.bank["deposit"] = wr["deposit_after"]
                    meta["note"] = "已取款 %.2f 金粒 · 存款 %s · 钱包 %s" % (
                        wr.get("withdrawn", 0), fmt_money(wr.get("deposit_after")), fmt_money(wr.get("wallet_after")))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "取款没成：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "ledger" and key == "c":
                rows = meta.get("rows") or []
                if not rows:
                    meta["note"] = "还没有流水可导出"
                    continue
                try:
                    path = export_ledger_csv(rows, self.cfg)
                    meta["export_path"] = path
                    meta["note"] = "已导出 %d 条流水 → %s" % (len(rows), path)
                except Exception as e:  # noqa
                    meta["note"] = "导出失败：" + str(e)[:50]
                continue
            if cur == "vip" and key in ("up", "down"):
                opts = (getattr(self, "vip", None) or {}).get("options") or []
                if len(opts) <= 1:
                    continue
                cur_sel = pick_vip_option(
                    self.vip, preferred=meta.get("vip_plan") or (self.cfg.get("vip") or {}).get("preferred_plan"))
                idx = opts.index(cur_sel) if cur_sel in opts else 0
                idx = (idx + (1 if key == "down" else -1)) % len(opts)
                chosen = opts[idx]
                plan_key = chosen.get("name") or (
                    str(chosen.get("upgrade_id")) if chosen.get("upgrade_id") is not None else "")
                if not plan_key:
                    continue
                meta["vip_plan"] = plan_key
                vc = self.cfg.setdefault("vip", {})
                vc["preferred_plan"] = plan_key
                title = chosen.get("name") or ("升级 ID %s" % chosen.get("upgrade_id"))
                try:
                    save_config(self.cfg)
                    meta["note"] = "已选套餐：%s（%s）" % (title, _vip_option_price_text(chosen))
                except Exception as e:  # noqa
                    meta["note"] = "已选套餐：%s（配置没保存：%s）" % (title, str(e)[:30])
                continue
            if cur == "vip" and key == "v":
                vc = self.cfg.setdefault("vip", {})
                viph = getattr(self, "vip", None) or {}
                sel = pick_vip_option(
                    viph, preferred=meta.get("vip_plan") or vc.get("preferred_plan")) if viph else None
                plan_name = (sel or {}).get("name") or viph.get("name") or "VIP"
                cost = (sel or {}).get("cost")
                if cost is None:
                    cost = viph.get("cost") or vc.get("cost_gold", 1000)
                on = bool(vc.get("auto_renew", False))
                if not on:
                    reserve = vc.get("min_gold_reserve", 100)
                    days = vc.get("renew_days_before", 2)
                    msg = ("开启后：面板启动和每日流程开头检查一次，VIP 剩余 ≤ %s 天且页面有购买入口时，"
                           "自动花约 %s 金粒续「%s」，钱包至少保留 %s 金粒。确定开启？" % (
                               days, fmt_money(float(cost)), plan_name, fmt_money(float(reserve))))
                    if not ask_yn(msg, False):
                        continue
                    vc["auto_renew"] = True
                    self._vip_auto_done = False
                    meta["note"] = "VIP 自动续费已开启（下次启动 / 每日流程开头生效）"
                else:
                    vc["auto_renew"] = False
                    meta["note"] = "VIP 自动续费已关闭"
                try:
                    save_config(self.cfg)
                except Exception as e:  # noqa
                    meta["note"] = "保存配置失败：" + str(e)[:50]
                continue
            if cur == "vip" and key == "n":
                v = getattr(self, "vip", None) or {}
                vc = self.cfg.get("vip") or {}
                pref = meta.get("vip_plan") or vc.get("preferred_plan")
                sel = pick_vip_option(v, preferred=pref) if v else None
                plan_name = (sel or {}).get("name") or v.get("name") or "VIP"
                cost = (sel or {}).get("cost")
                if cost is None:
                    cost = v.get("cost") or vc.get("cost_gold", 1000) or 1000
                cost = float(cost)
                reserve = float(vc.get("min_gold_reserve", 100) or 0)
                wallet = (self.snap or {}).get("wallet")
                if sel and not sel.get("purchase_url") and v.get("active"):
                    meta["note"] = "「%s」有效期内无购买入口，到期后才可兑换" % plan_name
                    continue
                if isinstance(wallet, (int, float)) and wallet < cost + reserve:
                    meta["note"] = "钱包 %s 金粒不够：续费「%s」要 %s，且保留 %s" % (
                        fmt_money(wallet), plan_name, fmt_money(cost), fmt_money(reserve))
                    continue
                if not ask_yn("现在尝试续费「%s」（约 %s 金粒）？页面没有购买入口时会跳过" % (
                        plan_name, fmt_money(cost)), False):
                    continue
                try:
                    vr = spin("检查 / 提交 VIP 续费 …", lambda: do_vip_renew(
                        self.client, self.cfg, force=True, option=(pref or None)))
                    record_vip_renew(vr, plan_name, cost)
                    meta["note"] = ("续费成功：" if vr.get("renewed") else "没续成：") + str(vr.get("reason") or "")
                    if vr.get("renewed"):
                        self._reload_after_vip()
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "续费出错：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "rank" and key in ("up", "down"):
                # 上下键滑动查看当前榜完整排名；换榜改由“数字 + 回车”完成。
                meta["rank_pick"] = None
                rows = ((meta.get("rank_rows") or {}).get(meta["rank_key"]) or {}).get("rows") or []
                if not rows:
                    meta["note"] = "当前榜没有可滚动的排名"
                    continue
                try:
                    pos = int(meta.get("rank_pos") or 0)
                except (TypeError, ValueError):
                    pos = 0
                pos = max(0, min(pos, len(rows) - 1))
                new_pos = max(0, min(len(rows) - 1, pos + (1 if key == "down" else -1)))
                meta["rank_pos"] = new_pos
                if new_pos == pos:
                    meta["note"] = "已经是最后一名" if key == "down" else "已经是第一名"
                else:
                    row = rows[new_pos]
                    meta["note"] = "第 %d 名 · %s" % (
                        int(row.get("rank") or new_pos + 1), row.get("name") or "—")
                continue
            if cur == "shop" and key in ("n", "p"):
                # 翻页：商品列表每页 10 个；翻页时关闭详情，回到商品列表。
                goods = meta.get("shop") or []
                pages = max(1, (len(goods) + SHOP_PAGE_SIZE - 1) // SHOP_PAGE_SIZE)
                if pages <= 1:
                    meta["note"] = "只有 1 页商品"
                    continue
                try:
                    page = int(meta.get("shop_page") or 0)
                except (TypeError, ValueError):
                    page = 0
                page = (page + (1 if key == "n" else -1)) % pages
                meta["shop_page"] = page
                meta["shop_detail"] = None
                start = page * SHOP_PAGE_SIZE + 1
                end = min((page + 1) * SHOP_PAGE_SIZE, len(goods))
                meta["note"] = "商品第 %d/%d 页（第 %d-%d 个）" % (
                    page + 1, pages, start, end)
                continue
            if cur == "shop" and key == "v":
                # 商品详情只读取详情页做预检，不发 POST；
                # 留空关闭已打开的详情，输入 #17 / 17 都可以。
                raw = ask("要查看的商品 ID（留空关闭详情）：")
                if not raw:
                    if meta.get("shop_detail"):
                        meta["shop_detail"] = None
                        meta["note"] = "已关闭商品详情"
                    continue
                raw_id = raw.lstrip("#").strip()
                if not raw_id.isdigit():
                    meta["note"] = "商品 ID 要是数字（如 17）"
                    continue
                sid = int(raw_id)
                item = next((x for x in (meta.get("shop") or []) if x.get("id") == sid), None)
                if item is None:
                    meta["note"] = "没有编号为 %d 的商品（按 r 刷新列表）" % sid
                    continue
                try:
                    pre = spin("读取商品详情 …",
                               lambda: do_buy_item(self.client, self.cfg, sid, confirm=False))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "读取商品详情出错：" + str(e)[:50]
                    continue
                meta["shop_detail"] = {"id": sid, "pre": pre}
                meta["note"] = "已打开商品 #%d 详情；按 v 留空关闭" % sid
                continue
            if cur == "shop" and key == "x":
                # 清空购物车：先读当前件数，确认后调用 remove_cart_items()，
                # 成功后刷新商店分页数据；用户取消时不发任何请求。
                cart_data = meta.get("cart") or {}
                cart_items = cart_data.get("items") or []
                if not cart_items:
                    meta["note"] = "购物车已经是空的"
                    continue
                n = cart_data.get("count") or len(cart_items)
                if not ask_yn("确认清空购物车里的 %d 件商品？" % n, False):
                    continue
                try:
                    r = spin("清空购物车 …", lambda: remove_cart_items(self.client, None))
                    meta["note"] = ("清空购物车：" if r.get("ok") else "清空购物车失败：") + str(r.get("message") or "")
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "清空购物车出错：" + str(e)[:50]
                refresh_current(False)
                continue
            if cur == "shop" and key == "b":
                # 接受「17」或「17x2」；留空直接取消，不调用购买函数。
                raw = ask("要买的商品 ID 或 数量（如 17 或 17x2，留空取消）：")
                parsed = parse_shop_buy_input(raw)
                if parsed is None:
                    if raw:
                        meta["note"] = "输入格式：商品 ID，或 商品IDx数量（如 17x2）"
                    continue
                sid, qty = parsed
                item = next((x for x in (meta.get("shop") or []) if x.get("id") == sid), None)
                if item is None:
                    meta["note"] = "没有编号为 %d 的商品（按 r 刷新列表）" % sid
                    continue
                if item.get("available", True) is False or item.get("price") is None:
                    meta["note"] = "%s 当前%s，不能购买" % (
                        item.get("title") or ("商品 #%d" % sid), item.get("status") or "不可购买")
                    continue
                # 只读预检：拿准确价格、可购买用户组、限购和钱包余额，并按
                # 数量计算总价；余额不足时直接拦下，不进入确认。
                try:
                    pre = spin("读取商品信息 …",
                               lambda: do_buy_item(self.client, self.cfg, sid, confirm=False, quantity=qty))
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "读取商品信息出错：" + str(e)[:50]
                    continue
                if not pre.get("available", True):
                    meta["note"] = "%s 当前已售罄或已下架，不能购买" % (
                        pre.get("item") or item.get("title") or ("商品 #%d" % sid))
                    continue
                if pre.get("stock_ok") is False:
                    meta["note"] = str(pre.get("message") or "库存不足，不能购买")
                    continue
                if pre.get("balance_ok") is False:
                    meta["note"] = str(pre.get("message") or "余额不足，不能购买")
                    continue
                price = pre.get("price") if pre.get("price") is not None else item.get("price")
                currency = pre.get("currency") or item.get("currency") or ""
                total = pre.get("cost")
                if total is None and price is not None:
                    total = price * qty
                name = pre.get("item") or item["title"]
                if qty > 1:
                    desc = "%s × %d，总价约 %s %s" % (name, qty, fmt_money(total), currency)
                else:
                    desc = "%s，价格约 %s %s" % (name, fmt_money(price), currency)
                warn = ""
                group = str(pre.get("group") or "").strip()
                if group and group not in ("无限制", "不限"):
                    warn += "（注意：该道具仅限「%s」购买）" % group
                limit = str(pre.get("limit") or "").strip()
                if limit:
                    warn += "（限购：%s）" % limit
                # 确认前只展示预检信息；用户取消时不进入加购和结算。
                if not ask_yn("确认购买 %s%s？（将加入购物车并结算，钱会直接扣，买错不退）" % (desc, warn), False):
                    continue
                try:
                    # confirm=True 会重新读取最新详情页和付款台再提交，避免沿用
                    # 预检阶段的旧余额 / 旧购物车状态；成功后刷新 Cookie 和当前页。
                    br = spin("提交购买 …", lambda: do_buy_item(self.client, self.cfg, sid, confirm=True, quantity=qty))
                    record_shop_buy(br, sid, qty)
                    meta["note"] = ("购买成功：" if br.get("ok") else "没买成：") + str(br.get("message") or "")
                    try:
                        self.client.sync_cookies()
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    exit_if_auth()
                    return
                except Exception as e:  # noqa
                    meta["note"] = "购买出错：" + str(e)[:50]
                refresh_current(False)
                continue

    # ---- 动作：全自动守护 ------------------------------------------------
    def action_daemon(self):
        """菜单 05：守护进程的启动 / 停止 / 立即执行 / 看日志。"""
        W = ui_width()
        ui_cfg = self.cfg.get("ui") or {}
        tail_n = max(1, int(ui_cfg.get("log_tail", 5) or 5))
        full_n = max(1, int(ui_cfg.get("log_lines", 30) or 30))
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 全自动守护", GOLD, MINT))
            say()
            ds = daemon_status()
            st = load_state()
            lines = []
            if ds["running"]:
                lines.append(fg(f"● 运行中 · pid {ds['pid']}", GREEN))
            else:
                lines.append(dim("○ 未运行"))
            lines.append(f"下次每日任务  {fmt_ts(st.get('next_daily'))}")
            lines.append(f"下次红包巡检  {fmt_ts(st.get('next_scan'))}")
            lines.append(f"上次每日任务  {fmt_ts(st.get('last_daily'))}")
            if st.get("last_error"):
                lines.append(fg(f"上次出错  {str(st['last_error'])[:26]}", RED))
            say(hbox("守护状态", lines))
            say()
            tail = _tail(LOG_PATH, tail_n)
            if tail:
                say(hbox("最近日志", [dim(clip(x, W - 6)) for x in tail]))
                say()
            say("  1) 启动守护")
            say("  2) 停止守护")
            say("  3) 立即跑一轮每日流程")
            say("  4) 看完整日志")
            say()
            say("  " + dim("输入编号，回车返回"))
            try:
                c = read_line("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if c == "1":
                daemon_start()
                self._pause()
            elif c == "2":
                daemon_stop()
                self._pause()
            elif c == "3":
                if self.err:
                    step_fail("先解决登录 / Cookie 问题", "")
                    self._pause()
                    continue
                try:
                    rep = run_daily(self.cfg, self.state, emit=lambda s: say("  " + dim("· " + s)))
                    save_state(self.state)
                    self._receipt(rep)
                    self.snap = None
                    try:
                        _, self.snap = fetch_home(self.client)
                        st2, bh = self.client.get(bank_page_path(self.cfg))
                        if st2 == 200 and not is_waf(st2, bh):
                            self.bank = parse_bank(bh)
                    except Exception:
                        pass
                except WafBlocked:
                    self.err = "waf"
                    step_fail("被 WAF 拦了", "更新 Cookie")
                except Exception as e:  # noqa
                    step_fail("出错了", str(e)[:40])
                self._pause()
            elif c == "4":
                screen_clear()
                say()
                for ln in _tail(LOG_PATH, full_n):
                    say("  " + dim(clip(ln, W)))
                if not _tail(LOG_PATH, 1):
                    say("  （还没有日志）")
                self._pause()
            else:
                return

    # ---- 动作：在线挂机 ------------------------------------------------
    def action_online(self):
        """菜单 06：在线挂机 —— 看状态、立刻心跳、切开关、改上下线计划。"""
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 在线挂机", GOLD, MINT) + dim("   挂着刷在线时长"))
            say()
            cfg = load_config()
            self.cfg = cfg
            st = load_state()
            on = cfg.get("online") or {}
            enabled = bool(on.get("enabled", True))
            win = online_window(cfg)
            lines = []
            if not enabled:
                lines.append(dim("○ 已关闭（不挂机）"))
            elif win["online"]:
                if online_mode(cfg) == "always":
                    lines.append(fg("● 挂机中", GREEN) + dim(" · 一直在线，不下线"))
                else:
                    lines.append(fg("● 挂机中", GREEN) + dim(f" · {_fmt_clock(win.get('phase_end'))} 下线"))
            else:
                lines.append(fg("◌ 下线休息中", GOLD) + dim(f" · {_fmt_clock(win.get('next_online'))} 再上线"))
            if online_mode(cfg) == "always":
                lines.append("模式  一直在线（默认）")
            else:
                lines.append(f"计划  每天 {on.get('start_time', '07:00')} 上线，挂 {on.get('online_minutes', 120)} 分")
                if on.get("repeat", True):
                    lines.append(dim(f"      休息 {on.get('offline_minutes', 30)} 分钟后自动再上线"))
                else:
                    lines.append(dim("      下线后今天不再上线（每天一次）"))
            lines.append(f"心跳  {on.get('heartbeat_min', 3)}~{on.get('heartbeat_max', 6)} 分钟一次"
                         f" · 累计 {int(st.get('online_beats') or 0)} 次")
            if enabled:
                lines.append(f"上次  {fmt_ts(st.get('online_last'))} · 下次 {_fmt_clock(st.get('online_next'))}")
            say(hbox("挂机状态", lines))
            say()
            say("  1) 立刻发一次心跳")
            say("  2) " + ("关闭" if enabled else "开启") + "在线挂机")
            say("  3) 改成「一直在线」")
            say("  4) 按计划上下线（几点上/挂多久/休多久）")
            say()
            say("  " + dim("输入编号，回车返回"))
            try:
                c = read_line("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if c == "1":
                if self.err:
                    step_fail("先解决登录 / Cookie 问题", "回主菜单选「更新 Cookie」")
                    self._pause()
                    continue
                try:
                    client = MineBBS(cfg)
                    bt = spin("在线心跳 …", lambda: do_online_beat(client, cfg, st))
                    client.sync_cookies()
                    save_state(st)
                    if bt.get("ok"):
                        step_ok("心跳成功", f"{bt['path']} · 累计 {bt['beats']} 次")
                        self.state = st
                    else:
                        step_fail("心跳失败", str(bt.get("error") or bt.get("status"))[:20])
                except WafBlocked:
                    self.err = "waf"
                    step_fail("被 WAF 拦了", "更新 Cookie")
                except NotLoggedIn:
                    self.err = "login"
                    step_fail("登录态失效", "更新 Cookie")
                except Exception as e:  # noqa
                    step_fail("出错了", str(e)[:40])
                self._pause()
            elif c == "2":
                on["enabled"] = not enabled
                save_config(cfg)
            elif c == "3":
                on["enabled"] = True
                on["mode"] = "always"
                save_config(cfg)
            elif c == "4":
                screen_clear()
                say()
                say("  " + gradient("✦ 按计划上下线", GOLD, MINT))
                say()
                say("  " + dim("例如 08:00 上线，挂 120 分钟，"))
                say("  " + dim("休息 30 分钟，之后自动再上线。"))
                say()
                try:
                    t = read_line("  每天几点上线（HH:MM，如 08:00）：").strip()
                    if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", t):
                        step_fail("时间格式不对", "要 HH:MM，例如 08:00")
                        self._pause()
                        continue
                    hh, mm = t.split(":")
                    t = f"{int(hh):02d}:{int(mm):02d}"
                    om = int(float(read_line("  每次上线挂多久（分钟）：").strip() or "120"))
                    fm = int(float(read_line("  休息多久再上线（分钟，0 = 每天只一次）：").strip() or "30"))
                except KeyboardInterrupt:
                    continue
                except ValueError:
                    step_fail("输入的不是数字", "")
                    self._pause()
                    continue
                on["enabled"] = True
                on["mode"] = "schedule"
                on["start_time"] = t
                on["online_minutes"] = max(1, om)
                on["offline_minutes"] = max(0, fm)
                on["repeat"] = fm > 0
                save_config(cfg)
            else:
                return

    # ---- 动作：更新 cookie ------------------------------------------------
    def action_cookie(self):
        """菜单 07：粘贴整串 Cookie（或直接回车读剪贴板），验证成功才保存到 config.json。"""
        screen_clear()
        say()
        say("  " + gradient("🍪 更新登录 Cookie", GOLD, MINT))
        say()
        say(hbox("怎么拿 Cookie", [
            "Cookie = 浏览器的登录凭证（通行证）",
            "脚本带上它，论坛才认成你。",
            "",
            "电脑 Chrome / Edge：",
            " 1. 打开 " + fg("www.minebbs.com", MINT) + " 并登录",
            " 2. F12 → Network → 刷新页面",
            " 3. 点第一个 minebbs.com 请求",
            " 4. 复制 Request Headers 里的 Cookie",
            "手机：用抓包 / 能看请求头的浏览器",
            "（形如 xf_user=...; sl-session=...）",
            "空着回车：读取系统剪贴板",
            "Termux 需装 termux-api",
        ]))
        say()
        say("  贴完整串 Cookie，回车确认；贴完看着是空的也没事，")
        say("  下一步会显示解析到哪些字段。空着回车 = 从剪贴板读取，Ctrl+C 取消：")
        try:
            raw = read_line("  ❯ ").strip()
        except (Exception, KeyboardInterrupt):
            return
        if not raw:
            raw = read_clipboard()
            if raw:
                say("  " + dim("已从剪贴板读取 %d 个字符" % len(raw)))
        if not raw:
            return
        pairs = self.parse_cookie_string(raw)
        if not pairs:
            step_fail("没解析出 cookie", "格式应该像 a=b; c=d")
            self._pause()
            return
        say("  " + dim(_cookie_names_summary(pairs)))
        trial = copy.deepcopy(self.cfg)
        tc = dict(self.cfg.get("cookies") or {})
        tc.update(pairs)
        trial["cookies"] = tc
        cli = MineBBS(trial)
        try:
            html, snap = spin("验证新 Cookie …", lambda: fetch_home(cli))
            cli.sync_cookies()
            # 关键：不管服务端有没有续期 Set-Cookie，都要把用户刚贴的新 Cookie 落盘
            save_config(trial)
            self.cfg = trial
            self.client = cli
            self.snap = snap
            self.err = None
            self._vip_auto_done = False
            step_ok("验证通过并已保存", f"已登录：{snap['username']} · 字段 {len(tc)} 项")
        except WafBlocked:
            self.err = "waf"
            step_fail("还是被 WAF 拦", "需要带上新过验证的 sl_jwt_session / sl-session")
        except NotLoggedIn:
            self.err = "login"
            step_fail("Cookie 无效 / 没带上 xf_user")
        except Exception as e:  # noqa
            step_fail("出错了", str(e)[:40])
        self._pause()

    @staticmethod
    def parse_cookie_string(raw):
        """把整串 Cookie（可带「Cookie:」前缀、分号或换行分隔）解析成字典。"""
        pairs = {}
        raw = re.sub(r"^\s*cookie\s*:\s*", "", raw, flags=re.I)
        for part in re.split(r"[;\n]", raw):
            part = part.strip()
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k and len(k) < 64:
                pairs[k] = v
        return pairs

    # ---- 动作：设置 ------------------------------------------------------
    def action_settings(self):
        """菜单 08：常用参数的开关和数值，改完立刻 save_config 落盘。

        分成三组：日常（1-12）、花钱的自动任务（13-16，默认关）、账本/排行（17-18）。
        其余参数直接改 config.json，或用 `python3 minebbs_auto.py config` 看说明。
        """
        while True:
            screen_clear()
            say()
            say("  " + gradient("✦ 偏好设置", GOLD, MINT) + dim("   改完立刻保存"))
            say()
            c = self.cfg
            bk = c.get("bank", {})
            wr = c.get("water_reply", {})
            rp = c.get("red_packet", {})
            dm = c.get("daemon", {})
            on = c.get("online", {})
            vc = c.setdefault("vip", {})
            tc = c.setdefault("transfer", {})
            sc = c.setdefault("shop", {})
            lk = c.setdefault("ledger", {})
            cm = c.setdefault("community", {})
            daily = [
                f"1) 自动存银行     {onoff(bk.get('auto_deposit', True))}",
                f"2) 存银行留零钱   {fg(fmt_money(float(bk.get('deposit_reserve', 0))), GOLD)} 金粒",
                f"3) 水楼回帖       {onoff(wr.get('enabled', True))}" + dim(f"  每天最多 {wr.get('daily_max', 1)} 帖"),
                f"4) 红包巡检       {onoff(rp.get('enabled', True))}",
                f"5) 每日时间窗     {fg(str(dm.get('window_start', '07:30')) + ' ~ ' + str(dm.get('window_end', '11:30')), GOLD)}",
                f"6) 随机延时上限   {fg(str(c.get('random_delay_max', 0)), GOLD)} 秒",
                f"7) 水楼回帖间隔   {fg(str(wr.get('min_gap_hours', 4)), GOLD)} 小时",
                f"8) 红包巡检间隔   {fg(str(dm.get('scan_min_minutes', 45)) + '~' + str(dm.get('scan_max_minutes', 110)), GOLD)} 分钟",
                f"9) 每轮最多查帖   {fg(str(rp.get('max_threads_per_scan', 16)), GOLD)} 个",
                f"10) 静默时段      {fg(str(dm.get('quiet_start', '00:30')) + ' ~ ' + str(dm.get('quiet_end', '07:00')), GOLD)}",
                f"11) 在线挂机      {onoff(on.get('enabled', True))}"
                + (dim("  一直在线" if online_mode(c) == "always" else "  按计划")
                   if on.get("enabled", True) else ""),
                f"12) 单轮巡检上限  {fg(str(rp.get('scan_timeout_seconds', 60)), GOLD)} 秒",
            ]
            auto_rows = [
                f"13) VIP 自动续费  {onoff(vc.get('auto_renew', False))}"
                + dim(f"  剩≤{vc.get('renew_days_before', 2)}天 · 约{vc.get('cost_gold', 1000)}金粒"),
                f"14) 自动转账      {onoff(tc.get('auto_enabled', False))}"
                + dim(f"  {tc.get('amount', 0)}金粒 × {tc.get('max_per_day', 1)}次/天"),
                f"15) 自动顶贴      {onoff(sc.get('enabled', False) and sc.get('auto_bump', False))}"
                + dim(f"  商品#{sc.get('bump_item_id', 17)} · 预算{sc.get('bump_budget_per_day', 100)}/天"),
                f"16) 自动高亮      {onoff(sc.get('enabled', False) and sc.get('auto_highlight', False))}"
                + dim(f"  商品#{sc.get('highlight_item_id', 9)} · 预算{sc.get('highlight_budget_per_day', 500)}/天"),
            ]
            data_rows = [
                f"17) 账本翻页数    {fg(str(lk.get('max_pages', 3)), GOLD)} 页",
                f"18) 查排名翻页    {fg(str(cm.get('rank_max_pages', 6)), GOLD)} 页",
            ]
            say(hbox("日常", daily))
            say(hbox("自动任务（会花金粒，默认关）", auto_rows))
            say(hbox("账本 / 排行", data_rows))
            say()
            say("  " + dim("13-16 打开后会真实花金粒；收款人/主题列表改 config.json"))
            say("  " + dim("更多参数：python3 minebbs_auto.py config"))
            say()
            say("  输入要改的编号（回车返回）")
            try:
                choice = read_line("  ❯ ").strip()
            except (Exception, KeyboardInterrupt):
                return
            if choice == "1":
                bk["auto_deposit"] = not bk.get("auto_deposit", True)
                save_config(c)
            elif choice == "2":
                try:
                    v = float(read_line("  留多少零钱（0 = 全存）：").strip() or "0")
                    bk["deposit_reserve"] = max(0.0, v)
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "3":
                wr["enabled"] = not wr.get("enabled", True)
                save_config(c)
            elif choice == "4":
                rp["enabled"] = not rp.get("enabled", True)
                save_config(c)
            elif choice == "5":
                s = read_line("  例如 07:30 11:30 ：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2:
                    ws, we = normalize_hhmm(parts[0]), normalize_hhmm(parts[1])
                    if ws and we and ws != we:
                        dm["window_start"], dm["window_end"] = ws, we
                        save_config(c)
                    else:
                        step_fail("时间不对", "要 HH:MM，且在 00:00~23:59 之间")
                        self._pause()
                else:
                    step_fail("格式不对", "例如：07:30 11:30")
                    self._pause()
            elif choice == "6":
                try:
                    v = int(float(read_line("  随机延时上限（秒，0~3600）：").strip() or "0"))
                    c["random_delay_max"] = max(0, min(3600, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "7":
                try:
                    v = float(read_line("  两次水楼回帖至少隔几小时：").strip() or "4")
                    wr["min_gap_hours"] = max(0.0, v)
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "8":
                s = read_line("  巡检间隔（分钟，如 45 110）：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2 and all(p.isdigit() for p in parts) and int(parts[0]) <= int(parts[1]):
                    dm["scan_min_minutes"], dm["scan_max_minutes"] = int(parts[0]), int(parts[1])
                    save_config(c)
                else:
                    step_fail("格式不对", "两个数字，前小后大，例如 45 110")
                    self._pause()
            elif choice == "9":
                try:
                    v = int(float(read_line("  每轮最多检查几个帖子（1~60）：").strip() or "16"))
                    rp["max_threads_per_scan"] = max(1, min(60, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "10":
                s = read_line("  静默时段，如 00:30 07:00：").strip().replace("-", " ").replace("~", " ")
                parts = s.split()
                if len(parts) == 2:
                    qs, qe = normalize_hhmm(parts[0]), normalize_hhmm(parts[1])
                    if qs and qe:
                        dm["quiet_start"], dm["quiet_end"] = qs, qe
                        save_config(c)
                    else:
                        step_fail("时间不对", "要 HH:MM，且在 00:00~23:59 之间")
                        self._pause()
            elif choice == "11":
                on["enabled"] = not on.get("enabled", True)
                save_config(c)
            elif choice == "12":
                try:
                    v = int(float(read_line("  单轮巡检最多多少秒（5~600，0 = 不限）：").strip() or "60"))
                    rp["scan_timeout_seconds"] = 0 if v <= 0 else max(5, min(600, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "13":
                if not vc.get("auto_renew", False):
                    cost = vc.get("cost_gold", 1000)
                    reserve = vc.get("min_gold_reserve", 100)
                    msg = ("开启后：启动/每日开头检查，剩 ≤ %s 天且有购买入口时自动花约 %s 金粒续费，"
                           "钱包保留 ≥ %s 金粒。确定开启？" % (vc.get("renew_days_before", 2), cost, reserve))
                    if not ask_yn(msg, False):
                        continue
                    vc["auto_renew"] = True
                    self._vip_auto_done = False
                else:
                    vc["auto_renew"] = False
                save_config(c)
            elif choice == "14":
                if not tc.get("auto_enabled", False):
                    rec = tc.get("recipients") or []
                    amt = tc.get("amount") or 0
                    if not rec or float(amt or 0) <= 0:
                        step_fail("先配置收款人和金额", "改 config.json 的 transfer.recipients / transfer.amount")
                        self._pause()
                        continue
                    msg = "开启后每日流程开头会给 %s 转 %s 金粒（每天最多 %s 次）。确定开启？" % (
                        "、".join(map(str, rec[:3])), amt, tc.get("max_per_day", 1))
                    if not ask_yn(msg, False):
                        continue
                    tc["auto_enabled"] = True
                else:
                    tc["auto_enabled"] = False
                save_config(c)
            elif choice == "15":
                cur_on = bool(sc.get("enabled", False) and sc.get("auto_bump", False))
                if not cur_on:
                    if not sc.get("bump_threads"):
                        step_fail("先配置要顶的主题", "改 config.json 的 shop.bump_threads（主题 URL 或 slug）")
                        self._pause()
                        continue
                    msg = "开启后会自动买顶贴卡（约 %s 金粒/张，每日预算 %s）并使用。确定开启？" % (
                        sc.get("bump_item_cost", 100), sc.get("bump_budget_per_day", 100))
                    if not ask_yn(msg, False):
                        continue
                    sc["enabled"] = True
                    sc["auto_bump"] = True
                else:
                    sc["auto_bump"] = False
                    if not sc.get("auto_highlight", False):
                        sc["enabled"] = False
                save_config(c)
            elif choice == "16":
                cur_on = bool(sc.get("enabled", False) and sc.get("auto_highlight", False))
                if not cur_on:
                    if not sc.get("highlight_threads"):
                        step_fail("先配置要高亮的主题", "改 config.json 的 shop.highlight_threads")
                        self._pause()
                        continue
                    msg = "开启后会自动买高亮卡（约 %s 金粒/张，每日预算 %s）并使用。确定开启？" % (
                        sc.get("highlight_item_cost", 500), sc.get("highlight_budget_per_day", 500))
                    if not ask_yn(msg, False):
                        continue
                    sc["enabled"] = True
                    sc["auto_highlight"] = True
                else:
                    sc["auto_highlight"] = False
                    if not sc.get("auto_bump", False):
                        sc["enabled"] = False
                save_config(c)
            elif choice == "17":
                try:
                    v = int(float(read_line("  统计账本时最多翻几页（1~30）：").strip() or "3"))
                    lk["max_pages"] = max(1, min(30, v))
                    save_config(c)
                except ValueError:
                    pass
            elif choice == "18":
                try:
                    v = int(float(read_line("  查我的排名最多翻几页（1~30）：").strip() or "6"))
                    cm["rank_max_pages"] = max(1, min(30, v))
                    save_config(c)
                except ValueError:
                    pass
            else:
                return

    # ---- 暂停 ------------------------------------------------------------
    def _pause(self):
        """「按回车返回」小暂停；Ctrl+C 也当返回处理。"""
        say()
        say("  " + dim("按回车返回 …"))
        try:
            read_line()
        except (Exception, KeyboardInterrupt):
            pass

    # ---- 主循环 ----------------------------------------------------------
    def loop(self):
        """主循环入口：进入终端 raw 模式后运行主界面，退出时恢复终端属性。"""
        with raw_terminal():
            return self._loop_impl()

    def _loop_impl(self):
        """主循环实现：绘制主菜单、等待按键并分发菜单动作。

        行为：
            - 每次循环先调用 draw() 画一帧；
            - 有 Cookie 时按 ui.live_refresh_seconds 计算静默刷新时刻，
              到期后 refresh_quietly() 再重画，不按 refresh_seconds 空转重画；
            - q / esc 退出；↑↓ 或 k / j 移动菜单；1-9 直达对应菜单项并执行；
              r 重新 bootstrap 拉取最新数据；
            - 每个动作返回后重新读取轮询与刷新间隔。
        整个循环期间终端保持 raw，需要读整行的提示通过 read_line() 临时恢复
        回显与行缓冲。
        """
        self.bootstrap()
        if self.err == "no_cookie":
            if first_run_wizard(self):
                self.bootstrap()
        idx = 0

        def timing():
            """读取主循环轮询间隔与静默刷新间隔（秒），并套用最小值保护。"""
            ui_cfg = self.cfg.get("ui") or {}
            return (max(0.2, float(ui_cfg.get("refresh_seconds", 5) or 5)),
                    max(0.0, float(ui_cfg.get("live_refresh_seconds", 60) or 0)))

        refresh, live = timing()
        while True:
            self.draw(idx)
            key = None
            try:
                while True:
                    wait = refresh
                    if live > 0 and self.cfg.get("cookies"):
                        remain = live - (time.time() - (self.last_live or 0))
                        if remain <= 0:
                            self.refresh_quietly()
                            break
                        wait = min(refresh, remain)
                    key = read_key(timeout=wait)
                    if key is not None:
                        break
            except KeyboardInterrupt:
                break
            if key is None:
                continue
            if key in ("q", "esc"):
                break
            if key == "k":
                key = "up"
            elif key == "j":
                key = "down"
            if key.isdigit() and 1 <= int(key) <= len(MENU):
                idx = int(key) - 1
                key = "enter"
            if key == "up":
                idx = (idx - 1) % len(MENU)
            elif key == "down":
                idx = (idx + 1) % len(MENU)
            elif key == "r":
                self.bootstrap()
                self.last_live = time.time()
            elif key == "enter":
                if idx == 0:
                    self.action_run_all()
                elif idx == 1:
                    self.action_scan()
                elif idx == 2:
                    self.action_water()
                elif idx == 3:
                    self.action_overview()
                elif idx == 4:
                    self.action_daemon()
                elif idx == 5:
                    self.action_online()
                elif idx == 6:
                    self.action_cookie()
                    self.last_live = time.time()
                elif idx == 7:
                    self.action_settings()
                elif idx == 8:
                    break
                refresh, live = timing()
        screen_clear()
        say()
        say("  " + fg("👋", GOLD) + " 下次见 —— 金粒会自己长大的。")
        say()
