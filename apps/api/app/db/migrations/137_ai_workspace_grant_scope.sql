-- 137_ai_workspace_grant_scope.sql
-- Follow-up to 136_menu_regroup.sql.
--
-- 136 granted the new `ai_workspace` group menu to every active role, but the
-- group requires the `assistant.chat` permission. Roles without assistant
-- access (e.g. reviewer / viewer) therefore ended up with a granted-but-blocked
-- menu, which surfaces as a `menu_permission_gap` diagnostic in role previews
-- and the system health page.
--
-- Restrict `ai_workspace` grants to roles that actually have an assistant child
-- menu granted (mirrors the in-memory defaults in authorization_defaults.py),
-- then sync role_definitions.menu_scope with the 136 dashboard rename.

DELETE FROM role_menu_grants
WHERE menu_code = 'ai_workspace'
  AND role_id NOT IN (
    SELECT DISTINCT role_id
    FROM role_menu_grants
    WHERE menu_code IN ('assistant.chat', 'assistant.drafts')
  );

UPDATE role_definitions
SET menu_scope = (
  SELECT to_jsonb(jsonb_agg(
    CASE
      WHEN value = '首页产品看板' THEN '产品研发看板'
      ELSE value
    END
    ORDER BY ord))
  FROM jsonb_array_elements_text(menu_scope) WITH ORDINALITY AS t(value, ord)
)
WHERE menu_scope @> '["首页产品看板"]'::jsonb;
