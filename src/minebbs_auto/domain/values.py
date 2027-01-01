def _num(s):
    """把带千分位逗号的金额文本（如「1,234.50」）转成 float，空串会抛 ValueError。"""
    return float(str(s).replace(",", "").strip())

