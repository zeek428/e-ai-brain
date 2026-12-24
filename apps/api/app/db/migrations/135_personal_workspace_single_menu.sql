-- Personal workspace: collapse the two-level menu into a single top-level page.
--
-- 134 introduced a `personal` group with `personal.home` / `personal.todos`
-- children. Phase 1 only ships the todos view, so a submenu adds a redundant
-- click. The top-level `personal` entry now points directly to `/my/todos`
-- with the label "个人工作台" and menu_type='page'.
--
-- `required_permissions` stays empty on purpose: visibility is driven by
-- role_menu_grants only (see 134_personal_workspace_menu.sql).

DELETE FROM role_menu_grants
WHERE menu_code IN ('personal.home', 'personal.todos');

DELETE FROM menu_resources
WHERE code IN ('personal.home', 'personal.todos');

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
  ('personal', '个人工作台', '/my/todos', NULL, 'page', 'UserOutlined', 5, '[]'::jsonb, true, 'active')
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
)
INSERT INTO role_menu_grants (role_id, menu_code, granted_by)
SELECT target_roles.id, 'personal', 'user_admin'
FROM target_roles
ON CONFLICT (role_id, menu_code) DO UPDATE SET
  granted_by = EXCLUDED.granted_by,
  updated_at = now();
