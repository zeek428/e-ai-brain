export const PASSWORD_MIN_LENGTH = 8;
export const PASSWORD_POLICY_HINT =
  '至少 8 位，且必须包含英文大写字母、英文小写字母、数字和特殊字符';

export type PasswordPolicyCheck = {
  key: string;
  label: string;
  passed: boolean;
};

export function passwordPolicyChecks(password: string): PasswordPolicyCheck[] {
  const value = password ?? '';
  return [
    { key: 'length', label: '至少 8 位', passed: value.length >= PASSWORD_MIN_LENGTH },
    { key: 'uppercase', label: '英文大写字母', passed: /[A-Z]/.test(value) },
    { key: 'lowercase', label: '英文小写字母', passed: /[a-z]/.test(value) },
    { key: 'digit', label: '数字', passed: /\d/.test(value) },
    { key: 'special', label: '特殊字符', passed: /[^A-Za-z0-9\s]/.test(value) },
  ];
}

export function passwordPolicyViolations(password: string): string[] {
  return passwordPolicyChecks(password)
    .filter((item) => !item.passed)
    .map((item) => item.label);
}

export function passwordPolicyMessage(password: string): string | null {
  const violations = passwordPolicyViolations(password);
  if (!violations.length) {
    return null;
  }
  return `密码强度不足，需包含：${violations.join('、')}`;
}
