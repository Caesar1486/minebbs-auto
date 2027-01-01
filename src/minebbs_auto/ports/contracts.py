# ---------------------------------------------------------------------------
# 端口层：只声明跨层契约，不依赖任何具体实现
# ---------------------------------------------------------------------------

class HttpTransport(object):
    """HTTP 传输端口：屏蔽 requests 与 urllib 后端差异，供服务层按会话调用。"""

    def get(self, path, **kwargs):
        """发送 GET 并返回 (status_code, text) 二元组。"""
        raise NotImplementedError

    def post(self, path, data=None, headers=None, **kwargs):
        """发送 POST 并返回 (status_code, text) 二元组。"""
        raise NotImplementedError


class StateRepository(object):
    """本地状态存储端口：负责配置、运行状态、历史与守护文件的读写。"""

    def load_state(self):
        """读取运行状态字典，文件缺失或损坏时返回默认状态。"""
        raise NotImplementedError

    def save_state(self, state):
        """把运行状态原子写回状态文件。"""
        raise NotImplementedError


class TerminalPresenter(object):
    """终端呈现端口：统一输出成功、失败与加载态回执，不承载业务规则。"""

    def step_ok(self, text, detail=""):
        """输出成功回执。"""
        raise NotImplementedError

    def step_fail(self, text, detail=""):
        """输出失败回执。"""
        raise NotImplementedError
