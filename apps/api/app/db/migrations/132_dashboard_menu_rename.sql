-- 132_dashboard_menu_rename.sql
-- 左侧菜单「团队看板」更名为「产品看板」，页面标题同步去掉「IT 团队」前缀。
-- role_definitions.menu_scope 中的「首页 IT 团队看板」同步更名为「首页产品看板」。

UPDATE menu_resources
SET name = '产品看板', updated_at = now()
WHERE code = 'workspace.dashboard' AND name <> '产品看板';

UPDATE role_definitions
SET menu_scope = (
  SELECT to_jsonb(jsonb_agg(
    CASE
      WHEN value = '首页 IT 团队看板' THEN '首页产品看板'
      WHEN value = '团队看板' THEN '产品看板'
      ELSE value
    END
    ORDER BY ord))
  FROM jsonb_array_elements_text(menu_scope) WITH ORDINALITY AS t(value, ord)
)
WHERE menu_scope @> '["首页 IT 团队看板"]'::jsonb
   OR menu_scope @> '["团队看板"]'::jsonb;
