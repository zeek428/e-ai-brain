-- 136_menu_regroup.sql
-- Menu regrouping:
-- 1. "产品看板" -> "产品研发看板", moved under "需求交付" (delivery) as its first child,
--    keeping the /welcome route and its existing permission/g grants.
-- 2. Group "AI 助手" and "草案任务台" under a new top-level "AI 工作台" (ai_workspace),
--    keeping their existing /assistant and /assistant/drafts routes and permissions.
--    The group carries ["assistant.chat"] so roles without assistant access do not
--    see an empty group (build_menu_tree checks required_permissions up the parent chain).
--    Its path is empty: it is a virtual menu group rendered by apps/web/src/app.tsx,
--    so no new frontend route is introduced for /ai-workspace.

UPDATE menu_resources
SET name = '产品研发看板',
    parent_code = 'delivery',
    sort_order = 30,
    updated_at = now()
WHERE code = 'workspace.dashboard';

INSERT INTO menu_resources (
  code,
  name,
  path,
  parent_code,
  menu_type,
  icon,
  sort_order,
  required_permissions,
  is_system,
  status
)
VALUES (
  'ai_workspace',
  'AI 工作台',
  '',
  NULL,
  'group',
  'RobotOutlined',
  15,
  '["assistant.chat"]'::jsonb,
  true,
  'active'
)
ON CONFLICT (code) DO UPDATE SET
  name = EXCLUDED.name,
  path = EXCLUDED.path,
  parent_code = EXCLUDED.parent_code,
  menu_type = EXCLUDED.menu_type,
  icon = EXCLUDED.icon,
  sort_order = EXCLUDED.sort_order,
  required_permissions = EXCLUDED.required_permissions,
  is_system = EXCLUDED.is_system,
  status = EXCLUDED.status,
  updated_at = now();

UPDATE menu_resources
SET parent_code = 'ai_workspace',
    sort_order = 15,
    updated_at = now()
WHERE code = 'assistant.chat';

UPDATE menu_resources
SET parent_code = 'ai_workspace',
    sort_order = 16,
    updated_at = now()
WHERE code = 'assistant.drafts';

WITH target_roles AS (
  SELECT id FROM roles WHERE status = 'active'
)
INSERT INTO role_menu_grants (role_id, menu_code, granted_by)
SELECT target_roles.id, 'ai_workspace', 'user_admin'
FROM target_roles
ON CONFLICT (role_id, menu_code) DO UPDATE SET
  granted_by = EXCLUDED.granted_by,
  updated_at = now();
