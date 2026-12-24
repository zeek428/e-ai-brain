-- 139_test_role_permissions.sql
-- 对齐测试角色的权限点与菜单授权，使测试负责人/测试人员能够在授权产品范围内
-- 创建需求、登记与处理 Bug，并查看需求、版本和研发任务。
--
-- 依据 docs/02-specs/enterprise-ai-brain/rbac-redesign.md 的研发交付扩展角色矩阵：
--   test_owner：task.read/task.create/review.decide/test.*/bug.manage（测试 Bug 管理）
--   tester：task.read/test.*/bug.read/bug.manage（人工登记与验证 Bug）
-- 同时补齐 product.read / requirement.read 读权限，否则需求管理、迭代版本和
-- 产品上下文接口会返回 403，页面拿不到可选产品与需求数据。

WITH role_permission_seed(role_code, permission_code) AS (
  VALUES
    ('test_owner', 'product.read'),
    ('test_owner', 'requirement.read'),
    ('test_owner', 'requirement.create'),
    ('test_owner', 'task.execute'),
    ('test_owner', 'task.retry'),
    ('test_owner', 'bug.manage'),
    ('test_owner', 'test.read'),
    ('test_owner', 'delivery.requirement_assessments.read'),
    ('product_owner', 'delivery.requirement_assessments.read'),
    ('rd_owner', 'delivery.requirement_assessments.read'),
    ('tester', 'product.read'),
    ('tester', 'bug.manage'),
    ('developer', 'product.read'),
    ('release_owner', 'product.read'),
    ('rd_owner', 'requirement.create')
)
INSERT INTO role_permissions (role_id, permission_code, granted_by)
SELECT roles.id, seed.permission_code, 'user_admin'
FROM role_permission_seed seed
JOIN roles ON roles.code = seed.role_code
JOIN permissions ON permissions.code = seed.permission_code
ON CONFLICT (role_id, permission_code) DO UPDATE SET
  granted_by = EXCLUDED.granted_by,
  updated_at = now();

WITH role_menu_seed(role_code, menu_code) AS (
  VALUES
    ('test_owner', 'delivery.requirements'),
    ('test_owner', 'delivery.versions')
)
INSERT INTO role_menu_grants (role_id, menu_code, granted_by)
SELECT roles.id, seed.menu_code, 'user_admin'
FROM role_menu_seed seed
JOIN roles ON roles.code = seed.role_code
JOIN menu_resources ON menu_resources.code = seed.menu_code
ON CONFLICT (role_id, menu_code) DO UPDATE SET
  granted_by = EXCLUDED.granted_by,
  updated_at = now();

UPDATE role_definitions
SET
  permissions = (
    SELECT to_jsonb(jsonb_agg(permission_code ORDER BY permission_code))
    FROM (
      SELECT DISTINCT permission_code
      FROM jsonb_array_elements_text(
        role_definitions.permissions
        || '["product.read", "requirement.read", "requirement.create", "task.execute", "task.retry", "bug.manage", "test.read", "delivery.requirement_assessments.read"]'::jsonb
      ) AS permission_values(permission_code)
    ) AS merged_permissions
  ),
  menu_scope = (
    SELECT to_jsonb(jsonb_agg(scope_item ORDER BY ord))
    FROM (
      SELECT scope_item, MIN(ord) AS ord
      FROM (
        SELECT value AS scope_item, ord
        FROM jsonb_array_elements_text(role_definitions.menu_scope) WITH ORDINALITY AS t(value, ord)
        UNION ALL
        SELECT '需求管理' AS scope_item, 100 AS ord
        UNION ALL
        SELECT '迭代版本' AS scope_item, 101 AS ord
      ) AS combined
      GROUP BY scope_item
    ) AS deduped
  ),
  updated_at = now()
WHERE code = 'test_owner';

UPDATE role_definitions
SET
  permissions = (
    SELECT to_jsonb(jsonb_agg(permission_code ORDER BY permission_code))
    FROM (
      SELECT DISTINCT permission_code
      FROM jsonb_array_elements_text(
        role_definitions.permissions
        || '["product.read", "bug.manage"]'::jsonb
      ) AS permission_values(permission_code)
    ) AS merged_permissions
  ),
  updated_at = now()
WHERE code = 'tester';

UPDATE role_definitions
SET
  permissions = (
    SELECT to_jsonb(jsonb_agg(permission_code ORDER BY permission_code))
    FROM (
      SELECT DISTINCT permission_code
      FROM jsonb_array_elements_text(
        role_definitions.permissions || '["product.read"]'::jsonb
      ) AS permission_values(permission_code)
    ) AS merged_permissions
  ),
  updated_at = now()
WHERE code IN ('developer', 'release_owner');

UPDATE role_definitions
SET
  permissions = (
    SELECT to_jsonb(jsonb_agg(permission_code ORDER BY permission_code))
    FROM (
      SELECT DISTINCT permission_code
      FROM jsonb_array_elements_text(
        role_definitions.permissions || '["requirement.create"]'::jsonb
      ) AS permission_values(permission_code)
    ) AS merged_permissions
  ),
  updated_at = now()
WHERE code = 'rd_owner';

UPDATE role_definitions
SET
  permissions = (
    SELECT to_jsonb(jsonb_agg(permission_code ORDER BY permission_code))
    FROM (
      SELECT DISTINCT permission_code
      FROM jsonb_array_elements_text(
        role_definitions.permissions || '["delivery.requirement_assessments.read"]'::jsonb
      ) AS permission_values(permission_code)
    ) AS merged_permissions
  ),
  updated_at = now()
WHERE code IN ('product_owner', 'rd_owner');
