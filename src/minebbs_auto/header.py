#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MineBBS 金粒管家 · minebbs_auto.py
===================================

用于管理 MineBBS 账号的日常金粒与社区事务。

功能：
    每日签到 / 自动存银行 / 红包巡检 / 官方水楼回帖 / 在线时长心跳
    后台守护进程（按随机时段执行每日任务、定时巡检红包、日志轮转）
    六分页账户中心（总览 / 账本 / VIP / 社区 / 排行 / 工具商店）
    VIP 查询与续费、银行存取款、工具商店购物车、站内转账
    积分账本、资源销售统计与周报
    Cookie 更新与检查、环境自检、开机自启、版本更新

用法：
    python3 minebbs_auto.py                # 交互面板（推荐）
    python3 minebbs_auto.py run            # 无人值守跑一轮每日流程
    python3 minebbs_auto.py scan           # 只巡检红包
    python3 minebbs_auto.py deposit        # 立刻把钱包闲钱存进银行
    python3 minebbs_auto.py water          # 只去水楼回一帖
    python3 minebbs_auto.py online         # 看在线挂机状态
    python3 minebbs_auto.py online --beat  # 立刻发一次在线心跳
    python3 minebbs_auto.py status         # 账户概览
    python3 minebbs_auto.py ledger         # 积分账本 / 导出 CSV
    python3 minebbs_auto.py rank           # 排行榜与我的排名
    python3 minebbs_auto.py vip            # VIP 状态 / 自动续费 / 续费
    python3 minebbs_auto.py shop list      # 工具商店 / 背包 / 购物车 / 购买
    python3 minebbs_auto.py community      # 提醒 / 私信 / 我的资源
    python3 minebbs_auto.py transfer 用户 金额   # 站内转账（--yes 提交）
    python3 minebbs_auto.py withdraw 金额  # 从银行取款（--yes 提交）
    python3 minebbs_auto.py report         # 最近 N 天周报
    python3 minebbs_auto.py daemon start   # 启动后台守护
    python3 minebbs_auto.py daemon stop    # 停止
    python3 minebbs_auto.py daemon status  # 看状态
    python3 minebbs_auto.py cookie "xf_user=...; xf_session=..."
    python3 minebbs_auto.py cookie --check # 检查当前 Cookie 是否还有效
    python3 minebbs_auto.py history        # 查看最近执行与手动操作记录
    python3 minebbs_auto.py autostart enable   # 配置开机自启
    python3 minebbs_auto.py update         # 更新到 GitHub 最新 Release
    python3 minebbs_auto.py doctor         # 环境自检
    python3 minebbs_auto.py config         # 查看当前生效配置和每项说明

所有参数都在 config.json 里（结构见 config.schema.json / docs/配置说明.md），
改完存盘即生效；config.json 没写的键自动用 DEFAULT_CONFIG 里的默认值。

主要分区（按文件顺序）：
    终端渲染 / 配置与状态 → HTTP 后端与页面解析 → 签到 / 红包 / 水楼 /
    银行 / VIP / 商店 / 转账 → 在线心跳与守护进程 → 交互面板 → 命令行入口。

数据文件（均在脚本同目录，除 exports/ 外都写入 .gitignore）：
    config.json     配置与 Cookie，权限 0600
    state.json      调度时间戳、翻页游标、每日额度与上次错误
    history.jsonl   每日流程与手动写操作记录
    daemon.log      守护进程日志，超过 logging.max_bytes 轮转
    exports/        ledger --csv / report --save 的导出目录

运行约定：
    - 站内请求遇到雷池 WAF 抛 WafBlocked，登录态失效抛 NotLoggedIn；
    - CLI 退出码：0 成功，1 参数或执行失败，2 WAF 拦截，3 登录态失效；
    - 写操作需要显式确认（CLI 用 --yes，面板内二次确认）或受开关、预算、
      最低余额保留线限制；
    - 配置文件、状态文件、历史文件均使用临时文件 + 0600 + 原子替换写入。

环境：Python 3.6+，装了 requests 会自动用，没装走标准库 urllib。
"""

import argparse
import copy
import http.cookiejar
import json
import math
import os
import random
import re
import select
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

