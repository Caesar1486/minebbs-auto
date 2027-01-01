# minebbs_auto 分层源码

仓库根目录的 `minebbs_auto.py` 是生成产物，不要直接改；源码按层放在这里，由 `build.py` 按固定顺序拼成单文件，发布格式、安装脚本和自更新逻辑都保持不变。

## 分层

| 目录 | 职责 | 允许依赖 |
|---|---|---|
| `domain/` | 纯常量、默认配置、HTML/页面解析、VIP/排行/商店规则、时间规则 | 无（仅标准库） |
| `ports/` | 传输、状态存储、终端呈现契约 | 无 |
| `infra/` | 终端渲染、配置/状态/历史 JSON 持久化、requests/urllib 双后端 HTTP、控制台输出 | `domain`, `ports` |
| `services/` | 账号、VIP、银行、社区、商店、转账、红包、在线与每日流程 | `domain`, `ports`, `infra` |
| `runtime/` | 守护进程调度、自更新、开机自启 | `domain`, `ports`, `infra`, `services` |
| `ui/` | 交互面板、终端输入、首次运行向导 | `domain`, `ports`, `infra`, `services`, `runtime` |
| `cli/` | 子命令与 `main` 入口 | 全部内层 |

## 构建与检查

```bash
python3 build.py                 # 生成仓库根目录 minebbs_auto.py
python3 build.py --check         # 检查根目录产物是否与分层源码一致
python3 layer_check.py           # 仓库根目录的统一分层依赖检查
python3 -m pytest -q             # 278 项单元测试
```

拼接顺序写在 `build.py` 的 `ORDER` 中，保持原单文件顶层绑定的先后顺序，避免改变模块级常量的求值次序。当前 Python 3.6 兼容范围与单文件发布方式不变。
