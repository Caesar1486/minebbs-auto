def cmd_withdraw(args):
    """`withdraw 100` / `withdraw --all`：从银行取款回钱包。

    参数：
        args.amount: 取款金额；args.all 为 True 时取当前存款的整数部分。
        args.dry_run: 只解析银行页和取款表单并检查金额，不提交。
        args.yes: 确认提交；未带 --yes 且未带 --dry-run 时直接拒绝。
    行为：
        --all 先读银行页取 floor(存款)；--dry-run 不写历史；真正提交后
        record_withdraw() 向 history.jsonl 追加手动记录。
    返回：
        int 退出码：0 成功或跳过，1 参数 / 页面 / 执行失败，2 WAF 拦截。
    """
    cfg = load_config()
    if not args.yes and not args.dry_run:
        say("取款会把银行里的金粒放回钱包；确认请在命令后加 --yes（先用 --dry-run 检查也可以）")
        return 1
    if args.amount is None and not args.all:
        say("写金额或 --all，例如：withdraw 100 --yes / withdraw --all --yes")
        return 1
    if args.amount is not None and args.all:
        say("金额和 --all 二选一")
        return 1
    client = MineBBS(cfg)
    try:
        amount = args.amount
        if args.all:
            st, bh = client.get(bank_page_path(cfg))
            if is_waf(st, bh):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("银行页返回 HTTP %s" % st)
            bank = parse_bank(bh)
            if bank.get("deposit") is None:
                say("✗ 银行页没解析到当前存款")
                return 1
            amount = math.floor(float(bank["deposit"]))
            if amount <= 0:
                say("银行里没有可取的整数金粒（存款 %s）" % fmt_money(bank["deposit"]))
                return 0
        res = spin("取款 %s 金粒 …" % fmt_money(amount),
                   lambda: do_withdraw(client, cfg, amount, check_only=args.dry_run))
        client.sync_cookies()
        if not args.dry_run:
            record_withdraw(amount, res)
        if res.get("skipped"):
            say("跳过：" + str(res.get("reason") or ""))
            return 0
        if args.dry_run:
            say("✓ " + str(res.get("reason") or "检查通过"))
            say("  存款 %s · 钱包 %s（未提交）" % (fmt_money(res.get("deposit_before")), fmt_money(res.get("wallet_before"))))
            return 0
        say("✓ 已取款 %s 金粒 · 存款 %s → %s · 钱包 %s" % (
            fmt_money(res.get("withdrawn")), fmt_money(res.get("deposit_before")),
            fmt_money(res.get("deposit_after")), fmt_money(res.get("wallet_after"))))
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except ValueError as e:
        say("✗ " + str(e))
        return 1
    except Exception as e:  # noqa
        say(f"✗ 取款失败：{e}")
        return 1


def cmd_ledger(args):
    """`ledger [--pages N] [--csv] [--out 路径] [--json]`：金粒流水账本。

    翻取 /credits/transactions/ 至多 N 页（默认 ledger.max_pages），用
    summarize_ledger() 汇总总收入、总支出、净增、今日 / 本月、按事件与资源
    销售统计；--csv 时导出到 exports/ 或 --out 指定路径；--json 直接输出
    汇总、原始流水与 CSV 路径。返回 0 成功，2 WAF 拦截，1 其他错误。
    """
    cfg = load_config()
    client = MineBBS(cfg)
    try:
        rows = spin("翻金粒流水 …", lambda: fetch_transactions(client, cfg, max_pages=args.pages))
        client.sync_cookies()
        summ = summarize_ledger(rows, cfg)
        csv_path = None
        if args.csv:
            csv_path = export_ledger_csv(rows, cfg, args.out or None)
        if args.json:
            say(json.dumps({"summary": summ, "rows": rows, "csv": csv_path}, ensure_ascii=False, indent=2))
            return 0
        say("金粒账本：共 %d 条金粒流水" % summ["count"])
        say("  收入 %s · 支出 %s · 净 %+.2f" % (fmt_money(summ["total_in"]), fmt_money(summ["total_out"]), summ["net"]))
        say("  今日 +%s / -%s · 本月 +%s / -%s" % (
            fmt_money(summ["today_in"]), fmt_money(summ["today_out"]),
            fmt_money(summ["month_in"]), fmt_money(summ["month_out"])))
        if summ["by_event"]:
            say()
            say("按事件（前 8 个）：")
            for e in summ["by_event"][:8]:
                say("  %-12s %3d 笔  净 %+.2f" % (str(e["event"])[:12], e["count"], e["total"]))
        if summ["sales"]:
            say()
            say("资源销售（前 6 个）：")
            for x in summ["sales"][:6]:
                say("  %-24s %2d 笔  +%.2f 金粒" % (str(x["name"])[:24], x["count"], x["revenue"]))
        say()
        say("最近 7 天净收入：" + "  ".join(
            "%s %+.2f" % (d["date"][5:], d["net"]) for d in summ["recent7"]))
        if csv_path:
            say("已导出 CSV：" + csv_path)
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_rank(args):
    """`rank [--key brcb] [--me] [--json]`：查看排行榜或自己的排名。

    未指定 --key 时拉取全部配置榜单；带 --me 但未指定 --key 时优先选
    brcb（金粒榜），否则取返回的第一张榜，再按当前 UID 翻页查找我的排名。
    --json 原样输出 fetch_leaderboard() 的结果。
    """
    cfg = load_config()
    client = MineBBS(cfg)
    uid = cookie_uid(cfg)
    try:
        key = args.key
        res = fetch_leaderboard(client, cfg, rank_key=key, uid=uid if key else None)
        boards = res.get("boards") or {}
        if args.me and not key:
            chosen = "brcb" if "brcb" in boards else (next(iter(boards), None))
            if chosen:
                key = chosen
                res = fetch_leaderboard(client, cfg, rank_key=key, uid=uid)
        client.sync_cookies()
        if args.json:
            say(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if not boards:
            say("排行榜页没解析到榜单（可能页面改版或被限制）")
        for k, b in boards.items():
            say("%s（key=%s）" % (b.get("title") or k, k))
            for it in b.get("top", []):
                mark = "  ← 我" if uid and int(it.get("uid") or 0) == int(uid) else ""
                say("  #%-2d %-18s %s%s" % (it.get("rank", 0), str(it.get("name") or "")[:18],
                                            it.get("value") or "", mark))
        if key:
            my = res.get("my_rank")
            if my:
                say()
                say("我的 %s 排名：第 %s 名 · %s" % (my.get("title") or key, my.get("rank"), my.get("value") or ""))
            else:
                say()
                say("我的排名：" + (res.get("reason") or "没找到"))
        elif args.me and not uid:
            say("没从 Cookie 里读出 UID，没法查自己排名")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_vip(args):
    """`vip [--auto on|off] [--plan 套餐|升级ID] [--renew [--force] [--dry-run] --yes]`：VIP 状态与续费。

    --renew 不带 --dry-run 时会把手动续费结果写入 history.jsonl。
    """
    cfg = load_config()
    vc = cfg.setdefault("vip", {})
    if args.auto:
        vc["auto_renew"] = (args.auto == "on")
        save_config(cfg)
        say("VIP 自动续费：" + ("已开启" if vc["auto_renew"] else "已关闭") + "（配置已保存）")
    client = MineBBS(cfg)
    try:
        path = str(vc.get("upgrades_path") or "/account/upgrades")
        st, html = client.get(path)
        if is_waf(st, html):
            raise WafBlocked()
        if st >= 400:
            raise RuntimeError("兑换页返回 HTTP %s" % st)
        vip = parse_vip(html)
        rem = vip_reminder(vip, cfg)
        if args.json and not args.renew:
            say(json.dumps({"vip": vip, "reminder": rem, "auto_renew": vc.get("auto_renew", False)},
                           ensure_ascii=False, indent=2))
            client.sync_cookies()
            return 0
        say("VIP 状态：" + ("有效" if vip.get("active") else ("已过期" if vip.get("expired") else "未开通/没读到")))
        if vip.get("name"):
            say("  会员：" + vip["name"])
        if vip.get("expires_text"):
            days = vip.get("days_left")
            say("  到期：%s%s" % (vip["expires_text"], ("（剩 %d 天）" % days) if days is not None else ""))
        opts = vip.get("options") or []
        pref = getattr(args, "plan", None) or vc.get("preferred_plan")
        sel = pick_vip_option(vip, preferred=pref) if opts else None
        if len(opts) > 1:
            say("  可选套餐（%d 个）：" % len(opts))
            for o in opts:
                mark = "●" if sel is not None and o.get("name") == sel.get("name") \
                    and o.get("upgrade_id") == sel.get("upgrade_id") else "○"
                tags = []
                if o.get("purchased") or o.get("expires_ts") is not None:
                    tags.append("当前")
                if o.get("purchase_url"):
                    tags.append("可购")
                elif o.get("catalog"):
                    tags.append("公告价")
                else:
                    tags.append("无购买入口")
                say("    %s %s · %s · %s" % (
                    mark, o.get("name") or "未命名套餐", _vip_option_price_text(o), " / ".join(tags)))
        elif vip.get("cost") is not None:
            sel_price = _vip_option_price_text(sel) if sel else ""
            if not sel_price:
                sel_price = "%s 金粒/月" % fmt_money(vip["cost"])
            say("  续费价：" + sel_price)
        say("  页面有续费入口：" + ("是" if vip.get("renewable") else "否（到期后才出现）"))
        say("  自动续费：" + ("开启" if vc.get("auto_renew", False) else "关闭"))
        if rem:
            say("  提醒：" + rem)
        if args.renew:
            if not args.yes and not args.dry_run:
                say("续费会花金粒；确认请加 --yes（或先用 --dry-run 检查）")
                return 1
            r = spin("尝试续费 VIP …", lambda: do_vip_renew(
                client, cfg, force=args.force, dry_run=args.dry_run,
                option=(getattr(args, "plan", None) or None)))
            client.sync_cookies()
            if not args.dry_run:
                record_vip_renew(r, getattr(args, "plan", None) or "", r.get("cost"))
            if args.json:
                say(json.dumps(r, ensure_ascii=False, indent=2))
                return 0
            if args.dry_run and r.get("would_renew"):
                say("✓ 可以续费：%s（dry-run，未提交）" % r.get("purchase_url"))
                return 0
            if r.get("renewed"):
                say("✓ 续费成功：" + str(r.get("reason") or ""))
                return 0
            say("跳过/未续费：" + str(r.get("reason") or ""))
            return 0 if r.get("skipped") else 1
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_shop(args):
    """工具商店命令行入口。

    子命令：
      - list：读取 /tool-shop/，列出商品名称、价格、库存与售罄状态；
      - inventory：读取 /tool-shop/inventory/，列出背包道具、数量与到期时间；
      - cart：读取 /tool-shop/checkout，列出购物车条目、总金额与钱包；
      - clear：调用 remove_cart_items() 清空购物车；
      - buy <id> [--quantity N] [--yes]：不带 --yes 时只做只读预检并显示
        价格 / 数量 / 余额不足或不可售原因，带 --yes 才执行真实加购与结算。

    退出码：0 成功；1 未购买 / 购买失败 / 参数错误；2 被 WAF 拦截。
    --json 输出解析或购买结果的原始字典，便于脚本处理。
    """
    cfg = load_config()
    act = args.action or "list"
    client = MineBBS(cfg)
    try:
        if act in ("list", "inventory", "cart"):
            # 三个只读子命令各自对应一个页面路径，统一做 WAF 与 HTTP 状态检查。
            if act == "list":
                path = "/tool-shop/"
            elif act == "inventory":
                path = "/tool-shop/inventory/"
            else:
                path = "/tool-shop/checkout"
            st, html = client.get(path)
            if is_waf(st, html):
                raise WafBlocked()
            if st >= 400:
                raise RuntimeError("页面返回 HTTP %s" % st)
            if act == "list":
                # 商品列表：名称、单价、库存、销量与状态。
                items = parse_shop_items(html)
                if args.json:
                    say(json.dumps(items, ensure_ascii=False, indent=2))
                    return 0
                say("工具商店（%d 件）：" % len(items))
                for it in items:
                    price = ("%g %s" % (it["price"], it["currency"])) if it.get("price") is not None \
                        else (it.get("status") or "暂不可购买")
                    extra = []
                    if it.get("stock"):
                        extra.append("库存 " + it["stock"])
                    if it.get("sold"):
                        extra.append("销量 " + it["sold"])
                    say("  #%-3s %-22s %s%s" % (it["id"], str(it.get("title") or "")[:22], price,
                                                ("  " + " · ".join(extra)) if extra else ""))
            elif act == "inventory":
                # 背包列表：数量字段为空时显示 ?，不猜测具体数量。
                inv = parse_inventory(html)
                if args.json:
                    say(json.dumps(inv, ensure_ascii=False, indent=2))
                    return 0
                if not inv:
                    say("背包是空的（或页面结构读不出来）")
                else:
                    say("背包（%d 件）：" % len(inv))
                    for it in inv:
                        extra = []
                        if it.get("expiry"):
                            extra.append("到期 " + it["expiry"])
                        say("  #%-3s %s x%s%s" % (it.get("id"), it.get("title"),
                                                   it.get("count") or "?",
                                                   ("  " + " · ".join(extra)) if extra else ""))
            else:
                # 购物车：逐项显示商品、数量、金额与规格，再显示合计与钱包。
                cart = parse_shop_checkout(html)
                if args.json:
                    say(json.dumps(cart, ensure_ascii=False, indent=2))
                    return 0
                if not cart["items"]:
                    say("购物车是空的")
                    return 0
                say("购物车（%d 件）：" % cart["count"])
                for it in cart["items"]:
                    if it.get("amount") is not None:
                        price = "%s %s" % (fmt_money(it["amount"]), it.get("currency") or "")
                    else:
                        price = "?"
                    extra = (" · " + it["variant"]) if it.get("variant") else ""
                    say("  #%-3s %s x%d  %s%s" % (
                        it.get("id"), it.get("title"), it.get("quantity") or 1, price, extra))
                if cart.get("total"):
                    say("总金额：" + " + ".join(
                        "%s %s" % (fmt_money(v), k) for k, v in cart["total"].items()))
                if cart.get("wallet"):
                    say("钱包：" + " · ".join(
                        "%s %s" % (k, fmt_money(v)) for k, v in cart["wallet"].items()))
            return 0
        if act == "clear":
            # 清空购物车传 keys=None；返回 ok=False 时退出码为 1。
            r = remove_cart_items(client, None)
            client.sync_cookies()
            if args.json:
                say(json.dumps(r, ensure_ascii=False, indent=2))
                return 0 if r.get("ok") else 1
            say(("✓ " if r.get("ok") else "✗ ") + str(r.get("message") or ""))
            return 0 if r.get("ok") else 1
        if act == "buy":
            if not args.item_id:
                say("用 shop buy <商品ID> [--quantity N] --yes")
                return 1
            raw_qty = getattr(args, "quantity", 1)
            try:
                qty = int(raw_qty if raw_qty is not None else 1)
            except (TypeError, ValueError):
                say("✗ 数量要是正整数")
                return 1
            if qty < 1:
                say("✗ 数量要大于等于 1")
                return 1
            # 不带 --yes 只做预检：输出商品名、数量、总价，以及不可售或余额不足
            # 的原因；不打开购买页、不提交任何 POST，统一返回 1 提醒需要确认。
            if not args.yes:
                r = do_buy_item(client, cfg, args.item_id, confirm=False, quantity=qty)
                cost = r.get("cost")
                if cost is None:
                    cost = r.get("price")
                price_txt = ("%s %s" % (fmt_money(cost), r.get("currency") or "")) if cost is not None else "?"
                if qty > 1 and r.get("price") is not None:
                    price_txt += "（%s × %d）" % (fmt_money(r["price"]), qty)
                say("要买的是：%s · 数量 %d · 价格 %s" % (
                    r.get("item") or ("商品 %s" % args.item_id), qty, price_txt))
                if r.get("stock"):
                    say("库存：" + str(r["stock"]))
                if r.get("available") is False:
                    say("当前不可购买：已售罄或已下架")
                elif r.get("stock_ok") is False:
                    say(str(r.get("message") or "库存不足"))
                elif r.get("balance_ok") is False:
                    say(str(r.get("message") or "余额不足"))
                else:
                    group = str(r.get("group") or "").strip()
                    if group and group not in ("无限制", "不限"):
                        say("注意：该道具仅限「%s」购买，无权限时结算会失败" % group)
                    limit = str(r.get("limit") or "").strip()
                    if limit:
                        say("限购：" + limit)
                    say("确认购买请加 --yes；会先加入购物车，再到付款台提交购买并从余额扣款")
                return 1
            # 带 --yes 才执行真实购买；do_buy_item 内部按「详情 → 加购 →
            # 付款台结算 → 背包 / 钱包核验」执行，并返回可读的 message。
            r = spin("购买商品 #%s …" % args.item_id,
                     lambda: do_buy_item(client, cfg, args.item_id, confirm=True, quantity=qty))
            client.sync_cookies()
            record_shop_buy(r, args.item_id, qty)
            if args.json:
                say(json.dumps(r, ensure_ascii=False, indent=2))
                return 0 if r.get("ok") else 1
            say(("✓ " if r.get("ok") else "✗ ") + str(r.get("message") or ""))
            return 0 if r.get("ok") else 1
        say("未知动作：" + act)
        return 1
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_transfer(args):
    """`transfer <用户名> <金额> [--message ...] [--yes]`：转金粒给站内用户。

    每次 --yes 转账无论成功失败都会记入 history.jsonl。
    """
    cfg = load_config()
    if not args.yes:
        say("转账会真实扣金粒；确认请在命令后加 --yes")
        return 1
    client = MineBBS(cfg)
    try:
        r = spin("给 %s 转账 …" % args.user, lambda: do_transfer(
            client, cfg, args.user, args.amount, message=args.message, confirm=True))
        client.sync_cookies()
        record_transfer(args.user, args.amount, r)
        if args.json:
            say(json.dumps(r, ensure_ascii=False, indent=2))
            return 0 if r.get("ok") else 1
        say(("✓ " if r.get("ok") else "✗ ") + str(r.get("message") or ""))
        return 0 if r.get("ok") else 1
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except ValueError as e:
        say("✗ " + str(e))
        return 1
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_community(args):
    """`community [--json]`：看提醒、私信、我的资源。"""
    cfg = load_config()
    client = MineBBS(cfg)
    try:
        data = spin("拉社区动态 …", lambda: fetch_community(client, cfg))
        client.sync_cookies()
        if args.json:
            say(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        say("未读提醒：%d 条" % len(data.get("alerts") or []))
        for a in data.get("alerts") or []:
            say("  · " + str(a.get("title") or a.get("text") or a)[:60])
        if data.get("errors", {}).get("alerts"):
            say("  （提醒页：" + data["errors"]["alerts"] + "）")
        say("私信：%d 条" % len(data.get("dms") or []))
        for d in data.get("dms") or []:
            say("  · " + str(d.get("title") or d.get("from") or d)[:60])
        if data.get("errors", {}).get("dms"):
            say("  （私信页：" + data["errors"]["dms"] + "）")
        res = data.get("resources") or []
        say("我的资源：%d 个" % len(res))
        for r in res[:20]:
            say("  · " + str(r.get("title") or "")[:40])
        if data.get("errors", {}).get("resources"):
            say("  （资源页：" + data["errors"]["resources"] + "）")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_report(args):
    """`report [--days 7] [--offline] [--save] [--json]`：最近 N 天收支与执行周报。

    参数：
        args.days: 统计窗口天数，钳制在 1–90，默认 7；
        args.offline: 只读 history.jsonl 与本地状态，不联网拉流水；
        args.save: 把文本周报写入 exports/ 并返回路径；
        args.json: 输出结构化 JSON。
    统计口径：
        每日流程只统计没有 kind=manual 的记录；手动买商品 / VIP 续费 / 转账 /
        取款按 action 分开汇总成功次数、失败次数与金额，取款按次数和合计
        金额展示；联网时额外合并金粒流水并按币种汇总。
    返回：
        0 输出成功；联网拉取失败时按命令实现返回对应非零退出码。
    """
    cfg = load_config()
    days = max(1, min(90, int(args.days or 7)))
    now = time.time()
    since = now - days * 86400
    recs = load_history(5000)
    picked = []
    for r in recs:
        ts0 = r.get("ts")
        try:
            if ts0 is not None and float(ts0) >= since:
                picked.append(r)
            elif ts0 is None and str(r.get("date") or "") >= time.strftime("%Y-%m-%d", time.localtime(since)):
                picked.append(r)
        except (TypeError, ValueError):
            continue
    # history.jsonl 同时保存每日流程记录（无 kind）和手动操作记录
    # （kind="manual"）；周报只把前者算作每日流程执行次数。
    runs = [r for r in picked if r.get("kind") != "manual"]
    manual = [r for r in picked if r.get("kind") == "manual"]
    manual_ok = [r for r in manual if r.get("ok")]
    manual_fail = [r for r in manual if not r.get("ok")]
    shop_ok = [r for r in manual_ok if r.get("action") == "shop_buy"]
    vip_ok = [r for r in manual_ok if r.get("action") == "vip_renew"]
    tr_ok = [r for r in manual_ok if r.get("action") == "transfer"]
    wd_ok = [r for r in manual_ok if r.get("action") == "withdraw"]
    wd_total = sum(float(r.get("amount") or 0) for r in wd_ok)
    lines = []
    lines.append("MineBBS 金粒管家 v%s · 最近 %d 天周报" % (VERSION, days))
    lines.append("生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)))
    lines.append("")
    lines.append("每日流程：执行 %d 次 · 签到 %d 天 · 水楼 %d 次 · 红包 %d 个（+%.2f 金粒）" % (
        len(runs), sum(1 for r in runs if r.get("signed")),
        sum(1 for r in runs if r.get("water") and (r.get("water") or {}).get("ok")),
        sum(len(r.get("red_claimed") or []) for r in runs),
        sum(float(r.get("red_earned") or 0) for r in runs)))
    lines.append("自动存银行：累计 %.2f 金粒 · VIP 自动续费 %d 次 · 自动转账 %d 次" % (
        sum(float(r.get("deposited") or 0) for r in runs),
        sum(1 for r in runs if r.get("vip_renewed")),
        sum(1 for r in runs if r.get("transferred"))))
    lines.append("手动操作：共 %d 次（成功 %d · 失败 %d）" % (
        len(manual), len(manual_ok), len(manual_fail)))
    lines.append("  购物 %d 次（%s） · VIP 续费 %d 次（%s） · 转账 %d 次（%s） · 取款 %d 次（合计 %s 金粒）" % (
        len(shop_ok), _manual_spend_text(shop_ok),
        len(vip_ok), _manual_spend_text(vip_ok),
        len(tr_ok), _manual_spend_text(tr_ok),
        len(wd_ok), fmt_money(wd_total)))
    data = {"days": days, "runs": len(runs), "generated": now,
            "manual": {
                "count": len(manual), "ok": len(manual_ok), "failed": len(manual_fail),
                "shop_buy": len(shop_ok), "vip_renew": len(vip_ok),
                "transfer": len(tr_ok), "withdraw": len(wd_ok),
            }}
    if not args.offline:
        client = MineBBS(cfg)
        try:
            html, snap = fetch_home(client)
            lines.append("")
            lines.append("当前账户：%s · 钱包 %s 金粒 · 签到 %s · 累计 %s 次" % (
                snap.get("username") or "", fmt_money(snap.get("wallet")),
                "今日已签" if snap.get("signed") else "今日未签", snap.get("sign_count") or "?"))
            data["wallet"] = snap.get("wallet")
            rows = fetch_transactions(client, cfg)
            summ = summarize_ledger(rows, cfg)
            lines.append("账本（最近 %d 条金粒流水）：收入 %.2f · 支出 %.2f · 净 %+.2f" % (
                summ["count"], summ["total_in"], summ["total_out"], summ["net"]))
            lines.append("  今日净 %+.2f · 本月净 %+.2f" % (
                summ["today_in"] - summ["today_out"], summ["month_in"] - summ["month_out"]))
            if summ["sales"]:
                top = summ["sales"][0]
                lines.append("  最畅销资源：%s（%d 笔，+%.2f 金粒）" % (top["name"], top["count"], top["revenue"]))
            lines.append("  最近 7 天净收入：" + " ".join(
                "%s %+.2f" % (d["date"][5:], d["net"]) for d in summ["recent7"]))
            data["ledger"] = summ
            client.sync_cookies()
        except WafBlocked:
            lines.append("")
            lines.append("（联网部分被 WAF 拦住，只统计了本地历史；更新 cookie 后重试）")
            data["error"] = "waf"
        except Exception as e:  # noqa
            lines.append("")
            lines.append("（联网部分失败：%s；只统计了本地历史）" % str(e)[:50])
            data["error"] = str(e)[:80]
    text = "\n".join(lines)
    if args.json:
        say(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        say(text)
    if args.save:
        d = str((cfg.get("ledger") or {}).get("export_dir") or "exports")
        if not os.path.isabs(d):
            d = os.path.join(APP_DIR, d)
        try:
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "minebbs_report_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
            with open(path, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            say("已保存：" + path)
        except OSError as e:
            say("保存失败：" + str(e))
    return 0


def cmd_history(args):
    """`history [N] [--json]`：查看最近的每日流程与手动操作记录。

    N 限制在 1–200，默认 15；按时间从旧到新显示。每日流程记录汇总签到、
    红包、存银行和水楼结果；kind=manual 记录显示操作类型、成功标记与摘要，
    失败时附上原因。--json 输出 load_history() 的原始记录列表。
    """
    n = getattr(args, "limit", None) or 15
    try:
        n = max(1, min(200, int(n)))
    except (TypeError, ValueError):
        n = 15
    recs = load_history(n)
    if getattr(args, "json", False):
        say(json.dumps(recs, ensure_ascii=False, indent=2))
        return 0
    if not recs:
        say("还没有执行记录（跑一轮 run 或等守护执行后就有了）")
        return 0
    say("最近 %d 条记录（从旧到新）" % len(recs))
    manual_labels = {"shop_buy": "买商品", "vip_renew": "VIP 续费",
                     "transfer": "转账", "withdraw": "取款"}
    for r in recs:
        ts0 = r.get("ts")
        when = fmt_ts(ts0) if ts0 else (r.get("date") or "—")
        if r.get("kind") == "manual":
            label = manual_labels.get(r.get("action"), "手动操作")
            detail = str(r.get("summary") or label)
            if not r.get("ok") and r.get("message"):
                detail += "：" + str(r.get("message"))[:40]
            say("  " + when + "  手动 %s %s %s" % (
                label, "✓" if r.get("ok") else "✗", detail[:60]))
            continue
        parts = []
        if r.get("signed"):
            parts.append("签到 ✓")
        red = float(r.get("red_earned") or 0)
        if red > 0:
            parts.append("红包 +%.2f" % red)
        dep = float(r.get("deposited") or 0)
        if dep > 0:
            line = "存银行 %.2f" % dep
            if r.get("deposit_after") is not None:
                line += " → %.2f" % float(r.get("deposit_after"))
            parts.append(line)
        if r.get("water"):
            parts.append("水楼 ✓")
        if not parts:
            parts.append("无新增")
        say("  " + when + "  " + " · ".join(parts))
    return 0


def cmd_update(args):
    """`update [--check] [--force]`：检查并安装新版本 minebbs_auto.py。

    候选来源由 _update_candidates() 生成：GitHub Release 直链、jsDelivr 精确
    版本节点与 @2 兜底。逐个下载字节内容后，_check_update_payload() 校验
    载荷声明版本与 VERSION 一致；低于当前版本的结果一律丢弃，--force 也不会
    接受旧版本。最终选择版本号最高的候选。
    返回：
        0 已是最新或更新成功；1 检查 / 下载 / 校验失败。命令会更新脚本自身，
        其他文件（配置、状态、安装脚本）保持不变。
    """
    say("当前版本  v" + VERSION)
    raw = None
    ver = ""
    last_err = ""
    best = None
    candidates = _update_candidates()
    for label, url in candidates:
        try:
            data = _http_get_bytes(url, timeout=20, limit=8 * 1024 * 1024)
            v = _check_update_payload(data)
        except Exception as e:  # noqa
            last_err = "%s：%s" % (label, e)
            continue
        if _ver_tuple(v) < _ver_tuple(VERSION):
            # 任何来源都不允许“更新”成更低版本（GitHub 旧 tag / 镜像缓存都一样）
            last_err = "%s 版本 v%s 比当前 v%s 旧" % (label, v, VERSION)
            continue
        if best is None or _ver_tuple(v) > _ver_tuple(best[0]):
            best = (v, data, label)
        if label == "GitHub":
            break
    if best is not None:
        ver, raw, src = best
    if raw is None:
        say("✗ 查不到最新版本：%s" % last_err)
        say("  可以手动重跑安装脚本：curl -fsSL https://raw.githubusercontent.com/%s/main/install.sh | sh" % REPO)
        return 1
    say("最新版本  v" + ver)
    newer = _ver_tuple(ver) > _ver_tuple(VERSION)
    if not newer and not getattr(args, "force", False):
        say("✓ 已经是最新版")
        return 0
    if getattr(args, "check", False):
        say("有新版本可用：v%s → v%s" % (VERSION, ver))
        say("执行更新：python3 minebbs_auto.py update")
        return 0
    try:
        _apply_update(raw, os.path.abspath(__file__))
    except Exception as e:  # noqa
        say("✗ 更新失败：%s" % e)
        say("  旧版本没有动，可以手动重跑安装脚本")
        return 1
    say("✓ 已更新到 v%s" % ver)
    if daemon_status().get("running"):
        say("  守护进程还在跑旧版，重启后生效：python3 minebbs_auto.py daemon stop && python3 minebbs_auto.py daemon start")
    return 0


def cmd_autostart(args):
    """`autostart enable|disable|status`：配置开机自启。

    支持 Windows（计划任务）、Termux:Boot、Linux（systemd 用户服务）、
    macOS（launchd）；其他平台输出手动配置命令。
    """
    act = args.action or "status"
    kind = _autostart_kind()
    if kind == "unsupported":
        if act == "status":
            say("开机自启（手动配置）：未写入系统配置")
        else:
            say("当前平台通过启动脚本或 cron 配置开机自启，把下面的命令加入即可：")
        say("  cd %s && %s minebbs_auto.py daemon start"
            % (shlex.quote(APP_DIR), shlex.quote(sys.executable)))
        return 0 if act == "status" else 1
    label = {
        "schtasks": "Windows 计划任务（登录时）",
        "termux": "Termux:Boot",
        "systemd": "systemd 用户服务",
        "launchd": "launchd",
    }[kind]
    if kind == "schtasks":
        exists = _schtasks_query()
        if act == "status":
            say("开机自启（%s）：%s" % (label, "已配置" if exists else "未配置"))
            say("  任务名  " + AUTOSTART_TASK)
            return 0
        if act == "enable":
            if _schtasks_enable():
                say("✓ 已创建计划任务：" + AUTOSTART_TASK)
                say("  下次登录 Windows 时自动启动守护进程")
                return 0
            say("✗ 自动创建计划任务失败，可在任务计划程序里手动新建：")
            say("  操作：启动程序；触发：登录时")
            say("  程序：%s" % _windows_autostart_command().split('"')[1])
            say("  参数：\"%s\" daemon run" % os.path.abspath(__file__))
            say("  起始位置：%s" % APP_DIR)
            return 1
        if act == "disable":
            if _schtasks_disable() or not exists:
                say("✓ 已关闭开机自启" + ("" if exists else "（本来就没配置）"))
                return 0
            say("✗ 删除计划任务失败，可在任务计划程序里手动删除：" + AUTOSTART_TASK)
            return 1
        say("用法：autostart enable | disable | status")
        return 1
    path = _autostart_path(kind)
    exists = os.path.exists(path)
    if act == "status":
        say("开机自启（%s）：%s" % (label, "已配置" if exists else "未配置"))
        say("  文件  " + path)
        if kind == "systemd" and exists:
            say("  启用  systemctl --user enable --now minebbs-auto")
        return 0
    if act == "enable":
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        except OSError as e:
            say("✗ 创建目录失败：%s" % e)
            return 1
        script = os.path.abspath(__file__)
        if kind == "termux":
            with open(path, "w", encoding="utf-8") as f:
                f.write(_termux_boot_script(APP_DIR))
            os.chmod(path, 0o755)
            say("✓ 已写入 Termux:Boot 启动脚本：" + path)
            say("  装好 Termux:Boot 并打开过一次后，下次开机自动启动守护进程")
        elif kind == "systemd":
            with open(path, "w", encoding="utf-8") as f:
                f.write(_systemd_unit(APP_DIR, sys.executable, script))
            ok = False
            if shutil.which("systemctl"):
                try:
                    subprocess.call(["systemctl", "--user", "daemon-reload"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    ok = subprocess.call(["systemctl", "--user", "enable", "--now", "minebbs-auto.service"]) == 0
                except Exception:
                    ok = False
            say("✓ 已写入 systemd 用户服务：" + path)
            if ok:
                say("  已启用并启动")
            else:
                say("  手动启用：systemctl --user daemon-reload && systemctl --user enable --now minebbs-auto")
        elif kind == "launchd":
            with open(path, "wb") as f:
                f.write(_launchd_plist(script, sys.executable))
            if shutil.which("launchctl"):
                try:
                    subprocess.call(["launchctl", "unload", path],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    subprocess.call(["launchctl", "load", "-w", path])
                except Exception:
                    pass
            say("✓ 已写入 launchd 配置：" + path)
        say("  立即启动一次：python3 minebbs_auto.py daemon start")
        return 0
    if act == "disable":
        if kind == "systemd" and shutil.which("systemctl"):
            try:
                subprocess.call(["systemctl", "--user", "disable", "--now", "minebbs-auto.service"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
        elif kind == "launchd" and shutil.which("launchctl"):
            try:
                subprocess.call(["launchctl", "unload", path],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
        if exists:
            try:
                os.remove(path)
            except OSError as e:
                say("✗ 删除失败：%s" % e)
                return 1
        if kind == "systemd" and shutil.which("systemctl"):
            try:
                subprocess.call(["systemctl", "--user", "daemon-reload"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
        say("✓ 已关闭开机自启" + ("" if exists else "（本来就没配置）"))
        return 0
    say("用法：autostart enable | disable | status")
    return 1


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def ts():
    """返回「YYYY-MM-DD HH:MM:SS」格式的本地时间字符串，用于命令行日志前缀。"""
    return time.strftime("%Y-%m-%d %H:%M:%S")


def cmd_run(args):
    """`run [--jitter] [--no-scan] [--no-water]`：执行一轮每日流程并保存历史。

    --jitter 先随机等待 0~900 秒；--no-scan / --no-water 跳过对应步骤。
    返回 0 成功，2 WAF 拦截，3 登录态失效，1 其他失败。
    """
    cfg = load_config()
    state = load_state()
    if args.jitter:
        mx = int(cfg.get("random_delay_max", 0) or 0)
        if mx > 0:
            d = random.randint(0, mx)
            say(f"[{ts()}] 随机延时 {d} 秒 …")
            time.sleep(d)
    try:
        rep = run_daily(cfg, state, emit=lambda s: say(f"[{ts()}] {s}"),
                        want_scan=not args.no_scan, want_water=not args.no_water)
        save_state(state)
        sign_reward = float((cfg.get("signin") or {}).get("reward", 50) or 0)
        say(f"[{ts()}] 完成 ✓ 签到{' +' + f'{sign_reward:g}' if rep['signed'] else ' 已签'} · "
            f"红包 +{rep['red_earned']:.2f} · 存入 {rep['deposited']:.2f} · "
            f"存款 {fmt_money(rep['deposit_after'])}")
        return 0
    except WafBlocked:
        say(f"[{ts()}] ✗ 被雷池 WAF 拦住：cookie 里的 sl_* 过期了，过一次浏览器验证后更新 cookie。")
        return 2
    except NotLoggedIn:
        say(f"[{ts()}] ✗ 登录态失效：需要更新 cookie。")
        return 3
    except Exception as e:  # noqa
        say(f"[{ts()}] ✗ 出错：{e}")
        return 1


def cmd_scan(args):
    """`scan [--all]`：只执行一轮红包巡检并保存状态，巡检后按配置自动存银行。

    --all 做全量巡检：全部关键词搜索页 + 水区与补充版块历史页，跳过看过的主题，不限帖数
    与时间；普通模式按配置轮换搜索关键词并受单轮上限约束。
    输出翻帖数、领取数与金额；WAF 返回 2，登录失效返回 3。
    """
    cfg = load_config()
    state = load_state()
    full = bool(getattr(args, "all", False))
    try:
        client = MineBBS(cfg)
        label = "全量红包巡检 …" if full else "红包巡检 …"
        prog = {"text": ""}

        def scan_label():
            """返回带当前阶段说明的提示文本，供 spin 刷新显示。"""
            return label + (" " + prog["text"] if prog["text"] else "")

        rr = spin(scan_label, lambda: scan_red_packets(
            client, cfg, state, full=full,
            on_progress=lambda text: prog.__setitem__("text", text)))
        client.sync_cookies()
        save_state(state)
        say(f"翻帖 {rr.get('scanned', 0)} 个 · 领到 {len(rr.get('claimed', []))} 个 · +{rr.get('earned', 0):.2f} 金粒 · 用时 {rr.get('elapsed', 0)}s")
        if rr.get("queued"):
            say(f"队列剩余 {rr['queued']} 个候选，下次巡检继续")
        if rr.get("timed_out"):
            say("到时间上限，自动收工：本轮没有新的红包" if not rr.get("claimed") else "到时间上限，已自动收工")
        for c in rr.get("claimed", []):
            say(f"  +{c['amount']:.2f}  {c['title'][:40]}")
        if (cfg.get("bank") or {}).get("auto_deposit", True):
            try:
                bk = do_deposit(client, cfg)
                client.sync_cookies()
                if bk.get("deposited", 0) > 0:
                    say(f"闲钱存银行 +{bk['deposited']:.2f} · 钱包 {fmt_money(bk.get('wallet_after'))} · 存款 {fmt_money(bk.get('deposit_after'))}")
            except Exception as e:  # noqa
                say(f"闲钱存银行没成：{e}")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_deposit(args):
    """`deposit`：立刻把钱包闲钱按保留零钱设置存进银行（忽略 auto_deposit 开关）。"""
    cfg = load_config()
    client = MineBBS(cfg)
    try:
        bk = spin("把闲钱存进银行 …", lambda: do_deposit(client, cfg, force=True))
        client.sync_cookies()
        if bk.get("deposited", 0) > 0:
            say(f"已存银行 +{bk['deposited']:.2f} 金粒 · 存款 {fmt_money(bk.get('deposit_after'))} · 钱包 {fmt_money(bk.get('wallet_after'))}")
        elif bk.get("wallet_before") is not None:
            reserve = float((cfg.get("bank") or {}).get("deposit_reserve", 0) or 0)
            say(f"钱包 {fmt_money(bk.get('wallet_before'))} 金粒 · 留零钱 {fmt_money(reserve)}，不到 1 金粒可存")
        else:
            say("没存进去：银行页没解析到钱包余额")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_water(args):
    """`water`：只去水楼回一帖（--force 无视每日上限和间隔）。"""
    cfg = load_config()
    state = load_state()
    try:
        client = MineBBS(cfg)
        wr = do_water_reply(client, cfg, state, force=args.force)
        client.sync_cookies()
        save_state(state)
        if wr.get("skipped"):
            say("跳过：" + str(wr.get("reason")))
            return 0
        if wr.get("ok"):
            say(f"✓ 水楼回帖成功：「{wr.get('message')}」")
            return 0
        say("✗ 没发出去：" + str(wr.get("error") or "未知"))
        return 1
    except WafBlocked:
        say("✗ 被 WAF 拦住（更新 cookie）")
        return 2
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_online(args):
    """`online [--beat]`：查看在线挂机状态，或立刻发送一次心跳。

    不带 --beat 时打印开关、模式、计划窗口、当前在线判断、心跳间隔、轮换
    路径与上次 / 下次心跳时间。带 --beat 时调用 do_online_beat()，成功后
    保存 state 并输出访问路径、累计次数与下次时间。
    返回：
        0 成功，1 心跳失败或普通错误，2 WAF 拦截，3 登录态失效。
    """
    cfg = load_config()
    state = load_state()
    on_cfg = cfg.get("online") or {}

    if args.beat:
        try:
            client = MineBBS(cfg)
            bt = spin("在线心跳 …", lambda: do_online_beat(client, cfg, state))
            client.sync_cookies()
            save_state(state)
            if bt.get("ok"):
                say(f"✓ 在线心跳成功：访问 {bt['path']} · 累计 {bt['beats']} 次"
                    f" · 下次 {_fmt_clock(bt['next_beat'])}")
                return 0
            say(f"✗ 在线心跳失败：{bt.get('error') or bt.get('status')}（{bt.get('path')}）")
            return 1
        except WafBlocked:
            say("✗ 被雷池 WAF 拦住：cookie 里的 sl_* 过期了，更新 cookie 再试")
            return 2
        except NotLoggedIn:
            say("✗ 登录态失效：更新 cookie 再试")
            return 3
        except Exception as e:  # noqa
            say(f"✗ 出错：{e}")
            return 1

    enabled = bool(on_cfg.get("enabled", True))
    say("在线挂机：" + ("已开启" if enabled else "已关闭"))
    say("模式：" + ("一直在线（不下线）" if online_mode(cfg) == "always" else "按计划上下线"))
    if online_mode(cfg) == "schedule":
        on_s = float(on_cfg.get("online_minutes", 120) or 120) * 60
        off_s = float(on_cfg.get("offline_minutes", 30) or 30) * 60
        tail = "" if on_cfg.get("repeat", True) else "，下线后今天不再上"
        say(f"计划：每天 {on_cfg.get('start_time', '07:00')} 上线，挂 {_fmt_span(on_s)}，"
            f"休息 {_fmt_span(off_s)} 后再上线{tail}")
    say("当前：" + online_window(cfg)["reason"])
    say(f"心跳：每 {on_cfg.get('heartbeat_min', 3)}~{on_cfg.get('heartbeat_max', 6)} 分钟一次"
        f" · 轮流访问 {' → '.join(str(p) for p in (on_cfg.get('paths') or ['/']))}")
    say(f"上次心跳：{fmt_ts(state.get('online_last'))} · 累计 {int(state.get('online_beats') or 0)} 次")
    if enabled:
        say("下次心跳：" + _fmt_clock(state.get("online_next")))
    say("现在想立刻挂一次：python3 minebbs_auto.py online --beat")
    return 0


def cmd_status(args):
    """`status`：打印账户概览并以 0/1/2/3 返回状态。

    只读请求首页、银行页与个人主页，输出账号、签到、钱包、银行、本月奖励、
    在线时长与注册时间。WAF 返回 2，登录失效返回 3，其他异常返回 1；
    单个资料块解析失败不阻断其余字段输出。
    """
    cfg = load_config()
    try:
        client = MineBBS(cfg)
        html, snap = fetch_home(client)
        say(f"账号：{snap['username']}")
        say("签到：" + ("今日已完成" if snap["signed"] else "今日未签")
            + (f"（今日 {snap['signed_count']} 人签到）" if snap.get("signed_count") else ""))
        say(f"钱包：{fmt_money(snap.get('wallet'))} 金粒")
        if snap.get("month_reward") is not None:
            say(f"本月奖励：{fmt_money(snap['month_reward'])} 金粒 · 签到 {snap.get('sign_count')} 次")
        st, bh = client.get(bank_page_path(cfg))
        if st == 200 and not is_waf(st, bh):
            b = parse_bank(bh)
            say(f"银行存款：{fmt_money(b.get('deposit'))} 金粒 · 日息 {b.get('rate')}%")
        prof = fetch_profile(client, cfg)
        if prof.get("online"):
            say(f"在线时长：{prof['online']}")
        if prof.get("joined"):
            say(f"注册时间：{prof['joined']}")
        state = load_state()
        red = red_claim_summary(state)
        if red["total_count"]:
            say("红包记录：今日 %d 个 +%s 金粒 · 近 7 天 %d 个 +%s 金粒" % (
                red["today_count"], fmt_money(red["today_amount"]),
                red["week_count"], fmt_money(red["week_amount"])))
        ds = daemon_status()
        say("守护进程：" + (f"运行中（pid {ds['pid']}，下次 {fmt_ts(ds['next_daily'])}）" if ds["running"] else "未运行"))
        sg_cfg = cfg.get("signin") or {}
        if sg_cfg.get("before_midnight", True):
            say(f"兜底签到：每日 {normalize_hhmm(sg_cfg.get('fallback_time', '23:10')) or '23:10'} 核对"
                + (f" · 下次 {fmt_ts(state.get('next_signin_check'))}" if ds["running"] and state.get("next_signin_check") else "")
                + (f" · 上次已签 {state.get('last_signin_date')}" if state.get("last_signin_date") else ""))
        else:
            say("兜底签到：未开启")
        on_cfg = cfg.get("online") or {}
        if on_cfg.get("enabled", True):
            win = online_window(cfg)
            say(f"在线挂机：{win['reason']} · 累计心跳 {int(state.get('online_beats') or 0)} 次"
                f" · 上次 {fmt_ts(state.get('online_last'))}")
        else:
            say("在线挂机：未开启")
        client.sync_cookies()
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住（cookie 里的 sl_* 过期，需要更新）")
        return 2
    except NotLoggedIn:
        say("✗ 登录态失效（需要更新 cookie）")
        return 3
    except Exception as e:  # noqa
        say(f"✗ 出错：{e}")
        return 1


def cmd_cookie(args):
    """`cookie "..."` 校验并保存新 Cookie；`cookie --check` 只检查当前 Cookie。

    不传 raw 也没加 --check 时尝试从系统剪贴板读取（Termux 需 termux-api）。
    """
    cfg = load_config()
    if getattr(args, "check", False) and not args.raw:
        if not cfg.get("cookies"):
            say("✗ 还没配置 Cookie，先用 cookie \"...\" 或面板 [07] 写入")
            return 3
        try:
            client = MineBBS(cfg)
            html, snap = fetch_home(client)
            client.sync_cookies()
            say(f"✓ Cookie 有效，已登录：{snap['username']}")
            return 0
        except WafBlocked:
            say("✗ 被 WAF 拦住：Cookie 里的 sl_* 可能过期，重新导出整串再写入")
            return 2
        except NotLoggedIn:
            say("✗ 登录态失效：xf_user / xf_session 已过期，重新导出整串再写入")
            return 3
        except Exception as e:  # noqa
            say(f"✗ 检查失败：{e}")
            return 1
    raw = " ".join(args.raw).strip()
    if not raw:
        raw = read_clipboard()
        if raw:
            say("已从剪贴板读取 %d 个字符" % len(raw))
    pairs = App.parse_cookie_string(raw)
    if not pairs:
        say("没解析出 cookie，格式：xf_user=...; xf_session=...")
        return 1
    say("解析到 %d 项：%s" % (len(pairs), ", ".join(sorted(pairs.keys())[:6])))
    trial = copy.deepcopy(cfg)
    tc = dict(cfg.get("cookies") or {})
    tc.update(pairs)
    trial["cookies"] = tc
    try:
        client = MineBBS(trial)
        html, snap = fetch_home(client)
        client.sync_cookies()
        # 新旧 Cookie 相同时 sync_cookies 跳过写盘，这里显式保存一次
        save_config(trial)
        say(f"✓ Cookie 有效并已保存：{snap['username']}")
        return 0
    except WafBlocked:
        say("✗ 被 WAF 拦住：需要连 sl_jwt_session / sl-session 一起带上")
        return 2
    except NotLoggedIn:
        say("✗ 没登录成功：xf_user / xf_session 可能不对")
        return 3
    except Exception as e:  # noqa
        say(f"✗ 检查失败：{e}")
        return 1


def cmd_daemon(args):
    """`daemon start|stop|status|run|log`：守护进程控制入口。

    start / stop / run 分别转交 daemon_start() / daemon_stop() / daemon_run()；
    log 打印日志末尾 ui.log_lines 行；status 默认动作，输出运行状态、
    PID、下次每日 / 巡检 / 心跳时间与上次错误。
    """
    act = args.action or "status"
    if act == "start":
        return daemon_start()
    if act == "stop":
        return daemon_stop()
    if act == "run":
        return daemon_run()
    if act == "log":
        n = max(1, int((load_config().get("ui") or {}).get("log_lines", 30) or 30))
        lines = _tail(LOG_PATH, n)
        if not lines:
            say("（还没有日志）")
        for l in lines:
            say(l)
        return 0
    ds = daemon_status()
    say("守护进程：" + (f"运行中 pid {ds['pid']}" if ds["running"] else "未运行"))
    say(f"下次每日任务  {fmt_ts(ds['next_daily'])}")
    say(f"下次红包巡检  {fmt_ts(ds['next_scan'])}")
    _cfg = load_config()
    if (_cfg.get("signin") or {}).get("before_midnight", True):
        say(f"兜底签到     每日 {normalize_hhmm((_cfg.get('signin') or {}).get('fallback_time', '23:10')) or '23:10'}"
            f" · 下次 {fmt_ts(ds.get('next_signin_check'))} · 上次已签 {ds.get('last_signin_date') or '未记录'}")
    say(f"上次每日任务  {fmt_ts(ds['last_daily'])}")
    if (load_config().get("online") or {}).get("enabled", True):
        st = load_state()
        say(f"下次在线心跳  {_fmt_clock(st.get('online_next'))} · 累计 {int(st.get('online_beats') or 0)} 次")
    if ds["last_error"]:
        say("上次出错  " + ds["last_error"])
    return 0


def _is_auth_error(text):
    """判断 state.last_error 或日志文本是否属于 WAF / 登录态失效提示，

    用于 doctor 输出针对性的排查建议；普通网络或页面错误返回 False。
    """
    s = str(text or "").lower()
    return s.startswith(("waf", "login")) or any(k in s for k in (
        "安全验证", "安全检测", "登录失效", "cookie 失效", "sl_jwt", "http 468"))


def _daemon_log_hint():
    """从 daemon.log 末尾 4KB 逆序查找最近一条包含 WAF、登录失效、错误或异常的日志行；

    文件不存在、读取失败或没有匹配行时返回空串。
    """
    if not os.path.exists(LOG_PATH):
        return ""
    try:
        size = os.path.getsize(LOG_PATH)
        with open(LOG_PATH, "rb") as f:
            f.seek(max(0, size - 4096))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    keys = ("waf", "安全验证", "安全检测", "http 468", "sl_jwt", "登录失效",
            "cookie 失效", "error", "traceback", "失败", "错误", "异常")
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s and any(k in s.lower() for k in keys):
            return s[:120]
    return ""


def doctor_report(online=False):
    """执行完整环境自检，返回 `(ok, lines)`。

    检查项：Python / 终端 / HTTP 后端 / 目录 / Cookie 基础信息；config.json
    与 state.json 是否可解析及权限是否 600；daemon.pid 是否残留；state 中的
    上次错误与 daemon.log 最近异常线索。online=True 时额外发一次只读首页请求，
    区分 WAF 拦截、Cookie 失效与普通网络错误。
    """
    c_state = _json_file_state(CONFIG_PATH)
    s_state = _json_file_state(STATE_PATH)
    state_data = {}
    if s_state["exists"] and s_state["valid"]:
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                state_data = d
        except Exception:
            state_data = {}
    ok, lines = env_report(quiet=True)
    # config.json：解析状态与权限（load_config 读取时会自动把过宽权限收紧到 600）。
    if not c_state["exists"]:
        lines.append("配置     config.json 未创建（首次运行会进入向导）")
    elif not c_state["valid"]:
        ok = False
        bak = _backup_broken_config()
        lines.append("配置     ✗ config.json 解析失败：%s%s" % (
            c_state["error"][:60],
            ("；已备份到 " + os.path.basename(bak)) if bak else ""))
    else:
        cur_mode = _file_mode(CONFIG_PATH)
        if _mode_too_open(cur_mode):
            ok = False
            lines.append("配置     ✗ config.json 权限 %s 过宽，应改成 600" % cur_mode)
        elif _mode_too_open(c_state["mode"]):
            lines.append("配置     ✓ config.json 可解析（权限 %s，已自动收紧为 600）" % c_state["mode"])
        else:
            lines.append("配置     ✓ config.json 可解析" + (
                ("（权限 %s）" % cur_mode) if cur_mode else ""))
    # state.json：损坏时 load_state() 会静默回退空状态，doctor 需要单独报出来。
    if not s_state["exists"]:
        lines.append("状态     state.json 未创建（首次运行后生成）")
    elif not s_state["valid"]:
        ok = False
        lines.append("状态     ✗ state.json 解析失败：%s（建议先改名备份，下次运行会按空状态重建）" % s_state["error"][:60])
    else:
        s_mode = _file_mode(STATE_PATH)
        if _mode_too_open(s_mode):
            ok = False
            lines.append("状态     ✗ state.json 权限 %s 过宽，应改成 600" % s_mode)
        else:
            lines.append("状态     ✓ state.json 可解析" + (("（权限 %s）" % s_mode) if s_mode else ""))
    # 守护进程 PID：文件存在但进程不在时提示清理残留文件。
    if not os.path.exists(PID_PATH):
        lines.append("守护进程 未启动（没有 daemon.pid）")
    else:
        pid = _read_pid()
        if pid is None:
            lines.append("守护进程 ! daemon.pid 内容无效，下次 daemon start 会自动覆盖")
        elif not _pid_ok(pid):
            lines.append("守护进程 ! 残留 daemon.pid（PID %d 已不存在，下次 daemon start 会自动覆盖）" % pid)
        else:
            lines.append("守护进程 ✓ 运行中（PID %d）" % pid)
    # 最近错误：只作为线索展示，不单凭历史记录判定失败；WAF / 登录类提示用
    # doctor --online 做当前状态复核。
    last_err = str(state_data.get("last_error") or "").strip()
    if last_err:
        if _is_auth_error(last_err):
            lines.append("上次错误 %s（WAF/登录线索：运行 doctor --online 复核，必要时更新 Cookie）" % last_err[:80])
        else:
            lines.append("上次错误 %s（上次任务记录，仅供参考）" % last_err[:80])
    else:
        hint = _daemon_log_hint()
        if hint:
            lines.append("日志线索 " + hint[:100])
    if online:
        cfg = load_config(quiet=True)
        if not cfg.get("cookies"):
            ok = False
            lines.append("在线检查 ✗ 未配置 Cookie，无法验证登录与 WAF 状态")
        else:
            try:
                client = MineBBS(cfg)
                _, snap = fetch_home(client)
                lines.append("在线检查 ✓ 登录有效（%s，钱包 %s 金粒）" % (
                    snap.get("username") or "未知", fmt_money(snap.get("wallet"))))
            except WafBlocked:
                ok = False
                lines.append("在线检查 ✗ 被 WAF 拦截（HTTP 468 或安全验证页）：请在浏览器完成验证后更新 Cookie")
            except NotLoggedIn:
                ok = False
                lines.append("在线检查 ✗ 登录失效：Cookie 已过期，请更新 Cookie")
            except Exception as e:  # noqa
                ok = False
                lines.append("在线检查 ✗ 请求失败：%s" % str(e)[:80])
    return ok, lines


def cmd_doctor(args):
    """`doctor`：环境自检；--online 额外发一次只读首页请求核对 Cookie / WAF。"""
    ok, lines = doctor_report(online=bool(getattr(args, "online", False)))
    say("环境自检")
    for l in lines:
        say("  " + l)
    say("  ✓ 可以跑了" if ok else "  ✗ 按上面的提示处理后再试")
    return 0 if ok else 1


def _walk_config(node, prefix=""):
    """把配置字典按顺序摊平成 [(点号路径, 值)]，嵌套字典继续展开（cookies 当叶子）。"""
    rows = []
    for k, v in node.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and path != "cookies":
            rows.extend(_walk_config(v, path))
        else:
            rows.append((path, v))
    return rows


def _mask_config(cfg):
    """给 `config` 命令输出用：把 Cookie 值换成个数，别把密钥打到屏幕上。"""
    out = copy.deepcopy(cfg)
    ck = out.get("cookies")
    if isinstance(ck, dict) and ck:
        out["cookies"] = f"<已配置 {len(ck)} 项>"
    return out


def _cfg_leaf_value(cfg, path):
    """按点号路径读取嵌套配置值，返回 (是否存在, 值)；路径中任一层不是字典或缺少该键时返回 (False, None)。"""
    node = cfg
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def _parse_cfg_value(path, text, current=None):
    """把 config --set 的文本值按当前字段类型解析。

    bool 接受 true/false/1/0/yes/no/on/off/是/否/开/关；数字按 int 或 float
    转换；列表接受 JSON 数组（最多保留 200 项）或逗号分隔文本；其余按
    字符串处理。类型不匹配时抛 ValueError，由 cmd_config() 转为退出码 1。
    """
    raw = str(text).strip()
    if isinstance(current, bool):
        low = raw.lower()
        if low in ("1", "true", "yes", "on", "是", "开"):
            return True
        if low in ("0", "false", "no", "off", "否", "关"):
            return False
        raise ValueError("要 true / false")
    if isinstance(current, (int, float)) and not isinstance(current, bool):
        return type(current)(float(raw)) if isinstance(current, float) else int(float(raw))
    if isinstance(current, list):
        if raw.startswith("["):
            v = json.loads(raw)
            if not isinstance(v, list):
                raise ValueError("要列表，如 [1,2]")
            return v[:200]
        return [x.strip() for x in re.split(r"[,，]", raw) if x.strip()]
    if current is None:
        try:
            return json.loads(raw)
        except Exception:
            return raw
    return raw


def cmd_config(args):
    """`config [--set 键=值 ...] [--json]`：查看或修改当前生效配置。

    --set 可重复，格式为 KEY=VALUE；KEY 必须存在于 CONFIG_NOTES，拒绝修改
    cookies 及其子键，值按原字段类型解析（布尔、数字、列表、字典、字符串）。
    所有修改成功后一次性 save_config()。默认输出当前生效配置（含默认值合并）
    与逐项说明；--json 输出脱敏后的配置对象，Cookie 值不会出现在输出中。
    返回 0 成功，1 参数或键值非法。
    """
    cfg = load_config()
    sets = getattr(args, "set", None) or []
    if sets:
        changed = 0
        for expr in sets:
            if "=" not in expr:
                say("✗ 格式要是 键=值，例如：--set vip.auto_renew=true")
                return 1
            path, text = expr.split("=", 1)
            path = path.strip()
            if path == "cookies" or path.startswith("cookies."):
                say("✗ 不允许用 config --set 改 Cookie，请用 cookie 子命令或面板 [07]")
                return 1
            if path not in CONFIG_NOTES:
                say("✗ 不认识的配置项：%s（用 config 查看所有可改键）" % path)
                return 1
            ok, current = _cfg_leaf_value(cfg, path)
            if not ok:
                say("✗ 配置里找不到：%s" % path)
                return 1
            try:
                val = _parse_cfg_value(path, text, current)
            except Exception as e:  # noqa
                say("✗ %s 的值不对：%s" % (path, e))
                return 1
            node = cfg
            parts = path.split(".")
            for part in parts[:-1]:
                node = node[part]
            node[parts[-1]] = val
            say("已改 %s = %s" % (path, json.dumps(val, ensure_ascii=False)))
            changed += 1
        if changed:
            save_config(cfg)
            say("✓ 已保存到 %s" % CONFIG_PATH)
    if args.json:
        say(json.dumps(_mask_config(cfg), ensure_ascii=False, indent=2))
        return 0
    masked = _mask_config(cfg)
    rows = _walk_config(masked)
    say("✦ 当前生效配置（config.json + 默认值合并后的结果）")
    say(f"  配置文件  {CONFIG_PATH}")
    say("  改法：直接编辑 config.json，或在面板 [08] 偏好设置里改")
    say()
    for path, value in rows:
        if isinstance(value, list):
            val_str = "[" + ", ".join(str(x) for x in value) + "]"
        elif isinstance(value, bool):
            val_str = "true" if value else "false"
        elif value is None:
            val_str = "null"
        else:
            val_str = str(value)
        say("  " + fg(path, MINT) + " = " + clip(val_str, 200))
        note = CONFIG_NOTES.get(path)
        if note:
            say("      " + dim(note))
    say()
    say("  上面没列出的键 = 配置文件里多写的未知键，会被原样保留")
    return 0
