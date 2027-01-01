class WafBlocked(Exception):
    """被雷池 WAF 的 JS 安全验证拦了（cookie 里的 sl_* 失效 / 没有）。"""


class NotLoggedIn(Exception):
    """登录态缺失或已失效：页面 data-logged-in="false" 或跳转到登录 / 两步验证页。"""

