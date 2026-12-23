# MCP 服务端接入设计（AI Brain 作为 MCP Server）

---
**版本信息**

| 项目 | 值 |
|------|------|
| 功能版本 | v1.0-design |
| 适用系统版本 | 当前主干（DB-first，PostgreSQL 事实源） |
| 文档状态 | Draft（待评审） |
| 最后更新 | 2026-12-23 |

## 文档定位

本文设计让 **IT AI Brain 作为 MCP（Model Context Protocol）Server**，对外部 AI Agent（Claude Code、Cursor、Codex、自建测试 Agent、CI 中的 Agent 等）开放受控的数据读写能力：人员在 AI Agent 里通过 MCP 工具完成「自动化测试后登记 Bug」「开发完成任务后提交工作项」「查询任务/Bug/需求上下文」等动作。

方向上是 **向外提供 MCP（Server）**，不是把外部 MCP 当成新插件接入（后者已由 `plugins` 域的 `mcp_tool` 动作承担）。本设计不替代现有 REST API；MCP 只是既有业务 service 的一层**协议适配 + 凭证鉴权 + 审计边界**，所有业务规则、权限、产品范围、幂等和审计仍复用现有实现。

## 背景与现状

### 已有可复用能力

| 能力 | 现状 | 路径 |
|------|------|------|
| 用户与鉴权 | 本地账号 + 钉钉登录签发 HS256 JWT（`Authorization: Bearer`），默认 8 小时过期 | `app/core/security.py`、`app/api/deps.py` |
| RBAC 与数据范围 | `users` / `roles` / `permissions` / `role_permissions` / 用户 scope（`scope_summary`），产品范围校验 `require_product_scope` | `app/core/roles.py`、`app/services/product_scope.py` |
| Bug 域 | `POST /api/bugs` 登记、`PATCH /api/bugs/{id}` 更新、状态机 `BUG_STATUS_TRANSITIONS`、`source` 枚举含 `ai_auto_test`、审计事件 `bug.created` / 写权限 `bug.manage` | `app/services/bugs.py`、`app/services/bug_lifecycle.py` |
| 研发协同 | 工作项 `claim`（返回一次性 `lease_token`，60–1800s 租约）/ `submit`（`attempt_id + lease_token + version + idempotency_key`）/ `review`，`rd_command_idempotency_records` 幂等 | `app/services/rd_work_item_scheduler.py`、`app/api/routers/rd_collaboration.py` |
| AI 助手确定性工具 | 服务端 read-model 工具（delivery progress、pending reviews、bugs、iteration 等） | `app/services/assistant_tools.py` |
| 外部 MCP 调用（客户端方向） | 插件运行时已手写 JSON-RPC 2.0 `tools/call` 调用，说明无需引入 SDK 也可与 MCP 生态互通 | `app/services/plugin_invocation_runtime.py` |
| 审计 | `audit_events` 表 + 各域 `record_audit_event` | 各 service |
| 测试模式 | 业务 service 同时支持 PostgreSQL repository 与内存 `MemoryStore` 测试分支 | 各 service |

### 关键缺口

1. **没有面向 Agent 的长期凭证**：现有 JWT 绑定登录态、8 小时过期，无法给 Claude Code / Cursor / CI Agent 这类长期进程安全下发；也没有「仅限某几个工具」的细分授权。
2. **没有 MCP 协议入口**：后端只有 REST，Agent 无法通过 MCP 的 `tools/list` / `tools/call` 发现和调用能力。
3. **人工提交工作项的链路不完整**：`claim` / `submit` 现有 REST 支持真人席位（`human_user` seat 匹配 `actor.id`），但要求先 claim 拿 `lease_token` 再在租约内 submit，且**没有续租/心跳接口**；开发者通过 Agent 完成后提交，需要明确的提交流程设计。
4. **自动化 Bug 登记的防重与可信度**：`source=ai_auto_test` 在没有 `reproduce_steps` 时会落 `needs_info`，但没有「同一用例 + 同一提交 + 同一失败签名」的防重指纹，Agent 重跑容易刷出重复 Bug。

## 设计目标

1. 提供标准 MCP over HTTP 端点（Streamable HTTP / JSON-RPC 2.0），支持 `initialize`、`tools/list`、`tools/call`，可被 Claude Code、Cursor、Codex 等主流客户端直接接入。
2. 访问控制完全继承系统账号权限：**MCP 凭证代表某个真实用户（或服务账号）**，有效权限 = 用户有效 RBAC 权限 ∩ 凭证 scopes ∩ 产品数据范围，不新增任何旁路授权。
3. 所有写动作可审计、可幂等、可关闭：每次调用写入调用记录与 `audit_events`，审计 `actor_id` 归属到凭证绑定用户并带凭证标识。
4. 高影响动作不通过 MCP 直接执行：删除 Bug、部署、审批/确认类动作、修改权限与配置一律不在 MCP 工具清单里。
5. 先覆盖两条主场景：
   - 自动化测试 Agent：`bug_create`（必要时 `bug_patch_status` / `bug_comment` 补充复现信息）。
   - 开发完成提交：`work_item_list` → `work_item_claim` → `work_item_submit`（附 commit、分支、测试证据）。
6. 凭证管理有界面（创建、一次性明文展示、轮换、吊销、最近使用与调用日志），并有帮助文档与客户端配置示例。

## 非目标（本期不做）

1. 不做 MCP 资源订阅/提示词模板（`resources/*`、`prompts/*`）与 sampling 能力；仅实现 `tools/*`。
2. 不做远程 SSE 长连接会话（用无状态 HTTP，客户端每次带 Bearer 即可）。
3. 不让 MCP 工具直接触发 AI 任务执行、模型网关调用、知识导入、部署、定时作业运行等后台编排动作。
4. 不新增业务绕过逻辑：MCP 工具不直接改表，必须调用现有 service；不放开 AI 草案自动确认。
5. 本期不把外部 MCP 工具反向注册进 AI 助手对话（助手接入外部 MCP 另案评估）。

## 总体架构

```text
外部 AI Agent（Claude Code / Cursor / Codex / 测试 Agent / CI）
        │  Authorization: Bearer <mcp token>
        ▼
POST /api/mcp  (FastAPI 路由，JSON-RPC 2.0，无状态)
        │ 1. 校验 mcp token（hash 比对、状态、过期、scope）
        │ 2. 映射到用户 → 加载 RBAC 权限 + 数据范围
        │ 3. 校验工具白名单（token.scopes）与工具级权限
        ▼
MCP 工具分发器（tools/list / tools/call）
        │  工具实现 = 薄适配层，直接调用既有 service
        ├─ bug_create / bug_get / bug_list / bug_update_status
        ├─ work_item_list / work_item_get / work_item_claim / work_item_submit
        ├─ requirement_list / requirement_get（只读）
        └─ knowledge_search（只读，按权限过滤）
        ▼
现有业务 service（bugs / rd_work_item_scheduler / bug_listing / product_scope / …）
        ▼
PostgreSQL 结构表 + audit_events + mcp_tool_invocations
```

设计要点：

- **MCP 层不做业务判断**：枚举校验、状态机、产品范围、幂等、审计全部下沉到现有 service；MCP 层只负责协议编解码、凭证→用户映射、工具级权限与入参/出参 Schema 校验。
- **无状态**：不使用 `Mcp-Session-Id` 强会话；每个请求独立完成鉴权。客户端如发送 `Mcp-Session-Id` 也不影响行为（可忽略）。
- **不引入新依赖**：按现有插件运行时手写 JSON-RPC 的方式实现最小协议面，避免为一个端点引入 `mcp` Python SDK。

## 身份与凭证模型

### 凭证形态

- 新增 **MCP 访问令牌（MCP Access Token / PAT）**，格式：`eaib_mcp_<token_id>_<32字节随机串>`，总长 ≤ 96 字符。
- 服务端只存 `token_hash = sha256(token)`（参考执行器 `ai_executor_runners.token_hash` 的做法）与 `token_prefix`（前 14 位，用于界面识别）；明文只在创建/轮换响应里出现一次。
- 令牌绑定 `user_id`（个人令牌）或 `service_account_id`（可选服务账号，P1 再做）；**首期只支持绑定真实用户**，避免另建一套主体。
- 令牌带 `scopes`（工具名或 `group:*` 形式，如 `bugs:*`、`work:*`、`bugs.create`），默认最小集合；带 `expires_at`（可空=长期，建议默认 90 天）和 `status`（`active/revoked/expired`）。
- 校验请求头：优先 `Authorization: Bearer <token>`；兼容 `X-MCP-Token`。校验失败统一 401，不泄露令牌是否存在。

### 有效权限计算

```text
effective_permissions = 用户有效 RBAC 权限（含 admin 特例）
                        ∩ 令牌 scopes 允许的工具集合
                        ∩ 工具自身声明的最低权限 / 角色
```

数据范围仍由 `require_product_scope(user, product_id)` 在 service 内校验：令牌不能突破调用者的产品范围授权。

### 审计归属

- `audit_events.actor_id = token.user_id`（真实用户），`payload` 中追加 `via: "mcp"`、`mcp_token_id`、`mcp_token_prefix`、`mcp_client`（`tools/call` 的 `clientInfo` 或 User-Agent）、`request_trace_id`。
- 额外写一张 `mcp_tool_invocations` 调用记录表（见数据模型），用于调用量、失败率、耗时、按工具/令牌排查；只存参数摘要（脱敏、截断），不存完整 evidence 大文本。

## MCP 协议实现

### 端点

`POST /api/mcp`，`Content-Type: application/json`，响应 `application/json`（也接受客户端 `Accept: application/json, text/event-stream`，但返回普通 JSON，符合 Streamable HTTP 对非流式响应的约定）。

### 支持的方法

| JSON-RPC method | 行为 |
|---|---|
| `initialize` | 返回 `protocolVersion`（协商，支持 `2025-03-26` / `2024-11-05`）、`capabilities: { tools: {} }`、`serverInfo: { name: "it-ai-brain", version }` |
| `notifications/initialized` | 通知无响应体，返回 202/204 |
| `ping` | 返回空对象 |
| `tools/list` | 返回当前令牌可见的工具（已按 token scopes 与用户权限过滤），每个工具带 `name`、`description`、`inputSchema`（JSON Schema）、`annotations`（`readOnlyHint` / `destructiveHint` / `idempotentHint`） |
| `tools/call` | 校验 `name + arguments`，调用适配器，返回 `content: [{type:"text", text: "<JSON>"}]` 与 `structuredContent` |

未识别的方法返回 JSON-RPC `-32601`；参数非法 `-32602`；业务错误通过 `tools/call` 的 `isError: true` 返回（并在 `content[0].text` 中放 `{code, message, retryable}`），与现有 REST 错误码一致。`trace_id` 随响应透传，便于在「审计与运行」中定位。

### 工具清单（P0）

约定：所有写工具**必须**带 `idempotency_key`（调用方生成，UUID 或业务指纹），服务端复用现有幂等表或在适配器层做幂等。

| 工具名 | 方向 | 最低权限 | 说明 |
|---|---|---|---|
| `product_list` | 只读 | `product.read` | 列出调用者有权限的产品（id/name/code），供 Agent 选 `product_id` |
| `bug_list` | 只读 | `bug.read` | 透传现有列表筛选：`product_id`、`status`、`severity`、`assignee`、`created_by`、`title`，分页 |
| `bug_get` | 只读 | `bug.read` | 单个 Bug 详情（含复现步骤、证据、状态历史摘要） |
| `bug_create` | 写 | `bug.manage` | 登记 Bug。`source` 限定 `ai_auto_test` / `manual_test`；必填 `product_id`、`title`、`severity`、`description`；`reproduce_steps`、`evidence`、`version_id`、`module_code`、`requirement_id`、`related_task_id`、`assignee` 可选；`idempotency_key` 必填；内部去重指纹见下文 |
| `bug_update_status` | 写 | `bug.manage` | 仅允许按状态机流转（`ensure_bug_status_transition`）；`resolved/verify` 类动作不越过角色边界（`test.bug.verify` 校验在 P1 讨论） |
| `work_item_list` | 只读 | `delivery.rd_collaboration.read` | 按 `run_id` 或 `product_id` 列出工作项摘要（状态、负责人、版本号、是否当前用户席位） |
| `work_item_get` | 只读 | `delivery.rd_collaboration.read` | 单个工作项详情（目标、验收标准、当前 attempt、依赖） |
| `work_item_claim` | 写 | `delivery.rd_collaboration.work` | 认领工作项，复用 `claim_work_item`；`lease_seconds` 60–1800；返回 `attempt_id` 与 `lease_token`（**注意：`lease_token` 返回给 Agent，仅当次对话上下文使用，不落日志**） |
| `work_item_submit` | 写 | `delivery.rd_collaboration.work` | 提交工作项，复用 `complete_attempt`；入参 `work_item_id`、`attempt_id`、`lease_token`、`version`、`output`、`evidence`、`idempotency_key` |
| `requirement_list` / `requirement_get` | 只读 | `requirement.read` | 为工作项/Bug 提供需求上下文 |
| `knowledge_search` | 只读 | `knowledge.search` | 复用现有权限过滤检索，限量返回片段与来源引用 |

P1 候选：`bug_add_evidence`（追加复现证据/图片）、`work_item_renew_lease`（续租，见风险）、`acceptance_run_report`（回写验收验证结果，走现有 acceptance 域）。**明确不开放**：删除 Bug、推进整改需求（`promote-ai-task`）、评审决策 `review/decide`、部署/回滚、配置/权限/角色写、AI 任务启动/取消、定时作业运行。

### 自动化测试 Bug 登记：防重与证据

1. **去重指纹**：`fingerprint = sha256(product_id + case_id/模块 + title归一化 + 首次失败堆栈前 N 行)`。适配器在 `bug_create` 时查询未关闭的同类 `source=ai_auto_test` Bug：命中则**不新建**，返回既有 Bug 并在响应中标 `deduplicated: true`、`matched_bug_id`；重复次数累加到 `evidence.run_count`。
2. **证据必填**：`reproduce_steps` 非空；`evidence` 至少含 `case_id`（或验收用例 ID）、`commit_sha`/构建号、日志片段或截图对象引用、执行环境。缺 `reproduce_steps` 保持现有规则落 `needs_info`，不伪装成已复现。
3. **幂等**：`idempotency_key` 由调用方（Agent）提供；同一 key 重放返回原 Bug，不重复创建。适配器用 `mcp_tool_invocations` 做幂等键唯一约束或复用 `rd_command_idempotency_records` 风格记录。

### 开发提交：工作项提交流程

现有 `claim` 要求调用者匹配 `owner_seat`（`human_user` 席位匹配 `user.id`），`submit` 要求持 `attempt_id + lease_token + version`，租约默认 60–1800 秒且无续租接口。推荐两种落地路径，P0 先取 A：

- **路径 A（复用现有接口，零后端语义变更）**：Agent 在「准备提交」时先 `work_item_claim` 获取租约，紧接着 `work_item_submit` 提交结果；远端提交、CI 通过等长耗时步骤放在 claim 之前完成。租约窗口用于提交动作本身，足够。
- **路径 B（P1，保真长任务）**：新增 `POST /api/delivery/rd-work-items/{id}/renew` 续租接口（MCP 工具 `work_item_renew_lease`），允许在租约内周期续期，用于「开发者在 Agent 里持续编码」的长流程；需在 spec 中补充续租上限与超时语义。

提交时必须上传 `evidence`：commit SHA、分支、测试/构建结果（沿用 `ai_executor_runner_rd_completion` 对结构化证据的字段约定），`output` 写明变更摘要与自测说明。MCP 层**不能伪造** `runner://` 等信任域证据；人工提交的证据类型与验收门禁要求（`file_contains` 等）保持一致，由后续 review 与质量门禁判定，MCP 只能提交事实。

## 数据模型

新增迁移 `131_mcp_server_access.sql`（additive、可重复执行）：

```sql
-- 1) MCP 访问令牌
CREATE TABLE IF NOT EXISTS mcp_access_tokens (
  id text PRIMARY KEY,
  name text NOT NULL,
  user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_prefix text NOT NULL,
  token_hash text NOT NULL UNIQUE,
  scopes jsonb NOT NULL DEFAULT '[]'::jsonb,     -- 工具名或 "group:*"
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active', 'revoked', 'expired')),
  expires_at timestamptz,
  last_used_at timestamptz,
  last_client text,
  created_by text REFERENCES users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  revoked_at timestamptz,
  revoked_by text REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_mcp_tokens_user_status ON mcp_access_tokens(user_id, status);

-- 2) 调用记录（脱敏摘要）
CREATE TABLE IF NOT EXISTS mcp_tool_invocations (
  id text PRIMARY KEY,
  token_id text NOT NULL REFERENCES mcp_access_tokens(id) ON DELETE CASCADE,
  user_id text NOT NULL,
  tool_name text NOT NULL,
  request_hash text NOT NULL,          -- 参数规范化哈希（幂等与防重）
  idempotency_key text,
  status text NOT NULL,                -- ok / error / denied
  error_code text,
  trace_id text,
  duration_ms integer,
  params_summary jsonb NOT NULL DEFAULT '{}'::jsonb,  -- 截断脱敏，不含 lease_token/大证据
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_mcp_invocations_token_time ON mcp_tool_invocations(token_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_mcp_invocations_idem
  ON mcp_tool_invocations(token_id, tool_name, idempotency_key)
  WHERE idempotency_key IS NOT NULL AND status = 'ok';
```

新增权限（`131` 迁移同时写入）：

| 权限码 | 名称 | 默认授予 |
|---|---|---|
| `mcp.token.manage` | 管理自己的 MCP 令牌 | `admin`、`developer`、`tester`、`qa`（待定）、`product_owner`、`rd_owner` |
| `system.mcp.tokens.manage` | 管理平台全部 MCP 令牌 | `admin` |

菜单：`系统管理 → MCP 接入`（页面 `/system/mcp-tokens`，管理员可见全部令牌；个人中心增加「我的 MCP 令牌」卡片，用户自助创建/吊销自己的令牌）。菜单与权限种子在迁移中 `INSERT ... ON CONFLICT DO NOTHING`。

## API 设计

### 令牌管理（REST，复用现有鉴权）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET /api/mcp/tokens` | 列出令牌 | `admin` 看全部；普通用户仅自己的 | 返回 `id/name/token_prefix/scopes/status/expires_at/last_used_at/last_client`，绝不返回 hash/明文 |
| `POST /api/mcp/tokens` | 创建 | `mcp.token.manage`（管理员可代建并指定 `user_id`） | 入参 `name/scopes/expires_in_days/user_id?`；响应一次性返回 `token` 明文与 `token_prefix` |
| `POST /api/mcp/tokens/{id}/rotate` | 轮换 | 同上（仅本人或管理员） | 生成新明文并替换 hash，旧值立即失效 |
| `DELETE /api/mcp/tokens/{id}` | 吊销 | 同上 | `status=revoked`，保留记录用于审计 |
| `GET /api/mcp/invocations` | 调用日志 | `admin` 或令牌本人 | 分页、按 token/tool/status 筛选 |

### MCP 端点

`POST /api/mcp`：见协议章节。鉴权仅认 MCP Token（JWT 不适用于该端点，避免拿登录态混用），校验顺序：Header → hash 查表 → status/expiry → user 状态 → RBAC snapshot → scopes → 工具分发。

### 工具 Schema 示例

`bug_create` 的 `inputSchema`（节选）：

```json
{
  "type": "object",
  "properties": {
    "idempotency_key": { "type": "string", "minLength": 8 },
    "product_id": { "type": "string" },
    "version_id": { "type": "string" },
    "title": { "type": "string", "maxLength": 200 },
    "severity": { "enum": ["blocker", "critical", "major", "minor"] },
    "description": { "type": "string" },
    "reproduce_steps": { "type": "array", "items": { "type": "string" } },
    "evidence": { "type": "object" },
    "source": { "enum": ["ai_auto_test", "manual_test"], "default": "ai_auto_test" },
    "assignee": { "type": "string" }
  },
  "required": ["idempotency_key", "product_id", "title", "severity", "description"]
}
```

`tools/call` 成功响应：

```json
{
  "jsonrpc": "2.0", "id": 7,
  "result": {
    "content": [{ "type": "text", "text": "{\"id\":\"bug_xxx\",\"status\":\"open\",\"deduplicated\":false}" }],
    "structuredContent": { "id": "bug_xxx", "status": "open", "deduplicated": false },
    "isError": false
  }
}
```

失败响应：`isError: true`，`content[0].text` 为 `{"code":"BUG_STATE_INVALID","message":"..."}`，同时写入 `mcp_tool_invocations.status='error'`。

## 安全与治理

1. **凭证不落日志**：`Authorization` 头、`lease_token`、`evidence` 原文不进入 `mcp_tool_invocations.params_summary`、`audit_events.payload` 与执行日志；调用摘要只存哈希与截断文本。
2. **最小权限默认值**：创建令牌时默认只勾选只读工具 + 明确勾选写工具；未勾选的工具不出现在 `tools/list`，`tools/call` 直接 403 并记审计。
3. **工具级保护**：
   - `destructiveHint=true` 的工具（如 `bug_update_status` 到 `closed`、工作项 `cancel`）本期不提供或要求令牌显式 scope；关闭类动作建议只在 Web 端人工做。
   - 不接受 Agent 传 `created_by/actor_id/assignee 角色`；`created_by` 永远取令牌绑定用户。
4. **防重与限流**：单令牌默认 60 次/分钟、`bug_create` 1 次/秒的轻量限流（Redis 计数或进程内滑动窗口，按部署形态定）；同一 `idempotency_key` 重放返回原结果。
5. **注入与越权**：工具入参一律按 Schema 强校验、拒绝未知字段（沿用现有 `_StrictModel` 风格）；只读工具结果裁剪字段，不回传密码哈希、Token、内部配置；`knowledge_search` 继承现有 DB 层权限过滤，不返回未授权片段。
6. **审计闭环**：令牌创建/轮换/吊销写 `audit_events`（`mcp_token.created/rotated/revoked`）；每次 `tools/call` 写 `mcp_tool_invocations`，高风险工具同时追加业务域审计（如 `bug.created` 带 `via: mcp`）。
7. **可关闭**：提供系统设置开关 `MCP_SERVER_ENABLED`（默认 `false`，管理员在系统设置/环境变量显式开启），关闭时 `/api/mcp` 返回 404/503，不影响现有功能。

## 管理与使用体验

- **系统管理 → MCP 接入**：令牌列表（名称、绑定用户、前缀、scopes、状态、过期、最近使用、最近客户端）、创建弹窗（勾选工具分组、有效期）、创建成功后**一次性展示**令牌明文并提供可复制的客户端配置片段，例如：

```json
{
  "mcpServers": {
    "it-ai-brain": {
      "type": "http",
      "url": "http://<host>:8000/api/mcp",
      "headers": { "Authorization": "Bearer eaib_mcp_..." }
    }
  }
}
```

- **个人中心 → 我的 MCP 令牌**：普通开发者/测试自助创建与吊销，无需管理员介入。
- **帮助中心**：新增「MCP 接入」手册（`docs/08-help`），说明适用场景（测试 Agent 登记 Bug、开发 Agent 提交工作项）、客户端配置、权益范围、常见错误（401 令牌失效、403 无权限/未授权工具、409 状态冲突、幂等重放）。
- **调用日志**：管理员可在审计与运行或 MCP 页面查看最近调用、错误码与 trace_id，便于排障。

## 两条主场景时序

### 场景 A：自动化测试 Agent 登记 Bug

```text
1. Agent 调 product_list → 取得 product_id（可选：版本/模块）
2. Agent 跑完用例，失败后调 bug_create（带 idempotency_key、reproduce_steps、evidence{case_id, commit_sha, log_ref}）
3. MCP 层校验 token scope → bug.manage 权限 → 产品范围 → create_bug_result（source=ai_auto_test）
4. 返回 {id, status, deduplicated}；命中同指纹未关闭 Bug 时返回既有 ID
5. audit_events: bug.created（via=mcp, mcp_token_id=...）；mcp_tool_invocations 记一条
```

### 场景 B：开发者完成开发后提交工作项

```text
1. Agent 调 work_item_list → 找到分配给当前用户席位的工作项（含 version）
2. Agent 在本地完成编码与自测（或等待 CI 通过）
3. Agent 调 work_item_claim（expected_version、lease_seconds、idempotency_key）→ 得到 attempt_id + lease_token
4. Agent 调 work_item_submit（attempt_id、lease_token、version、output{summary, files}、evidence{commit_sha, branch, tests}、idempotency_key）
5. 服务端 complete_attempt：状态 → reviewing，等待评审；审计归属当前用户
6. 评审通过由 Web 端人工完成（不通过 MCP 自动 review/decide）
```

## 实施切片

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0-1 数据与令牌 API | 迁移 `131`、令牌 CRUD/轮换/吊销、权限种子、`mcp_tool_invocations` | 单测：令牌 hash 校验、过期/吊销 401、权限隔离、明文仅返回一次 |
| P0-2 MCP 协议层 | `POST /api/mcp`：`initialize`/`tools/list`/`tools/call`/`ping`、错误映射、scope 过滤 | 单测：JSON-RPC 编解码、未授权工具 403、未知方法 -32601 |
| P0-3 只读工具 | `product_list`、`bug_list/get`、`work_item_list/get`、`requirement_list/get`、`knowledge_search` | 与对应 REST 行为一致；产品范围过滤生效 |
| P0-4 写工具 | `bug_create`（含去重指纹）、`bug_update_status`、`work_item_claim`、`work_item_submit` | 幂等重放、状态机校验、证据字段、审计与调用记录完整 |
| P0-5 前端与文档 | 系统管理 → MCP 接入页、个人中心我的令牌、帮助手册、changelog | 真实页面登录验证；截图；帮助资产校验通过 |
| P1 | 续租 `work_item_renew_lease`、`bug_add_evidence`、服务账号令牌、调用量仪表盘、限流策略配置化 | 评审确认后立 |

## 测试策略

- **后端单测**（`apps/api/tests/test_mcp_server.py`）：令牌生命周期、hash 常数时间比较、scope 过滤后 `tools/list`、未授权调用、`initialize` 协议版本协商、`bug_create` 幂等与去重指纹、`work_item_claim/submit` 走真实内存 service、错误码映射、`MCP_SERVER_ENABLED=false` 时拒绝。
- **真实 PostgreSQL 集成**：跑一次真实 `bug_create` 与 `work_item_submit`（用测试库或本地库建隔离产品/运行），核对写入行与审计事件、`mcp_tool_invocations` 记录、未知字段拒绝。
- **真实 MCP 客户端验证**：用 Claude Code 或官方 MCP Inspector 指向 `http://localhost:8000/api/mcp`，验证 `tools/list` 展示、调用成功、错误提示可读；随后在真实 Web 页面确认新 Bug 的登记人与来源、工作项状态变化，帮助中心文案与截图同步。
- **UI 测试**：`McpTokensPage` 创建后明文仅展示一次、列表不泄露明文、吊销后立即失效；既有页面无回归。

## 风险与待确认问题

1. **租约时长 vs 开发长任务**：P0 用「先完成开发再 claim 并立即 submit」规避；若希望 Agent 在任务中持续持有租约，需要 P1 续租接口与超时语义，需确认评审口径。
2. **`lease_token` 出现在 Agent 对话/日志中**：租约 token 是一次性、短时、绑定 attempt 的，但可能出现在客户端历史记录；建议 P0 接受（与现有 Runner 一致），P1 评估改为服务端自动绑定 attempt 而不返回明文。
3. **自动化 Bug 去重口径**：按「标题归一化 + 用例 ID + 提交」还是仅「用例 ID + 失败堆栈」需产品确认，避免把同一用例的不同失败错归一条。
4. **权限默认授予**：`mcp.token.manage` 是否默认给全部 developer/tester，还是管理员按需授予；影响自助体验与安全面。
5. **服务账号**：CI 中无自然人归属的 Agent 是否允许绑机器账号/服务账号（P1），首期先用项目群机器人账号（真实用户）绑定，明确责任归属。
6. **协议版本**：客户端对 `protocolVersion` 的期望不一，需用 Claude Code / Cursor / Codex 各实测一遍。
