import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import './proComponentsMock';

import PasswordSetupPage from '../src/pages/PasswordSetup';

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    headers: { 'Content-Type': 'application/json' },
    status,
  });
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  window.history.replaceState({}, '', '/');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('PasswordSetupPage', () => {
  it('validates the token and completes password setup', async () => {
    window.history.replaceState({}, '', '/set-password?token=abc-token');
    const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
      if (String(input).startsWith('/api/auth/password-setup/validate')) {
        expect(String(input)).toContain('token=abc-token');
        return jsonResponse({ data: { expires_at: '2026-12-26T00:00:00+00:00', valid: true } });
      }
      if (input === '/api/auth/password-setup/complete') {
        expect(init?.method).toBe('POST');
        expect(JSON.parse(String(init?.body))).toEqual({
          new_password: 'NewSecret123!',
          token: 'abc-token',
        });
        return jsonResponse({
          data: {
            access_token: 'token-new',
            expires_in: 3600,
            token_type: 'bearer',
            user: {
              display_name: '新同事',
              id: 'user_new',
              roles: ['viewer'],
              status: 'active',
              username: 'new@example.com',
            },
          },
        });
      }
      if (input === '/api/auth/me') {
        return jsonResponse({
          data: {
            display_name: '新同事',
            id: 'user_new',
            menu_tree: [],
            roles: ['viewer'],
            username: 'new@example.com',
          },
        });
      }
      return jsonResponse({ data: {} });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<PasswordSetupPage />);
    expect(await screen.findByText(/请设置登录密码/)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText('请输入新密码'), {
      target: { value: 'NewSecret123!' },
    });
    fireEvent.change(screen.getByPlaceholderText('再次输入新密码'), {
      target: { value: 'NewSecret123!' },
    });
    fireEvent.click(screen.getByRole('button', { name: /设置密码并登录/ }));

    await waitFor(() => {
      expect(window.localStorage.getItem('ai_brain_access_token')).toBe('token-new');
    });
  });

  it('enforces the password strength policy before submitting', async () => {
    window.history.replaceState({}, '', '/set-password?token=abc-token');
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      if (String(input).startsWith('/api/auth/password-setup/validate')) {
        return jsonResponse({ data: { expires_at: '2026-12-26T00:00:00+00:00', valid: true } });
      }
      if (input === '/api/auth/password-setup/complete') {
        throw new Error('complete should not be called for a weak password');
      }
      return jsonResponse({ data: {} });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<PasswordSetupPage />);
    expect(await screen.findByText(/请设置登录密码/)).toBeInTheDocument();
    expect(screen.getByText(/至少 8 位，且必须包含英文大写字母/)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText('请输入新密码'), {
      target: { value: 'weakpassword' },
    });
    fireEvent.change(screen.getByPlaceholderText('再次输入新密码'), {
      target: { value: 'weakpassword' },
    });
    fireEvent.click(screen.getByRole('button', { name: /设置密码并登录/ }));

    expect(await screen.findByText(/密码强度不足，需包含/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith(
      '/api/auth/password-setup/complete',
      expect.anything(),
    );
  });

  it('renders reset copy when the token purpose is password_reset', async () => {
    window.history.replaceState({}, '', '/set-password?token=reset-token');
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input) => {
        if (String(input).startsWith('/api/auth/password-setup/validate')) {
          return jsonResponse({
            data: { expires_at: '2026-12-26T00:00:00+00:00', purpose: 'password_reset', valid: true },
          });
        }
        return jsonResponse({ data: {} });
      }),
    );

    render(<PasswordSetupPage />);
    expect(await screen.findByText(/管理员已为您重置登录密码/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /重置密码并登录/ })).toBeInTheDocument();
  });

  it('shows an error when the link token is invalid', async () => {
    window.history.replaceState({}, '', '/set-password?token=expired-token');
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: { code: 'PASSWORD_SETUP_TOKEN_INVALID' } }, 401)),
    );

    render(<PasswordSetupPage />);
    expect(
      await screen.findByText(/设置密码链接无效或已过期/),
    ).toBeInTheDocument();
  });
});
