# 参与开发

欢迎提 Issue 和 Pull Request。

## 本地运行

```bash
git clone https://github.com/Caesar1486/minebbs-auto.git
cd minebbs-auto
pip install -r requirements.txt
python3 minebbs_auto.py
```

运行数据（`config.json`、`state.json`、`history.jsonl`、`daemon.log`、`daemon.pid`、`daemon.stop`）都在 `.gitignore` 里，不要提交。仓库里只有 `config.example.json`，其中 `cookies` 为空对象。

## 测试

```bash
python3 -m unittest discover -s tests -v   # 单元测试，离线，42 项
python3 tests/ui_pty_test.py               # 44×42 伪终端抓屏，需要 pyte，会联网拉首页和银行页
```

安装了 `jsonschema` 时，配置一致性测试会额外用 `config.schema.json` 校验示例配置。CI 在 Ubuntu 和 macOS 的 Python 3.10 / 3.12 上跑同一套单元测试。

安装脚本改动后至少跑 `sh -n install.sh` 和 `sh install.sh --dir /tmp/mb-install-test --no-run`（会从 GitHub 下载当前 Release 文件）。

## 改动约定

- 主程序都在 `minebbs_auto.py`，第三方依赖只允许 `requests`；新增依赖需要充分理由。
- 新增或调整配置项：同时改 `DEFAULT_CONFIG` 和 `CONFIG_NOTES`，并同步 `config.example.json`、`config.schema.json`、`docs/配置说明.md`。单元测试会核对默认值、说明覆盖和 schema 是否一致。
- 界面按 44 列终端设计：盒子内容不超过 40 列显示宽度（全角按 2 列计算），改完跑一遍 `tests/ui_pty_test.py`。
- 每个函数和类带中文 docstring；注释说明「为什么」，不复述代码。
- 提交信息用中文，一句话说清改动。
- 文档保持平实：直接写用法和实现，不写套话。
- 安装脚本 `install.sh`（Linux / macOS / Termux）和 `install.ps1`（Windows）只做引导：装 Python、下载文件、调 `doctor`、进向导、`daemon start`。下载清单在脚本顶部的 `FILES`，增删文件时两边一起改。

## 发布

1. 更新 `minebbs_auto.py` 里的 `VERSION` 和 `CHANGELOG.md`。
2. 打标签并推送：`git tag vX.Y.Z && git push origin vX.Y.Z`。
3. 发布 Release 并上传资产（安装脚本的 `releases/latest/download/<file>` 直链依赖这些资产）：

   ```bash
   gh release create vX.Y.Z -t "vX.Y.Z" -F notes.md \
     minebbs_auto.py config.example.json config.schema.json install.sh install.ps1
   ```
