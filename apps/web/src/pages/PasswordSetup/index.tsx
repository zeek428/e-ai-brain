import { LockOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Form, Input, Spin, Typography } from 'antd';
import { useEffect, useState } from 'react';

import {
  ApiRequestError,
  completePasswordSetup,
  fetchCurrentUser,
  validatePasswordSetupToken,
} from '../../services/aiBrain';
import { navigateTo } from '../../utils/navigation';
import {
  PASSWORD_MIN_LENGTH,
  PASSWORD_POLICY_HINT,
  passwordPolicyMessage,
} from '../../utils/passwordPolicy';

type PasswordSetupFormValues = {
  confirm_password: string;
  new_password: string;
};

function formatSetupError(error: unknown) {
  if (error instanceof ApiRequestError) {
    if (error.code === 'PASSWORD_SETUP_TOKEN_INVALID') {
      return '设置密码链接无效或已过期，请联系管理员重新发送设置密码邮件。';
    }
    if (error.code === 'PASSWORD_POLICY_VIOLATION') {
      return error.message ? `${error.message}。` : `密码强度不足：${PASSWORD_POLICY_HINT}。`;
    }
    if (error.code === 'ACCOUNT_INACTIVE') {
      return '账号已停用，请联系管理员。';
    }
    return `${error.code ?? error.status} · ${error.message}`;
  }
  return '设置密码失败，请稍后重试或联系管理员。';
}

export default function PasswordSetupPage() {
  const [form] = Form.useForm<PasswordSetupFormValues>();
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(false);
  const [tokenValidating, setTokenValidating] = useState(true);
  const [tokenValid, setTokenValid] = useState(false);
  const [tokenPurpose, setTokenPurpose] = useState<string>('initial_password_setup');
  const [tokenInvalidMessage, setTokenInvalidMessage] = useState<string>();
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get('token') ?? '';
    if (!token) {
      setTokenValidating(false);
      setTokenValid(false);
      setTokenInvalidMessage('设置密码链接不完整或已失效，请联系管理员重新发送设置密码邮件。');
      return;
    }
    void validatePasswordSetupToken(token)
      .then((validation) => {
        if (validation.purpose) {
          setTokenPurpose(validation.purpose);
        }
        setTokenValid(true);
      })
      .catch(() => {
        setTokenValid(false);
        setTokenInvalidMessage('设置密码链接无效或已过期，请联系管理员重新发送设置密码邮件。');
      })
      .finally(() => {
        setTokenValidating(false);
      });
  }, []);

  const handleFinish = async (values: PasswordSetupFormValues) => {
    const token = new URLSearchParams(window.location.search).get('token') ?? '';
    setError(undefined);
    setLoading(true);
    try {
      await completePasswordSetup(token, values.new_password);
      await fetchCurrentUser().catch(() => undefined);
      setSuccess(true);
      navigateTo('/welcome');
    } catch (requestError) {
      setError(formatSetupError(requestError));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="login-shell">
      <Card className="login-card">
        <div className="login-heading">
          <Typography.Title level={1}>IT AI Brain</Typography.Title>
          <Typography.Text type="secondary">设置登录密码</Typography.Text>
        </div>
        {tokenValidating ? (
          <div style={{ padding: '24px 0', textAlign: 'center' }}>
            <Spin />
          </div>
        ) : null}
        {!tokenValidating && tokenInvalidMessage ? (
          <Alert showIcon title={tokenInvalidMessage} type="error" />
        ) : null}
        {!tokenValidating && tokenValid && !success ? (
          <>
            <Alert
              showIcon
              style={{ marginBottom: 16 }}
              title={
                tokenPurpose === 'password_reset'
                  ? '管理员已为您重置登录密码，请设置新的登录密码。'
                  : '请设置登录密码，设置完成后可使用邮箱和新密码登录。'
              }
              description={`密码强度要求：${PASSWORD_MIN_LENGTH} 位以上，且必须包含英文大写字母、英文小写字母、数字和特殊字符。`}
              type="info"
            />
            {error ? <Alert showIcon title={error} type="error" /> : null}
            <Form<PasswordSetupFormValues>
              form={form}
              layout="vertical"
              onFinish={handleFinish}
              requiredMark={false}
            >
              <Form.Item
                label="新密码"
                name="new_password"
                extra={`密码要求：${PASSWORD_POLICY_HINT}。`}
                rules={[
                  { message: '请输入新密码', required: true },
                  {
                    validator(_, value) {
                      const policyError = passwordPolicyMessage(value ?? '');
                      return policyError ? Promise.reject(new Error(policyError)) : Promise.resolve();
                    },
                  },
                ]}
              >
                <Input.Password
                  autoComplete="new-password"
                  prefix={<LockOutlined />}
                  placeholder="请输入新密码"
                />
              </Form.Item>
              <Form.Item
                dependencies={['new_password']}
                label="确认密码"
                name="confirm_password"
                rules={[
                  { message: '请再次输入新密码', required: true },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      if (!value || getFieldValue('new_password') === value) {
                        return Promise.resolve();
                      }
                      return Promise.reject(new Error('两次输入的密码不一致'));
                    },
                  }),
                ]}
              >
                <Input.Password
                  autoComplete="new-password"
                  prefix={<SafetyCertificateOutlined />}
                  placeholder="再次输入新密码"
                />
              </Form.Item>
              <Button block htmlType="submit" loading={loading} type="primary">
                {tokenPurpose === 'password_reset' ? '重置密码并登录' : '设置密码并登录'}
              </Button>
            </Form>
          </>
        ) : null}
        {success ? (
          <Alert showIcon title="密码设置成功，正在进入系统……" type="success" />
        ) : null}
      </Card>
    </main>
  );
}
