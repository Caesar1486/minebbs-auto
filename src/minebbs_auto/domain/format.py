def fmt_money(v):
    """格式化金额：千分位、两位小数；None 或无法转换的值显示「—」。"""
    if v is None:
        return "—"
    return f"{v:,.2f}"

