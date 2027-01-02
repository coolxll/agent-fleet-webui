# Agent Fleet WebUI — Agent 工程指南

跨多机、多平台（macOS / Linux / Windows / WSL）的 AI Coding Agent 控制面板与管理系统。

---

## 1. 架构与运行基准

- **后端**：Python 3.12+（推荐 3.13）、FastAPI、Uvicorn、SQLAlchemy、Pydantic-Settings、OpenSSH（原生客户端）。入口 `backend/agent_fleet/`，CLI 门面 `backend/agent_fleet/cli.py` + `backend/agent_fleet/cli_commands/`（包装脚本 `scripts/agent-fleet`，PEP 621 入口 `agent-fleet`）。
- **前端**：Node 20+、React 18、TypeScript、Vite、Vitest（`web/`）。
- **存储与配置**：SQLite（`data/fleet.db`）与本地配额元数据（`data/`）；所有路径与配置必须走 `agent_fleet.settings.Settings` 及 `AGENT_FLEET_*` 环境变量，**严禁硬编码主机绝对路径**。
- **交付形态**：生产模式由 FastAPI 单进程托管 `web/dist`；开发模式通过 `./start.sh --dev` 启动 FastAPI + Vite 代理。
- **架构索引**：详细设计见 [docs/architecture.md](docs/architecture.md)、[docs/module-map.md](docs/module-map.md)、[docs/domain-models.md](docs/domain-models.md) 与 [docs/README.md](docs/README.md)。

---

## 2. 脱敏与安全红线（不可违背）

1. **零敏感信息泄露**：严禁在日志、API/CLI 输出、报错信息、测试夹具或提交记录中硬编码或暴露任何 Token、API Key、Cookie、私钥、密码、URL Query Secret 或真实私有主机路径/凭据文件。
2. **统一脱敏出口**：所有配置值、URL、告警与错误信息在对外返回前必须经 `agent_fleet.adapters.sanitize`（`redact_value`、`sanitize_text`、`mask_url`、`sanitize_object`、`is_secret_key`）过滤。
3. **外部输入边界防护**：严格校验路径安全与 SSRF 拦截；未获用户明确授权，严禁执行会产生远端副作用的实机操作、密钥变更或删除操作。
4. **物理资源安全**：**本地数据库记录清空 ≠ 远端进程已停止**；共享主机/工作区写操作必须持有原子互斥租约，未验证状态标记为 `unknown`。
5. **在线存储安全**：运行中 SQLite 备份必须使用原生一致备份 API（严禁裸拷贝活跃 DB）；恢复/迁移须具备离线检测、前置安全快照、原子替换与失败回滚。

---

## 3. 核心接口与工程契约

- **读操作隔离**：所有 `GET` 及只读 CLI 命令（`runtimes`/`matrix`/`compare`/`quotas`/`daemons`/`tasks list`）必须幂等、零外部网络阻塞、零静默写库；分页/截断参数不得影响底层实体生命周期；外部 Webhook/通知统一走异步持久化 Outbox + 指数退避。
- **异步长任务 FSM**：派发前持久化初始态，退出时（成功/失败/超时/异常）强制回填终态；终态不可回退；进程重启时将未决任务显式对账为 `unknown`。
- **CLI Agent-First (AX) 契约**：
  - 所有子命令统一支持 `--json`（可置于子命令前或后），保证 `stdout` 输出**纯净单文档 JSON**；
  - `--json` 模式下全部报错（含参数校验错误、状态冲突、内部异常）仅向 `stderr` 输出结构化 JSON（`{"ok": false, "error": {"code", "message", "exit_code", ...}}`），`stdout` 保持为空，且禁止触发阻塞式交互提示；
  - 语义退出码：`0` 成功，`1` 运行时/存储/状态冲突错误，`2` 参数校验或目标选择器未找到，`130` 中断。
  - CLI 变更须与 [skills/agent-fleet/SKILL.md](skills/agent-fleet/SKILL.md) 保持 100% 同步。
- **构建确定性与溯源**：前端安装强制使用 `npm ci`；发布标签须校验 SemVer 并绑定精确 Git SHA，制品注入版本/SHA/构建时间并通过容器冒烟测试。

---

## 4. 确定性检查、测试与构建命令

Python 静态检查与测试配置统一收敛在 [pyproject.toml](pyproject.toml)，提交前必须全部通过：

```bash
# Python 静态检查（Ruff 护栏）
.venv/bin/python -m ruff check backend tests scripts

# 后端全量测试（支持并行）
PYTHONPATH=backend .venv/bin/python -m pytest tests/ -n auto --dist=loadscope -q

# 定向单测（示例）
PYTHONPATH=backend .venv/bin/python -m pytest tests/test_cli.py -v

# CLI 入口与帮助检查
./scripts/agent-fleet --help

# 前端类型检查、单元测试与生产构建
cd web && npm run typecheck && npm run test && npm run build

# 本地集成 / 开发服务启动
./start.sh        # 托管 web/dist
./start.sh --dev  # FastAPI + Vite 热重载
```

---

## 5. 协作与交付规范摘要

完整 Issue/PR 闭环模板、三阶段 Self-Review 清单、有界 2 轮 Review 与 Git Worktree 清理流程已归档至 **[docs/delivery-workflow.md](docs/delivery-workflow.md)**。核心底线：

- **分支与粒度**：一个 Issue 对应一个小而可验收的 PR；从最新 `main` 切出命名分支，不夹带无关格式化变动。
- **子 Agent 红线**：按文件正交拆分（每次 ≤2–3 个）；子 Agent **严禁**自行 `git commit`/`git push`、重启服务或越界改文件。
- **高风险 Review 与收尾**：涉及鉴权、数据库迁移、多机长连接或对外契约须过只读 Reviewer（仅 P0/P1 阻断，最多 2 轮收敛）；任务结束时 `git worktree list` 除主工作区外须清零。
