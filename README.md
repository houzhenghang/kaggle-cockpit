<div align="center">

<img src="assets/logo.svg" alt="Kaggle Cockpit Logo" width="88" height="88" />

<h1>Kaggle Cockpit</h1>

<p>
  <strong>面向 Antigravity 的独立 Kaggle 竞赛驾驶舱与 MCP App 可视化面板</strong><br />
  <sub>全量榜单与官方奖牌线 · 快照 Diff 趋势 · UTC 每日提交配额 · CV vs LB 过拟合预警 · 远端 Kernel 监控</sub>
</p>

<p>
  <a href="https://github.com/houzhenghang/kaggle-cockpit/releases">
    <img src="https://img.shields.io/badge/version-v0.2.0-0ea5e9?style=flat-square" alt="Version" />
  </a>
  <a href="https://antigravity.google/">
    <img src="https://img.shields.io/badge/Antigravity-Plugin%20%2B%20MCP%20App-4285f4?style=flat-square&logo=google&logoColor=white" alt="Antigravity Plugin" />
  </a>
  <a href="https://www.python.org/">
    <img src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  </a>
  <a href="https://docs.astral.sh/uv/">
    <img src="https://img.shields.io/badge/managed%20by-uv-de5fe9?style=flat-square" alt="uv" />
  </a>
  <a href="https://modelcontextprotocol.io/">
    <img src="https://img.shields.io/badge/Protocol-MCP-0f172a?style=flat-square" alt="MCP" />
  </a>
  <a href="https://github.com/houzhenghang/kaggle-cockpit/blob/main/LICENSE">
    <img src="https://img.shields.io/github/license/houzhenghang/kaggle-cockpit?style=flat-square&color=16a34a" alt="MIT License" />
  </a>
  <a href="https://github.com/houzhenghang/kaggle-cockpit/stargazers">
    <img src="https://img.shields.io/github/stars/houzhenghang/kaggle-cockpit?style=flat-square&color=f59e0b" alt="GitHub Stars" />
  </a>
</p>

<p>
  <a href="#-界面效果预览">🖥️ 界面预览</a> &nbsp;·&nbsp;
  <a href="#-核心亮点">✨ 核心亮点</a> &nbsp;·&nbsp;
  <a href="#-架构与工作原理">🏗️ 工作原理</a> &nbsp;·&nbsp;
  <a href="#-快速安装">📦 快速安装</a> &nbsp;·&nbsp;
  <a href="#-对话使用示例">💬 对话示例</a> &nbsp;·&nbsp;
  <a href="#-内置-mcp-工具一览">🧰 MCP 工具清单</a> &nbsp;·&nbsp;
  <a href="#-本地开发与目录结构">🛠️ 开发与测试</a> &nbsp;·&nbsp;
  <a href="#-english-summary">🌐 English</a>
</p>

</div>

<p align="center">
  <img src="assets/screenshots/overview.png" alt="Kaggle Cockpit 总览面板" width="100%" />
</p>

<sub>*截图使用脱敏演示数据（<code>@kaggler_demo</code>），实际使用时自动读取你本机 <code>~/.kaggle</code> 凭据与比赛数据。*</sub>

---

## ✨ 核心亮点

| 能力模块 | 痛点解决与体验亮点 |
| :--- | :--- |
| 🏆 **多比赛同屏总览** | 在一个侧边栏 / 全屏面板中同时追踪多个关注比赛，实时展示截止倒计时、奖牌区徽章（🥇 金 / 🥈 银 / 🥉 铜）、距金/银线及 Rank #1 的精确分差 |
| 📈 **官方奖牌线与快照 Diff 趋势** | 下载全量 Public Leaderboard CSV，严格按 Kaggle 官方阶梯规则自动计算金/银/铜牌线；自动识别分数高低方向（如 `lower is better` 自动翻转 Y 轴让更优分数永远靠上），绘制趋势曲线并与历史快照 Diff（排名变动、金牌线内卷幅度、附近对手排名变动） |
| ⏱️ **UTC 每日提交配额与重置倒计时** | 精准统计今日 UTC `00:00` 起已用提交次数（区分 `COMPLETE` / `PENDING` / `ERROR`），展示进度条与距下次配额重置的精确倒计时，防止误烧提交名额 |
| 🧪 **CV vs LB 相关性与过拟合预警** | 内置实验日志与散点图，自动计算 Pearson 相关系数 `r` 和 `LB - CV` 均差；最新提交可一键带入 LB 分到表单，当最新实验出现 **CV 变好但 LB 变差** 时自动高亮预警 |
| 🖥️ **远端 Kernel 监控与一键拉取** | 列出你的 Kaggle Kernels，支持并发批量探测实时状态（`RUNNING` / `COMPLETE` / `ERROR` 及失败原因）、置顶重点 Kernel、复制拉取命令或直接调用工具下载输出与日志 |
| 📂 **本地工作区历史榜单自动发现** | 启动时自动扫描本地工作区（支持 `KAGGLE_WORKSPACE_DIR`、`~/kaggle` 或包含 `lb_live/` / `lb_snap/` 的目录），一键导入历史 `*-publicleaderboard*.csv` 快照与 `kernel-metadata.json` |
| 🛡️ **弱网/代理韧性与离线缓存降级** | 针对代理与 SSL 抖动（`UNEXPECTED_EOF` / `ConnectionError` / `429` / `5xx`）内置指数退避重试；当网络异常时优雅回退到本地持久化缓存并显示提示 |
| 🤝 **与 Colab Monitor 无缝联动** | 实验日志原生支持记录算力来源（`colab-a100` / `colab-l4` / `colab-t4` / `kaggle-gpu` / `local`），配合内置 `rules/AGENTS.md` 成本与提交安全护栏，打造「训练 → 记录 CV → 核对配额 → 提交 → 追榜」闭环 |
| 🔄 **后台自动同步与防限流 (`v0.2.0`)** | 内置后台守护线程每 3 分钟顺序同步提交列表与近端活跃 Kernel，全量榜单默认每 15 分钟自动更新（**新成绩落榜即刻重抓**），元信息 30 分钟 TTL 缓存、遇 `429` 自动退避冷却 90s；支持同分 tie-break 精确提示（`同分差 N 名`），每日提交上限放宽至 `200` |

---

## 🖥️ 界面效果预览

### 1. 榜单趋势曲线、官方奖牌线与快照 Diff

自动识别评分高低方向（`lower is better` 自动翻转 Y 轴让更优分数永远靠上），对比上一份历史快照计算排名变动、分数涨幅、金牌线内卷度与参赛总队伍变化，并高亮显示你在关键区间（我的附近 / 金牌线 / Top 10）的位置。

<p align="center">
  <img src="assets/screenshots/leaderboard.png" alt="Kaggle Cockpit 榜单趋势与 Diff" width="100%" />
</p>

### 2. 提交配额与 CV vs LB 相关性 / 过拟合追踪

内建 CV vs LB 散点图、Pearson 相关系数 `r` 与 `LB - CV` 均差统计；最新实验出现 **CV 变好但 LB 变差** 时自动高亮告警，并支持在提交记录中点击「记 CV」一键带入 Public LB 分数。

<p align="center">
  <img src="assets/screenshots/submissions-cv-lb.png" alt="Kaggle Cockpit 提交记录与 CV vs LB 追踪" width="100%" />
</p>

### 3. 远端 Kernel 实时监控与工作区管理

批量探测 Kernel 执行状态（`RUNNING` / `COMPLETE` / `ERROR` 及失败原因）、置顶重点任务、一键复制输出拉取命令，同时集中管理关注比赛与本地历史榜单 CSV 自动同步路径。

<p align="center">
  <img src="assets/screenshots/kernels.png" alt="Kaggle Cockpit Kernels 监控与设置" width="100%" />
</p>

---

## 🏗️ 架构与工作原理

<p align="center">
  <img src="assets/architecture.svg" alt="Kaggle Cockpit 系统架构图" width="100%" />
</p>

- **单文件前端面板**：`ui/` 使用 TypeScript + esbuild + `@modelcontextprotocol/ext-apps` 打包为单个 `ui/dist/dashboard.html`，自动跟随 Antigravity 明/暗主题，零运行时外部 CDN 依赖。
- **纯 Python 后端**：`server/` 基于 `mcp` 与 `kaggle` SDK，通过 `uv` 隔离管理依赖，全部核心算法（奖牌线、快照 Diff、UTC 配额、CV–LB 分析、工作区扫描）均有 `pytest` 单元测试覆盖。

---

## 📦 快速安装

> [!NOTE]
> **环境要求**：已安装 [Antigravity](https://antigravity.google/)、[`uv`](https://docs.astral.sh/uv/getting-started/installation/)（自动管理 Python 3.12+ 虚拟环境），以及本地 Kaggle API 凭据。仓库已预构建 `ui/dist/dashboard.html`，**普通用户无需安装 Node.js**。

### 方式一：发给 Antigravity 自动安装（推荐）

把下面这段话直接复制发送给 Antigravity：

> 请帮我安装 Kaggle Cockpit 插件：https://github.com/houzhenghang/kaggle-cockpit 。请将其克隆到 Antigravity 插件目录的 `kaggle-cockpit` 文件夹（macOS/Linux 为 `~/.gemini/config/plugins/kaggle-cockpit`，Windows 为 `$HOME\.gemini\config\plugins\kaggle-cockpit`），并运行 `uv --directory <plugin_dir>/server sync` 预热环境。保留我原有的其他插件和配置。安装后提醒我是否需要刷新或重启客户端。

### 方式二：Git 命令行安装

**macOS / Linux：**
```bash
git clone https://github.com/houzhenghang/kaggle-cockpit.git ~/.gemini/config/plugins/kaggle-cockpit
uv --directory ~/.gemini/config/plugins/kaggle-cockpit/server sync
```

**Windows (PowerShell)：**
```powershell
git clone https://github.com/houzhenghang/kaggle-cockpit.git "$HOME\.gemini\config\plugins\kaggle-cockpit"
uv --directory "$HOME\.gemini\config\plugins\kaggle-cockpit\server" sync
```

> [!TIP]
> **后续升级**：执行 `git -C ~/.gemini/config/plugins/kaggle-cockpit pull`（Windows：`git -C "$HOME\.gemini\config\plugins\kaggle-cockpit" pull`），然后在 Antigravity 中重启客户端或在插件管理页重新启用即可。

### Kaggle 认证配置与隐私说明

Kaggle Cockpit 直接复用本机已有的 Kaggle 官方认证（按官方 SDK 优先级自动识别）：
1. `~/.kaggle/access_token`（新版 Personal Access Token）
2. `~/.kaggle/kaggle.json`（传统 `username` + `key`）
3. 环境变量（`KAGGLE_API_TOKEN` 或 `KAGGLE_USERNAME` + `KAGGLE_KEY`）

> [!IMPORTANT]
> 所有凭据与历史榜单快照仅保存在你**本机**（默认数据目录：`~/.gemini/config/plugin-data/kaggle-cockpit`），所有 API 请求直连 Kaggle 官方接口，**不会经过任何第三方服务器**。

---

## 💬 对话使用示例

安装并启用后，可直接在 Antigravity 中对 Agent 说：

- **打开可视化面板**：「打开 Kaggle Cockpit 面板，查看关注比赛的排名、金牌线分差和今日剩余提交次数」
- **抓取最新全量榜单**：「帮我抓取 `santa-2026` 的最新全量榜单快照，对比上次看看金牌线内卷了多少」
- **记录实验防过拟合**：「把刚跑完的 `v3_blend` 实验记进面板，本地 CV 0.9125、算力 `colab-a100`，顺便看看今天还剩几次提交」
- **批量监控远端 Kernel**：「查一下我最近 5 个 Kaggle Kernel 的运行状态，如果有跑完的帮我拉取输出」
- **导入本地历史快照**：「扫描我本地的 `~/kaggle` 目录并导入所有历史榜单 CSV」

也可以在右侧辅助栏 `+` 菜单或左侧全局导航直接点击打开 **Kaggle Cockpit** 面板。

---

## 🧰 内置 MCP 工具一览

共注册 **14 个工具**（12 个模型+面板通用工具 + 2 个面板专用工具）：

| 工具名 | 用途 | 可见性 |
| :--- | :--- | :--- |
| `open_kaggle_cockpit` | 打开侧边栏 / 全屏交互式 **Kaggle Cockpit** 仪表盘 | Model + App |
| `get_kaggle_overview` | 汇总所有关注比赛、奖牌线分差、快照 Diff、UTC 配额、CV–LB 与 Kernel（支持 `refresh_live=False` 秒读缓存） | Model + App |
| `watch_competition` | 添加 / 更新 / 移除关注比赛（支持 slug 或完整 Kaggle 链接、方向、每日上限、目标奖牌） | Model + App |
| `fetch_leaderboard_snapshot` | 下载全量 Public Leaderboard CSV，计算官方奖牌线并与上一份快照做 Diff | Model + App |
| `list_competition_submissions` | 拉取最近提交记录，精确计算今日 UTC 配额与午夜重置倒计时 | Model + App |
| `submit_kaggle_file` | 提交本地预测文件到指定比赛（校验文件非空与存在性，建议先经用户确认） | Model + App |
| `list_kaggle_kernels` | 列出你的 Kaggle Kernels 并并发探测前 N 个实时运行状态 | Model + App |
| `get_kaggle_kernel_status` | 查询指定 `username/slug` Kernel 的实时状态与失败原因 | Model + App |
| `pull_kaggle_kernel_output` | 下载已完成 Kernel 的输出文件与运行日志到本地目录 | Model + App |
| `log_cv_experiment` | 记录本地 CV、可选 Public LB、提交 ref 与算力来源，监控 CV–LB 相关性 | Model + App |
| `delete_cv_experiment` | 按 ID 删除已记录的 CV vs LB 实验 | Model + App |
| `scan_local_workspace` | 扫描本地目录中的 `*-publicleaderboard*.csv` 与 `kernel-metadata.json` 并一键导入 | Model + App |
| `app_update_settings` | 持久化面板偏好（自动刷新间隔、本地工作区路径、当前比赛、置顶 Kernel） | App Only |
| `app_check_kernel_statuses` | 前端一键并发探测多个 Kernel 的最新运行状态 | App Only |

---

## 🛡️ 内置 Agent 护栏（`rules/AGENTS.md`）

插件自带轻量级竞赛安全守卫规则，约束 Agent 在协作时自动遵守：

1. **提交前必查 UTC 配额与确认**：执行 `submit_kaggle_file` 前先核对当日剩余提交次数、确认文件存在且非空，并向用户确认目标比赛、文件路径与提交说明。
2. **坚持 CV 与 LB 成对记录**：每次实验或提交后提示成对录入 CV、LB 及算力来源，确保过拟合告警准确。
3. **历史快照只增不删**：不覆盖或删除既有 `lb_snap/`、`lb_live/` 或快照历史，保持榜单变动可审计。
4. **与 Colab 联动时及时停机**：搭配 `colab-monitor` 运行远端训练后，提醒拉回 OOF/提交文件并及时释放云端 GPU 实例。

---

## 🛠️ 本地开发与目录结构

```text
kaggle-cockpit/
├── plugin.json                # Antigravity 插件元数据与快捷指令
├── mcp_config.json            # MCP Server 启动配置（uv）
├── assets/
│   ├── logo.svg               # 插件图标
│   ├── architecture.svg       # 系统架构与数据流矢量图
│   └── screenshots/           # README 界面效果截图（脱敏演示数据）
├── rules/AGENTS.md            # 内置竞赛安全护栏
├── skills/kaggle-cockpit/     # Agent Skill 使用指南
├── server/                    # Python MCP Server（analytics / client / settings / server）
│   ├── pyproject.toml
│   ├── uv.lock
│   └── tests/test_cockpit.py  # pytest 单元测试
├── ui/                        # TypeScript + esbuild 单文件 MCP App 前端
│   ├── src/
│   ├── build.mjs
│   └── dist/dashboard.html    # 预构建产物（安装无需 Node.js）
└── .github/workflows/ci.yml   # GitHub Actions CI（pytest + UI build）
```

常用开发命令：

```bash
# 运行 Python 单元测试
cd server && uv sync --extra dev && uv run pytest -v

# 修改 ui/src 后重新构建单文件面板 HTML
cd ui && pnpm install --frozen-lockfile && pnpm build
```

欢迎提交 Issue 或 PR，详情请参阅 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 🌐 English Summary

**Kaggle Cockpit** is an independent Antigravity plugin and interactive **MCP App** dashboard for managing Kaggle competitions directly inside your AI coding workspace.

### Key Features
- **Multi-Competition Overview**: Track watched competitions side-by-side with deadline countdowns, official medal zone badges (Gold / Silver / Bronze), score gaps to cutoffs and Rank #1, and UTC daily quota bars.
- **Full Leaderboard Snapshots & Diffs**: Downloads full Public Leaderboard CSVs, computes official Kaggle medal cutoffs, auto-detects metric direction (higher vs. lower is better), plots score-vs-cutoff trends, and diffs rank/cutoff deltas across snapshots.
- **Daily UTC Quota Guard**: Tracks today's UTC submission count (`COMPLETE` / `PENDING` / `ERROR`) with a live countdown to the `00:00 UTC` reset.
- **CV vs LB Correlation & Overfit Alerts**: Logs local CV alongside Public LB and compute source (`colab-a100`, `colab-l4`, `kaggle-gpu`, `local`), draws scatter plots, computes Pearson `r`, supports one-click LB prefill from submissions, and alerts when CV improves while LB degrades.
- **Kernel Monitor & Output Puller**: Lists your Kaggle Kernels, batch-probes live statuses (`RUNNING` / `COMPLETE` / `ERROR` + failure messages), pins priority kernels, and downloads outputs.
- **Local Workspace Auto-Discovery**: Scans `KAGGLE_WORKSPACE_DIR`, `~/kaggle`, or local folders for historical `*-publicleaderboard*.csv` files and `kernel-metadata.json`.
- **Resilient & Private**: Built-in exponential backoff for transient SSL/network/429/5xx errors with local cache fallback. Credentials (`~/.kaggle/access_token`, `~/.kaggle/kaggle.json`, or env vars) stay strictly local.

### Quick Install

```bash
# macOS / Linux
git clone https://github.com/houzhenghang/kaggle-cockpit.git ~/.gemini/config/plugins/kaggle-cockpit
uv --directory ~/.gemini/config/plugins/kaggle-cockpit/server sync
```

```powershell
# Windows (PowerShell)
git clone https://github.com/houzhenghang/kaggle-cockpit.git "$HOME\.gemini\config\plugins\kaggle-cockpit"
uv --directory "$HOME\.gemini\config\plugins\kaggle-cockpit\server" sync
```

A pre-built `ui/dist/dashboard.html` is committed, so **Node.js is not required** to use the plugin.

---

## 📄 License

Released under the [MIT License](LICENSE).
