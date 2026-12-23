import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import './proComponentsMock';

import UsersPage from '../src/pages/Users';

const usersEnvelope = {
  data: {
    items: [
      {
        display_name: '待设置密码用户',
        id: 'user_pending',
        local_password_configured: false,
        login_methods: [],
        roles: ['viewer'],
        status: 'active',
        username: 'pending@example.com',
      },
    ],
    page: 1,
    page_size: 10,
    total: 1,
  },
};

const configuredUsersEnvelope = {
  data: {
    items: [
      {
        display_name: '已配置密码用户',
        id: 'user_configured',
        local_password_configured: true,
        login_methods: ['password'],
        roles: ['viewer'],
        status: 'active',
        username: 'configured@example.com',
      },
    ],
    page: 1,
    page_size: 10,
    total: 1,
  },
};

const roleCatalogEnvelope = {
  data: {
    items: [
      {
        id: 'role_viewer',
        code: 'viewer',
        description: '只读',
        is_assignable: true,
        is_system: true,
        menu_codes: ['workspace.dashboard'],
        name: '查看者',
        permission_codes: ['workspace.read'],
        scopes: [],
        sort_order: 60,
        status: 'active',
      },
    ],
    total: 1,
  },
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    headers: { 'Content-Type': 'application/json' },
    status,
  });
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('UsersPage email invitation flow', () => {
  it('requires an email login account and hides the password field in the create modal', async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input) => {
      if (String(input).startsWith('/api/auth/roles')) {
        return jsonResponse(roleCatalogEnvelope);
      }
      if (String(input).startsWith('/api/users')) {
        return jsonResponse(usersEnvelope);
      }
      return jsonResponse({ data: {} });
    });
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');
    vi.stubGlobal('fetch', fetchMock);

    render(<UsersPage />);
    fireEvent.click(await screen.findByRole('button', { name: /新增用户/ }));
    const modal = await screen.findByText('新增用户', { selector: '.ant-modal-title, .ant-modal-header *' });
    expect(modal).toBeInTheDocument();

    expect(document.querySelector('.ant-modal input[name="password"]')).toBeNull();
    expect(document.querySelector('.ant-modal input[type="password"]')).toBeNull();
    expect(screen.queryByText('登录密码')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('name@company.com')).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText('name@company.com'), {
      target: { value: 'not-an-email' },
    });
    const dialog = await screen.findByRole('dialog', { name: '新增用户' });
    const okButton = within(dialog).getByRole('button', { name: /确\s*定|OK/ });
    fireEvent.click(okButton);
    expect(await screen.findByText('登录账号必须是有效的邮箱地址')).toBeInTheDocument();
  });

  it('shows resend invitation action for users without local password', async () => {
    const calls: string[] = [];
    const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
      calls.push(`${init?.method ?? 'GET'} ${String(input)}`);
      if (String(input).startsWith('/api/auth/roles')) {
        return jsonResponse(roleCatalogEnvelope);
      }
      if (String(input).startsWith('/api/users/user_pending/resend-invitation')) {
        return jsonResponse({
          data: { invitation_email_sent: true, user_id: 'user_pending', username: 'pending@example.com' },
        });
      }
      if (String(input).startsWith('/api/users')) {
        return jsonResponse(usersEnvelope);
      }
      return jsonResponse({ data: {} });
    });
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');
    vi.stubGlobal('fetch', fetchMock);

    render(<UsersPage />);
    expect(await screen.findByText('pending@example.com')).toBeInTheDocument();
    const resendButton = await screen.findByRole('button', { name: /重发邀请/ });
    fireEvent.click(resendButton);
    const confirm = await screen.findByRole('button', { name: /发\s*送/ });
    fireEvent.click(confirm);
    await waitFor(() => {
      expect(calls.some((call) => call.startsWith('POST /api/users/user_pending/resend-invitation'))).toBe(true);
    });
  });

  it('shows reset password action for users who already configured a password', async () => {
    const calls: string[] = [];
    const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
      calls.push(`${init?.method ?? 'GET'} ${String(input)}`);
      if (String(input).startsWith('/api/auth/roles')) {
        return jsonResponse(roleCatalogEnvelope);
      }
      if (String(input).startsWith('/api/users/user_configured/reset-password')) {
        return jsonResponse({
          data: {
            invitation_email_sent: true,
            password_reset_requested: true,
            user_id: 'user_configured',
            username: 'configured@example.com',
          },
        });
      }
      if (String(input).startsWith('/api/users')) {
        return jsonResponse(configuredUsersEnvelope);
      }
      return jsonResponse({ data: {} });
    });
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');
    vi.stubGlobal('fetch', fetchMock);

    render(<UsersPage />);
    expect(await screen.findByText('configured@example.com')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /重发邀请/ })).not.toBeInTheDocument();
    const resetButton = await screen.findByRole('button', { name: /重置密码/ });
    fireEvent.click(resetButton);
    const confirm = await screen.findByRole('button', { name: /发\s*送/ });
    fireEvent.click(confirm);
    await waitFor(() => {
      expect(calls.some((call) => call.startsWith('POST /api/users/user_configured/reset-password'))).toBe(true);
    });
  });
});
