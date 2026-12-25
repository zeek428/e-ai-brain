import type { CurrentUserResponse } from '../../services/aiBrain';

// 迭代版本维护权限：后端写接口按 product.manage 或 product_owner/rd_owner 角色校验，
// 测试负责人只有 product.read（可查看版本、归集需求），不做版本生命周期维护。
const versionManageRoles = new Set(['product_owner', 'rd_owner']);

export function hasVersionManageAccess(user: CurrentUserResponse | undefined) {
  const roles = new Set(user?.roles ?? []);
  if (roles.has('admin')) {
    return true;
  }
  const permissions = new Set(user?.permissions ?? []);
  if (permissions.has('system.admin')) {
    return true;
  }
  if (permissions.has('product.manage')) {
    return true;
  }
  return Array.from(versionManageRoles).some((role) => roles.has(role));
}
