# omPlugin — Omnigent Antigravity (AGY) 独立插件集合

面向 [Omnigent](https://github.com/ChrisXHLeung/omPlugin) 的三个独立可组合（Composable）PEP-517 插件，基于共享悬浮 Dock（`#omnigent-omplugin-dock`）与 Shadow DOM 隔离挂载，支持各自独立安装、状态检查与无痕卸载，互不干扰。

---

## 插件总览

| 插件包名 | 版本 | 核心功能 | API 路由 / 前端模块 | CLI 命令 |
| --- | --- | --- | --- | --- |
| `om-plugin-agy-quota` | `0.1.0` | 查询 Antigravity CLI 5 小时与每周额度（支持 singleflight + TTL 缓存），提供共享 Dock 悬浮胶囊与额度详情弹出卡片 | `GET /v1/usage/quota`<br>`GET /v1/usage/om-agy-quota.js` | `om-plugin-agy-quota` |
| `om-plugin-agy-model-switcher` | `0.1.0` | 检查当前 Antigravity 原生会话状态与活跃模型，支持通过 `tmux` 在线实时切换模型或写入离线 `model_override` | `GET /v1/usage/agy-models`<br>`GET /v1/usage/agy-session/{session_id}`<br>`POST /v1/usage/agy-session/{session_id}/model`<br>`GET /v1/usage/om-agy-model-switcher.js` | `om-plugin-agy-model-switcher` |
| `om-plugin-agy-swarm-panel` | `0.1.0` | 只读检查 Antigravity 原生 `/swarm` 协同状态（`plan.json`、`members.json`、`board.jsonl`、成员 transcript）与 Subagent 任务树，提供 420px 右侧抽屉面板 | `GET /v1/usage/swarm`<br>`GET /v1/usage/om-agy-swarm-panel.js` | `om-plugin-agy-swarm-panel` |

> 环境要求：Python `>= 3.12`，依赖 `fastapi >= 0.110`（复用 Omnigent 运行时环境即可）。

---

## 安装包直链下载（`dist/`）

所有构建产物均已提交在仓库 `dist/` 目录，可直接通过 GitHub Raw 链接下载或供 `pip` / `uv` 远程安装：

| 插件 | Wheel (`.whl`) 直链 | 源码归档 (`.tar.gz`) 直链 |
| --- | --- | --- |
| `om-plugin-agy-quota` | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.0-py3-none-any.whl | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.0.tar.gz |
| `om-plugin-agy-model-switcher` | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.0-py3-none-any.whl | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.0.tar.gz |
| `om-plugin-agy-swarm-panel` | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.1.0-py3-none-any.whl | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.1.0.tar.gz |

---

## 一键安装命令

### 1. 确认 Omnigent 的 Python 路径

如果你使用 `uv tool install omnigent` 安装 Omnigent，插件必须安装到 Omnigent 所属的虚拟环境中（默认通常为 `~/.local/share/uv/tools/omnigent/bin/python`，可通过 `head -n 1 $(which omnigent)` 确认）：

```bash
OMNIGENT_PY="$HOME/.local/share/uv/tools/omnigent/bin/python"
OMNIGENT_BIN="$HOME/.local/share/uv/tools/omnigent/bin"
```

### 2. 方式 A：通过直链 `.whl` 安装（推荐，无需 Git）

#### 使用 `uv pip install`（需指定 `--python /path/to/omnigent/bin/python`）

```bash
# 一次性安装全部 3 个插件
uv pip install --python /path/to/omnigent/bin/python \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.0-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.0-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.1.0-py3-none-any.whl
```

也可以按需单独安装某一个插件：

```bash
# 仅安装 agy-quota
uv pip install --python /path/to/omnigent/bin/python https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.0-py3-none-any.whl

# 仅安装 agy-model-switcher
uv pip install --python /path/to/omnigent/bin/python https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.0-py3-none-any.whl

# 仅安装 agy-swarm-panel
uv pip install --python /path/to/omnigent/bin/python https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.1.0-py3-none-any.whl
```

#### 使用 `pip install`

```bash
# 若当前已在 Omnigent 虚拟环境中，或显式调用虚拟环境内的 python -m pip
/path/to/omnigent/bin/python -m pip install \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.0-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.0-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.1.0-py3-none-any.whl
```

### 3. 方式 B：通过 Git 子目录源码安装

#### 使用 `uv pip install`

```bash
uv pip install --python /path/to/omnigent/bin/python \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-quota" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-model-switcher" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-swarm-panel"
```

#### 使用 `pip install`

```bash
/path/to/omnigent/bin/python -m pip install \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-quota" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-model-switcher" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-swarm-panel"
```

---

## 挂载、状态检查与卸载（CLI 使用说明）

安装 Python 包后，需要执行各插件自带的 `install` 命令将其幂等注入到 Omnigent 的 `server/routes/usage.py` 与 `server/app.py`（通过独立标记块管理，支持多插件共存与单独卸载）。

> **提示**：对于 `uv tool install omnigent` 环境，CLI 可执行文件位于 `/path/to/omnigent/bin/`（例如 `~/.local/share/uv/tools/omnigent/bin/`），也可以通过 `/path/to/omnigent/bin/python -m <module>.cli` 调用。如自动探测不到 Omnigent 包目录，可附加 `--omnigent-dir /path/to/site-packages/omnigent`。

### 挂载插件（`install`）

```bash
/path/to/omnigent/bin/om-plugin-agy-quota install
/path/to/omnigent/bin/om-plugin-agy-model-switcher install
/path/to/omnigent/bin/om-plugin-agy-swarm-panel install
```

### 查看插件挂载状态（`status`）

```bash
/path/to/omnigent/bin/om-plugin-agy-quota status
/path/to/omnigent/bin/om-plugin-agy-model-switcher status
/path/to/omnigent/bin/om-plugin-agy-swarm-panel status
```

### 卸载插件注入（`uninstall`）

```bash
/path/to/omnigent/bin/om-plugin-agy-quota uninstall
/path/to/omnigent/bin/om-plugin-agy-model-switcher uninstall
/path/to/omnigent/bin/om-plugin-agy-swarm-panel uninstall
```

---

## 重启 Omnigent 服务使更改生效

完成 `install` 或 `uninstall` 后，请重启用户级 systemd 服务以加载更新后的路由与前端脚本：

```bash
systemctl --user restart omnigent.service
systemctl --user status omnigent.service
```

---

## 环境变量说明（可选）

- `OMNIGENT_AGY_BIN`：显式指定 `agy` 可执行文件路径（默认自动查找 `PATH` 与 `~/.local/bin/agy`）
- `OMNIGENT_QUOTA_CACHE_TTL_SECONDS`：`om-plugin-agy-quota` 额度缓存时间（秒，默认 `120`）
- `OMNIGENT_MODELS_CACHE_TTL_SECONDS`：`om-plugin-agy-model-switcher` 模型列表缓存时间（秒，默认 `600`）
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS`：调用 `agy` 子进程的超时时间（秒，默认 `20`）
- `OMNIGENT_DATA_DIR`：Omnigent 数据目录（`om-plugin-agy-swarm-panel` 默认回退到 `~/.omnigent/antigravity-native`）

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
