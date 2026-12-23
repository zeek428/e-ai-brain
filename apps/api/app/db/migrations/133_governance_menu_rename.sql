-- 133_governance_menu_rename.sql
-- 左侧一级菜单「运营治理」更名为「运维治理」，与下属「运维部署」「Worker 运维」等运维类入口保持一致。

UPDATE menu_resources
SET name = '运维治理', updated_at = now()
WHERE code = 'governance' AND name <> '运维治理';
