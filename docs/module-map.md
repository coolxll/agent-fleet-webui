# 模块地图与开发速查 (Module Map)

本文档面向人类开发者与 AI Agent，提供重构后的代码目录职责总览、关键工程模式（门面 + `_hooks.py`）以及常见扩展食谱。系统整体分层与数据流请参见 [architecture.md](architecture.md)，领域实体请参见 [domain-models.md](domain-models.md)。

---

## 1. 后端模块地图 (`backend/agent_fleet/`)

### 1.1 应用入口与基础设施

| 路径 | 职责 |
| --- | --- |
| `main.py` | FastAPI 应用装配（`create_app`）、`lifespan` 启动迁移/中断任务对账/调度启动、动态版本号注入（`version.py`）、`AGENT_FLEET_CORS_ORIGINS` CORS 配置、鉴权中间件与 `web/dist` SPA 托管 |
| `settings.py` | `pydantic-settings` 统一配置入口（`AGENT_FLEET_*` 与 `.env`），含 `cors_origins`、`safe_dict()` 及脱敏 `__repr__` |
| `version.py` | `BASE_VERSION` 与多源版本元数据发现（`version.json` → 环境变量 → `git rev-parse HEAD` → fallback） |
| `db.py` | SQLAlchemy 引擎初始化、`create_all` 与事务上下文 `session_scope()` |
| `models.py` / `task_models.py` / `usage_models.py` / `herdr_models.py` / `paseo_models.py` | SQLite ORM 实体与领域模型定义 |

### 1.2 HTTP API 路由 (`backend/agent_fleet/api/`)

所有 API 路由统一挂载在 `/api` 前缀下：

| 模块 | 挂载方式 | 职责 |
| --- | --- | --- |
| `routes.py` | `main.py` 挂载 | 精简路由聚合器，通过 `include_router` 汇总下方 8 个领域路由，并重导出测试依赖的 helper 与 schema |
| `_shared.py` | 内部共享 | 跨路由复用的时间计算、过期判定（`_stale`）、运行时/安装/配额摘要序列化 helper |
| `system_routes.py` | `routes.py` 聚合 | 健康检查、版本/设置元数据、Attention 摘要、通知 Webhook 配置与 Outbox |
| `machine_routes.py` | `routes.py` 聚合 | 机器/主机/运行时列表、详情、启停与删除 |
| `inventory_routes.py` | `routes.py` 聚合 | `inventory.yaml` 读取/校验/保存、SQLite 主机 CRUD、SSH 连通性与 Controller 公钥诊断 |
| `fleet_view_routes.py` | `routes.py` 聚合 | Fleet 概览、Agent 矩阵（Matrix）、快照历史、双实例/双快照 Diff、Agent 视图与脱敏导出（`/api/export`） |
| `quota_routes.py` | `routes.py` 聚合 | 导入配额账号 CRUD、在线刷新、Antigravity OAuth Client 配置与全局配额快照 |
| `upgrade_routes.py` | `routes.py` 聚合 | 安装详情检查、单实例/批量 Agent 升级触发、升级任务进度与操作审计日志 |
| `scan_routes.py` | `routes.py` 聚合 | 手动全量/单机扫描触发、扫描任务进度历史与周期调度配置 |
| `session_routes.py` | `routes.py` 聚合 | 多机 Agent 会话列表、同步、脱敏 Transcript 读取、置顶与恢复命令 |
| `auth.py` | `main.py` 直接挂载 | `APIAuthMiddleware`（Bearer 鉴权与匿名只读策略）及认证状态接口 |
| `daemon_routes.py` | `main.py` 直接挂载 | Paseo / Herdr 守护进程只读观测缓存读取与显式刷新 |
| `paseo_routes.py` | `main.py` 直接挂载 | Paseo 专属只读观测与会话查询接口 |
| `quota_source_routes.py` | `main.py` 直接挂载 | Magpie 只读账号关联、后台轮询设置与状态接口 |
| `task_routes.py` | `main.py` 直接挂载 | 任务看板 CRUD、Handoff 预览/派发、中断恢复与交付门禁接口 |
| `usage_routes.py` | `main.py` 直接挂载 | 只读 Token 用量汇总查询与显式多机采集同步 |

### 1.3 CLI 命令行包 (`cli.py` + `cli_commands/`)

CLI 通过 PEP 621 `[project.scripts]`（`agent-fleet = "agent_fleet.cli:main"`）与根目录包装脚本 `scripts/agent-fleet` 暴露，遵循 Agent-First (AX) `--json` 契约：

| 模块 | 职责 |
| --- | --- |
| `cli.py` | 精简门面入口（`main()` 调度、全局异常转结构化 JSON 错误、向后兼容符号与 monkeypatch 钩子重导出） |
| `cli_commands/common.py` | `AgentFleetArgumentParser`、`resolve_cli_attr` 门面解析器、退出码常量（`0/1/2/130`）、JSON 输出与 stderr 日志抑制 |
| `cli_commands/parser.py` | 顶层与各子命令 `argparse` 参数树定义（统一支持前置/后置 `--json`） |
| `cli_commands/runtime_cmds.py` | `sync`、`runtimes`、`probe`、`scan` 子命令 |
| `cli_commands/fleet_cmds.py` | `matrix`、`compare`、`quotas`（含 `--refresh`）、`export` 子命令 |
| `cli_commands/session_cmds.py` | `sessions list`（含 `--sync`）、`transcript`、`resume`、`pin` 子命令 |
| `cli_commands/task_cmds.py` | `tasks list`、`create`、`show`、`update`、`handoff-preview`、`cancel`、`recover`、`deliver` 子命令 |
| `cli_commands/ops_cmds.py` | `daemons`（含 `--refresh`）、`usage`、`attention`、`updates`（含 `--refresh`）子命令 |
| `cli_commands/backup_cmds.py` | `backup`、`restore` SQLite 在线备份与离线安全恢复子命令 |

### 1.4 服务层包 (`backend/agent_fleet/services/`)

大型业务域统一拆分为「**精简门面文件 (`*_service.py`) + 领域子包 (`services/<domain>/`)**」结构：

| 门面文件 | 实现子包 | 职责与核心子模块 |
| --- | --- | --- |
| `session_service.py` | `services/sessions/` | 多机会话发现与 Transcript 解析：`_hooks.py`（门面钩子）、`collectors.py`（远端采集脚本）、`project_detect.py`（项目归属识别）、`sanitize.py`（敏感脱敏）、`store.py`（入库与查询）、`transcript.py`（记录解析） |
| `usage_service.py` | `services/usage/` | Magpie + 原生 Agent 用量采集与去重汇总：`aggregate.py`、`local_collector.py`、`remote_scripts.py`、`summary.py`（纯 SQLite 只读）、`sync.py` |
| `delivery_service.py` | `services/delivery/` | Mac SSOT SHA 锁定交付门禁：`models.py`、`git_ops.py`、`local_ff.py`、`pr_flow.py`、`orchestrator.py` |
| `notification_service.py` | `services/notifications/` | Webhook 异步通知与 Outbox 重试：`url_safety.py`（SSRF 与凭据脱敏）、`payload.py`、`storage.py`（原子 JSON 落盘）、`service.py` |
| `task_service.py` | `services/tasks/` | 任务看板与跨 Agent Handoff 执行：`_hooks.py`、`models.py`、`recovery.py`、`handoff.py`、`dispatch.py`、`lifecycle.py` |
| `action_service.py` | `services/actions/` | 受控远程运维动作：`_hooks.py`、`commands.py`（`UPGRADE_RULES`）、`executor.py`、`upgrade.py`（单机/批量升级与守护进程回收） |

其余聚焦型服务模块仍以单文件保持精简：
- **探测与同步**：`scanner.py`、`scan_service.py`、`persist.py`、`scheduler.py`、`inventory_sync.py`、`sqlite_inventory.py`、`ssh_key_service.py`
- **分析与运维**：`diff.py`、`export.py`、`updates.py`、`operation_service.py`、`attention_service.py`、`backup_service.py`、`restore_service.py`
- **守护进程与桥接**：`herdr_service.py`、`paseo_service.py`、`github_board_service.py`、`task_agent_bridge.py`、`xml_deconstruct.py`
- **配额提供商**：`quota_store.py`、`quota_providers.py`、`antigravity_quota.py`、`magpie_quota.py`、`qoder_quota.py`、`trae_quota.py`、`workbuddy_quota.py`

### 1.5 适配器、远端执行与清单 (`adapters/`、`remotes/`、`inventory/`)

| 目录 | 职责 |
| --- | --- |
| `adapters/` | `base.py`（`AgentAdapter` 基类与 `apply_scope`）、`registry.py`（注册表）、`sanitize.py`（三层脱敏出口），以及各 Agent 纯函数适配器（`agy.py`、`claude.py`、`codebuddy.py`、`codex.py`、`hermes.py`、`opencode.py`、`pi.py`、`qoder.py`） |
| `remotes/` | `executor.py`（本地/SSH/WSL/Windows 执行器）、`ssh.py`（OpenSSH 命令组装与别名保留）、`probe.py`（POSIX 只读探针与记录流解析）、`probe_win.py`（PowerShell 分片 Base64 探针） |
| `inventory/` | `loader.py`（Ansible YAML/INI 与项目 `inventory.yaml` 解析合并，不自动导入 `~/.ssh/config`） |

---

## 2. 门面模式与 `_hooks.py` Monkeypatch 约定

代码库在多个核心入口（`api/routes.py`、`cli.py`、`services/session_service.py`、`services/notification_service.py`、`services/task_service.py`、`services/action_service.py` 等）统一采用 **Facade + Hook Resolver** 模式：

1. **为什么保留顶层门面文件**：既有测试与外部调用大量依赖稳定导入路径，并直接通过 `monkeypatch.setattr(session_service, "build_runner", ...)` 或 `monkeypatch.setattr(cli, "get_settings", ...)` 注入测试替身。
2. **子模块如何解析钩子**：子包内通过轻量 `_hooks.py`（如 `sessions/_hooks.py` 的 `resolve_facade_attr`、`cli_commands/common.py` 的 `resolve_cli_attr`）从 `sys.modules` 动态查找门面模块属性，未打桩时回退到子模块默认实现。
3. **工程约束**：
   - 严禁在子模块顶层 `from agent_fleet.services import xxx_service` 形成循环导入；
   - 新增或迁移对外函数/依赖对象时，在对应门面文件的 `__all__` 与导入列表同步重导出；
   - 编写新测试时，纯逻辑优先直接测子模块函数，集成打桩优先针对门面模块属性。

---

## 3. 前端模块地图 (`web/src/`)

全前端遵循**零 `any` 约束**（`web/src/` 非测试代码禁止 `: any` / `as any`），并通过 Vitest 提供快速单元测试护栏：

| 路径 | 职责 |
| --- | --- |
| `api.ts` + `api/` | `api.ts` 作为向后兼容 barrel（重导出 `./api/index`）；`api/` 按领域拆分客户端基础层（`authFetch`、错误解析）、共享 TypeScript 类型与各业务域请求函数。另有独立域客户端 `daemonApi.ts`、`paseoApi.ts`、`taskApi.ts` |
| `styles.css` + `styles/` | `styles.css` 按原 CSS 级联顺序 `@import` `styles/` 下的 9 个分片（`tokens.css`、`base.css`、`components.css`、`modals.css`、`workbench.css`、`drawers-settings.css`、`sessions.css`、`tool-cards.css`、`quotas.css`）；局部视图样式位于 `views/{daemons,taskBoard}.css` |
| `hooks/usePolling.ts` | 零依赖轮询 Hook（`usePolling`）与纯函数调度器（`createPollingController`）：内置异步防重入（`inFlight`）、标签页隐藏暂停（`pauseWhenHidden`）、切回可见刷新（`refreshOnVisible`）与组件卸载清理 |
| `hooks/useHashRoute.ts` | Hash 深链路由 Hook（`useHashRoute`）与纯函数解析器：同步 `#machines?host=...`、`#tasks?task=...`、`#sessions?id=...`、告警直达链接与浏览器前进/后退 |
| `context/UpgradesContext.tsx` | 全局升级任务状态上下文 |
| `i18n/` | 中英文双语词典（`locales.ts`）与 React 上下文（`index.tsx`），由 `locales.test.ts` 保证中英 key 完全对齐 |
| `utils/` | 通用纯函数工具（`favicon.ts`、`xmlDeconstruct.ts`） |
| `views/TaskBoardView.tsx` + `views/taskBoard/` | 任务看板容器与子模块（`GitHubPipelineBoard`、`GitHubModals`、`LocalTaskColumns`、`LocalTaskModal`、`TaskRecoveryPanel`、`helpers.ts`） |
| `views/DaemonsView.tsx` + `views/daemons/` | 守护进程看板容器与子模块（`DaemonsToolbar`、`MachineDaemonsView`、`DaemonRowsView`、`helpers.ts`、`types.ts`） |
| `views/MachinesView.tsx` + `views/machines/` | 机器管理工作台与子模块（`GettingStartedCard`、`MachinesToolbar`、`MachinesWorkbench`、`MachinesTable`、`helpers.ts`） |
| `views/UsageView.tsx` + `views/usage/` | Token 用量统计视图及拆分出的图表/表格/格式化子模块 |
| `views/SessionsView.tsx` + `views/sessions/` | 多机 Agent 会话浏览器及拆分出的侧栏/对话流/过滤子模块 |
| `views/AgentsView.tsx` + `views/agents/` | 按 Agent 聚合的跨机配置视图及拆分出的摘要/卡片/详情子模块 |
| 其他轻量视图 (`views/`) | `Matrix.tsx`、`QuotasView.tsx` |
| `components/ToolCallView.tsx` + `components/toolCall/` | 会话工具调用结构化渲染器及拆分出的格式/守卫子模块 |
| `components/SettingsModal.tsx` + `components/settings/` | 系统设置中心弹窗及拆分出的各标签页子模块（认证、通知、调度、备份等） |
| 其他共享组件 (`components/`) | `AgentDetail`、`AgentIcon`、`AttentionDrawer`、`ErrorBoundary`、`HostConfigModal`、`InstallationDrawer`、`InventoryManager`、`InventoryModal`、`OperationsDrawer`、`QuotaAuthSettingsModal`、`QuotaPanel`、`QuotaSourceSettings`、`TasksDrawer`、`TranscriptFormatter`、`UpgradeModal` |
| `__tests__/` | Vitest 单元测试套件（9 文件 / 92 用例）：`api.test.ts`、`apiModules.test.ts`、`hashRoute.test.ts`、`locales.test.ts`、`taskAndDaemonApi.test.ts`、`usePolling.test.ts`、`viewHelpers.test.ts`、`phase4ViewHelpers.test.ts`、`xmlDeconstruct.test.ts` |

---

## 4. 常见开发食谱（How to Add）

### 4.1 新增一个后端 API 端点
1. 在 `backend/agent_fleet/api/` 中找到对应领域路由（或新增 `<domain>_routes.py` 并在 `api/routes.py` 中 `include_router` 注册）。
2. 将业务逻辑下沉到 `services/`，确保所有 `GET` 端点幂等、零外部网络阻塞、零静默写库；敏感字段一律经 `adapters/sanitize.py` 脱敏。
3. 若路由涉及写操作，确认已受 `APIAuthMiddleware` 保护，避免绕过 Bearer 鉴权。
4. 在 `tests/` 补充接口测试，运行 `.venv/bin/python -m ruff check backend tests scripts` 与对应 `pytest` 套件。

### 4.2 新增或拆分一个后端服务
1. 业务逻辑超过单文件清晰承载上限（约 500–600 行）时，在 `backend/agent_fleet/services/<domain>/` 下按单一职责拆分纯函数、持久化与编排子模块。
2. 保留 `services/<domain>_service.py` 作为精简门面文件，在 `__all__` 中重导出对外符号；子模块需要支持测试打桩的外部依赖通过 `_hooks.py` 动态解析。
3. 异常捕获尽量收窄到明确类型，仅在顶层隔离边界保留宽泛兜底并脱敏记录日志。
4. 运行 `ruff check` 与受影响模块的全量回归测试，确认既有 `monkeypatch` 全部通过。

### 4.3 新增一个 CLI 子命令
1. 在 `backend/agent_fleet/cli_commands/` 中对应领域文件（如 `fleet_cmds.py`、`ops_cmds.py` 或新文件）实现 `cmd_<name>(settings, args)`。
2. 在 `cli_commands/parser.py` 注册子解析器并调用 `_add_json_flag(...)`，保证 `--json` 前置/后置均可生效；严格遵循 AX 契约（stdout 纯净单文档 JSON，错误走 `_emit_error` 输出结构化 stderr JSON 并使用退出码 `0/1/2/130`）。
3. 在 `cli_commands/__init__.py` 与 `cli.py` 重导出新命令函数，并同步更新 `skills/agent-fleet/SKILL.md`。
4. 在 `tests/test_cli.py` 补充 `--json` 正常与报错路径用例，并运行 `./scripts/agent-fleet --help` 冒烟验证。

### 4.4 新增一个前端视图或轮询面板
1. 在 `web/src/api/` 对应领域模块声明强类型接口与请求函数，并经 `web/src/api/index.ts` 重导出（保持 0 `any`）。
2. 在 `web/src/views/` 创建容器视图；若视图较复杂，按 `views/<feature>/` 拆分纯 helper 与子组件。
3. 需要周期刷新的界面统一使用 `usePolling(callback, intervalMs, options)`，避免手写 `setInterval` 导致请求重叠或后台空转。
4. 在 `web/src/i18n/locales.ts` 同步补全 `en` 与 `zh` 文案，并在 `web/src/__tests__/` 为纯 helper 补充 Vitest 单测。
5. 在 `web/` 下执行 `npm run typecheck && npm run test && npm run build` 全部通过。

### 4.5 新增一个 Agent 适配器
1. 在 `backend/agent_fleet/adapters/<agent>.py` 继承 `AgentAdapter`，实现纯函数 `probe_spec`、`detect`、`discover_config`、`parse_config`（仅消费 `RemoteFacts`）。
2. 在 `adapters/registry.py` 注册适配器。
3. 在 `tests/fixtures/` 添加脱敏/含伪造凭据的配置样本，在 `tests/test_adapters.py` 与 `tests/test_sanitize.py` 验证字段解析正确且零敏感凭据泄露。
