-- Personal workspace menu: a universal "my work" entry for every role.
--
-- Design notes (docs/02-specs/enterprise-ai-brain/personal-workbench-design.md):
-- - Menu codes use the `personal.*` namespace: `workspace.*` already means the
--   team dashboard scope, not the personal view.
-- - `required_permissions` stays empty ON PURPOSE: menu visibility is driven by
--   role_menu_grants only. A permission gate here would hide the menu from
--   roles that lack the permission, breaking "every logged-in user sees it".
-- - Grants target ALL active roles; data isolation happens inside the
--   personal-workspace service via ownership filters.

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
VALUES
  ('personal', '个人工作台', '', NULL, 'group', 'UserOutlined', 5, '[]'::jsonb, true, 'active'),
  ('personal.home', '工作台首页', '/my', 'personal', 'page', 'DashboardOutlined', 10, '[]'::jsonb, true, 'active'),
  ('personal.todos', '我的待办', '/my/todos', 'personal', 'page', 'CheckSquareOutlined', 20, '[]'::jsonb, true, 'active')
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

WITH target_roles AS (
  SELECT id FROM roles WHERE status = 'active'
),
target_menus(code) AS (
  VALUES ('personal'), ('personal.home'), ('personal.todos')
)
INSERT INTO role_menu_grants (role_id, menu_code, granted_by)
SELECT target_roles.id, target_menus.code, 'user_admin'
FROM target_roles
CROSS JOIN target_menus
ON CONFLICT (role_id, menu_code) DO UPDATE SET
  granted_by = EXCLUDED.granted_by,
  updated_at = now();
