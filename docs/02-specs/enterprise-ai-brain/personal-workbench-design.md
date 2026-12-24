# 个人工作台（Personal Workspace）设计方案

---

**版本信息**

| 项目   | 值                                                           |
| ---- | ----------------------------------------------------------- |
| 功能版本 | v1.2.0（规划）                                                  |
| 日期   | 2026-12-23                                                  |
| 文档状态 | Draft                                                       |
| 关联文档 | prd.md、spec.md、api.md、assistant-workbench-upgrade-design.md |

## 背景与目标

当前系统没有一个"以当前用户为中心"的统一入口。与个人相关的信息分散在各业务模块：

- 待人工评审在任务中心/评审接口（`GET /`*`api`*`/reviews/pending`）；
- 研发协同的决策请求在研发协同页；
- 助理动作草案待确认在 AI 助手工作台；
- 知识沉淀确认在知识中心；
- 分配给自己的需求、Bug、研发工作项在需求交付各页面；
- 个人资料（密码、钉钉绑定）在 `/account/profile`（仅头像下拉可达，未入菜单）。

用户需要逐页翻找"有没有我的事"。本次新增一级菜单**个人工作台**，把个人相关信息统一展示，核心是**待处理事项（我的待办）**&#x7684;聚合，同时提供个人概览、在途工作、最近动态与个人资料入口。

目标能力：

- **统一待办**：一个接口、一个页面聚合所有"需要当前用户处理"的事项，每条带类型、来源、优先级、创建时间和跳转链接（deeplink）。
- **个人概览**：我的需求 / 我的任务 / 我的 Bug / 我的协同工作项计数与快捷入口。
- **最近动态**：基于 `audit_events`（actor_id = 当前用户）的个人操作时间线。
- **个人资料整合**：将现有 `/account/profile` 能力（基本资料、密码、钉钉绑定）收进工作台入口，不再依赖隐藏路由。
- **零事实表新增**：待办是各业务表的只读投影，不在工作台内新建事实数据，杜绝双写与状态不一致。

## 现有基础

可复用的既有能力：

- **菜单与权限**：`menu_resources` / `role_menu_grants` 表 + `build_menu_tree`（`app/core/authorization.py`），前端 `app.tsx` 按 `/api/auth/me` 返回的 `menu_tree` 过滤路由。新增菜单已有成熟迁移模式（参考 `122_rd_collaboration_menu.sql`）。
- **待评审查询**：`GET /api/reviews/pending`（`routers/tasks.py`）+ `pending_reviews_response`。
- **决策请求匹配**：`decision_requests.decision_actor_selector` + `_matches_selector`（`services/rd_collaboration_decisions.py`），可判断"该决策是否轮到我处理"。
- **助理草案**：`assistant_action_drafts`（`created_by` 归属，status `pending`）已有确认/取消 API。
- **全局看板聚合**：`dashboardClient.ts` / `routers/dashboard.py` 的 summary 模式可参考，但其视角是全局，不是"我的"。
- **个人资料页**：`AccountProfile/index.tsx` 已具备资料编辑、密码修改、钉钉绑定/解绑完整能力。
- **审计事件**：`audit_events.actor_id` 可作为"我的动态"数据源。

关键缺口：

- 没有跨模块的"我的待办"聚合查询；各模块归属字段不统一（`requirements.assignee`、`bugs.assignee` 为 text，可能存邮箱或显示名，而 `assistant_action_drafts.created_by` 为 user id）。
- `decision_requests` 是否轮到"我"需要运行 selector 匹配，没有现成的按人反查接口。
- 无站内通知机制（`email_notifications` 是插件结果写入记录，不是站内信），待办发现完全依赖用户主动进入页面。

## 菜单与信息架构

新增一级菜单**个人工作台**，置于菜单首位（`sort_order` 小于现有最小值），点击直达「我的待办」页面：

```text
个人工作台 (/my/todos，page)        统一待办列表（按类型 Tab + 筛选）
```

Phase 1 收敛为一个一级菜单，不设二级子菜单；后续如需概览卡片与个人动态，再按独立一级入口扩展。旧路径 `/my` 保留静默重定向至 `/my/todos`（兼容书签，不在菜单显示）。

配套入口改造：

- 右上角头像下拉菜单：新增「个人工作台」第一项，指向 `/my/todos`，保留「个人资料」「退出登录」；`/account/profile` 路由保留（兼容）。
- 决策点：现有 `/workspace → /welcome` 历史重定向保持不变，避免影响旧书签；个人工作台使用全新 `/my` 前缀，不与历史路径冲突。
- 待处理数量 Badge：头像角标与菜单项角标显示待办总数（P1，依赖 summary 接口轮询或页面加载时获取）。

### 菜单迁移（`134_personal_workspace_menu.sql` + `135_personal_workspace_single_menu.sql`）

按既有迁移模式：

1. `134` 引入 group `personal` 与 `personal.home` / `personal.todos` / `personal.activity` 节点；`135` 收敛为单一一级 page `personal`（个人工作台，icon `UserOutlined`，`path='/my/todos'`，`parent_code=NULL`，`menu_type='page'`，`sort_order=5`，须小于当前最小顶级节点 `workspace.dashboard` 的 10），并删除 `personal.home` / `personal.todos` 子菜单及其授权。`required_permissions='[]'`（见下节理由）。**不使用 `workspace.*` 前缀**——该命名空间已被 `workspace.read/write` 权限与 `workspace.dashboard`（团队看板）占用，语义上是团队视角，与个人视角混淆。
2. `role_menu_grants` 授予全部 active 角色（`INSERT ... SELECT FROM roles WHERE status='active'`）——个人工作台是普适的个人视角；页面内敏感操作仍由各源数据的原有权限控制。注意 `snapshot_for_user` 对 admin 特判全量授予（`repositories/authorization.py`），admin 无需显式 grant（写了也无害）。

### 权限点设计（修订）

菜单 `required_permissions` 必须留空。原因：`build_menu_tree` 的可见性判定是 `required_permissions.issubset(permissions)`，而 `workspace.read` 等权限并非所有角色都持有（如 viewer 若无对应权限则菜单不可见），与"全部角色可见"的目标矛盾。可见性完全由 `role_menu_grants` 驱动；`/api/personal-workspace/*` 接口同样**不做权限点门禁、仅要求登录**，数据隔离全部由归属过滤保证（见待办源清单）。工作台内不含任何跨人管理能力，因此不需要新权限点。

## 待办数据源与统一模型

### 待办源清单（P0）

| # | 待办类型       | 源表                        | "我的"判定                                                   | 状态条件                            | 默认跳转                          |
| - | ---------- | ------------------------- | -------------------------------------------------------- | ------------------------------- | ----------------------------- |
| 1 | 人工评审       | `human_reviews`           | **不自行实现判定**，直接调用 `pending_reviews_response`（`services/task_read_details.py`），它已内建 `task_read_scope(user)` + `product_scope_filter(user)` 数据范围过滤；聚合时传大 `page_size` 取首页，避免两处判定规则漂移 | `status='pending'`              | 任务详情评审区                       |
| 2 | 协同决策请求     | `decision_requests`       | `decision_actor_selector` 匹配当前用户（复用 `_matches_selector`） | `status='pending'` 且未过期         | 研发协同决策区                       |
| 3 | 助理动作草案     | `assistant_action_drafts` | `created_by = 当前用户 id`                                   | `status='pending'`              | `/assistant?draft_id=<id>`    |
| 4 | 知识沉淀确认     | `knowledge_deposits`      | 持有 `knowledge.deposit.decide` 权限（roles.py 种子中 admin / reviewer / knowledge_owner 已含此权限，与知识中心现规则一致） | `status='pending'`              | 知识中心沉淀确认区                     |
| 5 | 分配给我的需求    | `requirements`            | `assignee` 匹配（邮箱/显示名/id 归一化匹配，见下）                        | `submitted` / `approved` 等需处理状态 | `/delivery/requirements`（带筛选） |
| 6 | 分配给我的 Bug  | `bugs`                    | `assignee` 匹配                                            | `status <> 'closed'`            | `/delivery/bugs`（带筛选）         |
| 7 | 我的异常 AI 任务 | `ai_tasks`                | `created_by = 当前用户 id`                                   | `failed` / `blocked`（`cancelled` 是用户主动取消，不属于待办）       | `/delivery/rd-tasks`（带筛选）     |
| 8 | 研发工作项待人工   | `rd_work_items`           | 经 `rd_run_seats.human_user_id = 当前用户 id`（owner/reviewer seat，`status='active'`）定位所属 run 的 work item；绑定是硬外键 `REFERENCES users(id)`，非文本匹配 | `waiting_human` / `blocked`     | 研发协同对应 run                    |

P1 候选源（不进 P0）：迭代版本建议确认（`007_iteration_planning` 的 suggested 态）、被 @ 的助理会话、定时作业失败（仅管理员）。

### assignee 归一化风险

`requirements.assignee` / `bugs.assignee` 为自由 text（历史数据可能存邮箱、显示名或用户 id）。P0 匹配策略：`assignee IN (当前用户 id, email, display_name)`；P1 将两表 assignee 迁移为 `users.id` 引用并回填历史数据，届时匹配收敛为单值。**该风险须在实现时先用真实数据验证分布，再定最终匹配集。**

### 统一 TodoItem 模型

```json
{
  "id": "human_review:hr_xxx",
  "todo_type": "human_review",
  "type_label": "人工评审",
  "title": "技术方案确认：需求 R-123",
  "product_id": "prod_xxx",
  "product_name": "示例产品",
  "priority": "P1",
  "status": "pending",
  "created_at": "2026-12-23T10:00:00+08:00",
  "deadline": null,
  "deeplink": "/delivery/rd-tasks?ai_task_id=task_xxx",
  "permission": "review.confirm",
  "payload": { "ai_task_id": "task_xxx", "stage": "technical_solution" }
}
```

`id` 采用 `<todo_type>:<源记录id>` 复合主键，保证跨源唯一与前端 rowKey 稳定。

## 架构方案

只读聚合层，不新增事实表、不改写路径：

```text
前端 /my/*
  -> personalWorkspaceClient.ts
  -> FastAPI routers/personal_workspace.py
  -> services/personal_workspace.py（聚合服务）
       ├─ human_reviews / decision_requests / drafts / deposits 查询（并行）
       ├─ requirements / bugs / ai_tasks / rd_work_items 归属查询（并行）
       ├─ audit_events 最近动态查询
       └─ Redis 派生缓存（summary 计数，TTL 60s，可重建，非写源）
```

- 聚合服务在各业务 repository/service 之上组合查询，权限过滤在数据库查询层完成（与知识检索同规则），不做"查全量再内存过滤"。
- `summary` 计数可走 Redis 派生缓存（key 含 user_id，TTL 60s）；缓存失效策略：相关业务状态变更时 `DEL`（P1），P0 直接实时查询（当前数据量下单次聚合 < 200ms 可接受）。
- 缓存必须满足 AGENTS.md 约束：派生自 PostgreSQL、可重建、永不作为写真相源。

## API 目标

新增路由前缀 `/api/personal-workspace`，均要求登录（Bearer Token），**不设权限点门禁**（理由见权限点设计）：

```text
GET /api/personal-workspace/summary
  -> { todos: { total, by_type: {human_review: 2, decision_request: 1, ...} },
       mine:  { requirements: 3, bugs: 5, ai_tasks_running: 2, rd_work_items: 1 },
       recent_activity_count, generated_at, cache: { hit: false, age_seconds: 0 } }

GET /api/personal-workspace/todos
  ? todo_type=          单类型精确筛选（对应 Tab）
  & priority= & product_id= & keyword=
  & page= & page_size= & sort_field= & sort_order=
  -> ListResponse<TodoItem>（沿用 apiClient ListResponse 契约）

GET /api/personal-workspace/activity?days=&page=&page_size=
  -> ListResponse<ActivityItem>（时间、事件类型、对象、跳转链接；payload 脱敏）
```

错误语义沿用 api.md（401 未登录 / 403 无权限 / 422 参数错误）。

**跨源分页规则（明确约定）**：单类型 Tab（传 `todo_type`）在对应源表分页，总数精确；"全部"视图不提供精确总页数——每源取按 `created_at` 降序的前 N 条（N = page_size）合并排序返回，并返回 `truncated: true` 标记。理由：跨 8 个异构源做精确 UNION 分页成本高、收益低，按类型 Tab 是主使用路径。

## 前端设计

新增 `apps/web/src/pages/MyWorkspace/`（index / Todos / Activity）+ `services/personalWorkspaceClient.ts`；`config/routes.ts` 注册 `/my` 路由组（菜单项由后端 menu_tree 控制，路由须与 menu_resources path 一致）。

- **工作台首页**：问候区（显示名、角色、钉钉绑定状态）、待办统计卡（按类型，点击跳待办中心对应 Tab）、我的在途统计卡（需求/任务/Bug/工作项，点击跳对应模块带"我的"筛选）、最近 5 条动态摘要、个人资料卡（复用 AccountProfile 的展示信息与入口）。
- **我的待办**：类型 Tab（全部/评审/决策/草案/沉淀/需求/Bug/任务/工作项）+ 优先级/产品/关键字筛选 + 表格；行操作主按钮为「去处理」（跳 deeplink），P2 支持行内直接审批（复用现有确认 API，不加新写接口）。
- **我的动态**：时间线组件，按天分组，筛选事件类型与时间范围。
- 空态文案："太棒了，没有待处理的事项"；加载/错误态沿用全局规范。

### deeplink 支持现状（review 修订）

跳转目标页对 URL 参数的支持不一，实现 deeplink 时按现状分两类处理：

- **已支持**：`/delivery/rd-tasks`（TaskCenter）已解析 `task_id` 查询参数；`/assistant` 已支持 `draft_id` 深链。
- **不支持**：`/delivery/requirements`、`/delivery/bugs` 页面当前不读取 URL 查询参数，无法通过链接直达"我的"筛选视图。P0 降级为跳列表页（用户手动筛 assignee=自己），P1 给这两页补 `assignee`/`keyword` 查询参数支持（小改动，每页仅读取 searchParams 并初始化筛选项）。

## 权限与安全

- 菜单级：可见性由 `role_menu_grants` 驱动（迁移中授予全部 active 角色），菜单 `required_permissions` 留空；接口仅要求登录，无权限点门禁（理由见权限点设计）。
- 数据级：待办与动态按数据归属过滤（我的判定规则见源清单），任何用户无法通过筛选参数看到他人待办；权限过滤在 SQL 层下推。
- 操作级：待办中心本身只读；"去处理"跳转后的写操作沿用各模块原有权限（如 `review.confirm`），工作台不绕过、不复制任何写权限。
- 审计：工作台只读接口不产生业务审计事件；P2 行内审批复用各模块既有审计埋点。
- 动态接口脱敏：`activity` 只返回事件类型、对象标题与链接，不透出 payload 明细。

## 实施阶段

### Phase 1（P0）：待办聚合 + 待办中心

- 迁移 `134_personal_workspace_menu.sql`；router + 聚合 service + `todos` / `summary` 接口；
- 前端 `/my/todos` 页 + routes 注册 + 头像下拉入口；单测 + 真实浏览器验证。

### Phase 2（P1）：工作台首页 + 我的动态 + Badge

- `activity` 接口与页面；首页聚合卡片；summary 计数 Redis 缓存与失效联动；菜单/头像 Badge；
- AccountProfile 入口整合。

### Phase 3（P2）：行内处理 + P1 候选源 + 归一化

- 待办行内直接审批（复用现有确认 API）；迭代建议等待办源扩充；
- `requirements/bugs.assignee` 迁移为 user id 引用；评估钉钉机器人待办推送（依赖通知通道建设，另立设计）。

## 验收标准

1. 任一登录用户可见「个人工作台」菜单（viewer 等低权角色实测验证）；`/my/todos` 仅展示按归属规则属于当前用户的待办，A 用户无法构造查询参数看到 B 用户待办（越权用例覆盖）。
2. 八类待办源各构造至少 1 条测试数据，均在待办中心正确出现且 deeplink 可达目标页面。
3. `summary` 与 `todos` 的类型计数一致；分页契约符合 ListResponse；"全部"视图带 `truncated` 标记。
4. 前端路由、菜单、页面渲染通过真实浏览器验证（PostgreSQL 运行时、登录后检查 URL/渲染/交互/控制台无错误）。
5. `docs/08-help` 新增《个人工作台》操作手册与真实 UI 截图；`api.md`、`spec.md`、`test-case.md` 同步补充对应章节与 P0 用例。

## 非目标

- 不做站内信/推送通知系统（钉钉推送仅在 P3 后评估）。
- 不做用户自定义待办（手工建任务/清单）。
- 不改动各业务模块现有页面逻辑，工作台为纯增量只读层（P2 行内审批复用既有写 API）。
- 不做多语言、不做移动端专属布局。
