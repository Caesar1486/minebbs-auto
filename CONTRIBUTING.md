# 参与开发

欢迎提 Issue 和 Pull Request。

## 本地运行

```bash
git clone https://github.com/Caesar1486/minebbs-auto.git
cd minebbs-auto
python3 build.py            # 由 src/minebbs_auto/ 分层源码生成单文件 minebbs_auto.py
python3 minebbs_auto.py
```

运行数据（`config.json`、`state.json`、`history.jsonl`、`daemon.log`、`daemon.pid`、`daemon.stop`、`exports/`）都在 `.gitignore` 中，不纳入版本库。仓库里只有 `config.example.json`，其中 `cookies` 为空对象。

## 测试

```bash
python3 -m unittest discover -s tests -v   # 单元测试，离线，278 项（16 个测试文件）
python3 tests/ui_pty_test.py               # 44×42 伪终端抓屏，需要 pyte，会联网拉首页和银行页
for f in tests/ui_*_test.py; do [ "$f" = tests/ui_pty_test.py ] || python3 "$f"; done   # 其余 11 套离线 PTY UI 测试，需要 pyte
MINEBBS_HTTP=urllib python3 -m unittest discover -s tests -v   # 强制用标准库 HTTP 后端跑一遍
vermin --no-tips -q -t=3.6- minebbs_auto.py tests/test_*.py tests/ui_*_test.py   # 最低 Python 版本检查（pip install vermin）
```

安装了 `jsonschema` 时，配置一致性测试会额外用 `config.schema.json` 校验示例配置。CI 在 Ubuntu 和 macOS 的 Python 3.10 / 3.12 上跑单元测试，并安装 `pyte` 跑 9 套离线 UI 脚本。

安装脚本改动后至少跑 `sh -n install.sh` 和 `sh install.sh --dir /tmp/mb-install-test --no-run`（会从 GitHub 下载当前 Release 文件）。

## 改动约定

- 分层源码在 `src/minebbs_auto/`，根目录 `minebbs_auto.py` 是 `build.py` 生成的单文件产物，不要直接改产物；改完源码先跑 `python3 build.py`，分层边界见 `src/minebbs_auto/README.md`，仓库根目录 `layer_check.py` 会检查反向依赖。单文件发布、安装脚本和自更新逻辑保持原样，不加任何第三方依赖。`requests` 只是可选后端，没装时走标准库 `_UrllibSession`，改网络相关代码要在两种后端下都跑通单测。
- 新增或调整配置项：同时改 `DEFAULT_CONFIG` 和 `CONFIG_NOTES`，并同步 `config.example.json`、`config.schema.json`、`docs/配置说明.md`。单元测试会核对默认值、说明覆盖和 schema 是否一致。
- 界面按 44 列终端设计：盒子内容不超过 40 列显示宽度（全角按 2 列计算），`hbox` 会按列宽裁剪并保留 ANSI 颜色；改完跑 `tests/ui_pty_test.py`、`tests/ui_stability_test.py` 和 `tests/ui_account_center_test.py`；小终端（< 38 行）的紧凑布局、20 行极简布局和 40×24 账户中心不能漏菜单、不能撑破框线。
- 每个函数和类带中文 docstring；注释说明「为什么」，不复述代码。
- 提交信息使用中文，一句话说明改动。
- 文档采用平实陈述：写清用法与实现，不使用宣传语和免责套话。
- 安装脚本 `install.sh`（Linux / macOS / Termux）和 `install.ps1`（Windows）只做引导：装 Python、下载文件、调 `doctor`、进向导、`daemon start`。下载清单在脚本顶部的 `FILES`，增删文件时两边一起改。

## 发布

1. 更新 `src/minebbs_auto/domain/paths.py` 里的 `VERSION`，运行 `python3 build.py` 生成 `minebbs_auto.py`，并同步 `CHANGELOG.md`；同步 `install.sh` 的 `MIRROR_TAG_FALLBACK`、`install.ps1` 的 `$MirrorTagFallback`。
2. 打标签并推送：`git tag vX.Y.Z && git push origin vX.Y.Z`。
3. 发布 Release 并上传资产（安装脚本的 `releases/latest/download/<file>` 直链依赖这些资产）：

   ```bash
   gh release create vX.Y.Z -t "vX.Y.Z" -F notes.md \
     minebbs_auto.py config.example.json config.schema.json install.sh install.ps1
   ```
