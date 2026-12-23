import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { message, Modal, notification } from 'antd';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import './proComponentsMock';

import RoleUsersPage from '../src/pages/RoleUsers';

const roleUsersResponse = {
  data: {
    assigned_total: 2,
    available_users: [
      {
        display_name: '待分配用户',
        id: 'user_available',
        status: 'active',
        username: 'available@example.com',
      },
    ],
    items: [
      {
        display_name: '已分配用户',
        id: 'user_assigned',
        role_code: 'developer',
        role_id: 'role_developer',
        status: 'active',
        username: 'assigned@example.com',
      },
      {
        display_name: '另一个已分配用户',
        id: 'user_assigned_two',
        role_code: 'developer',
        role_id: 'role_developer',
        status: 'active',
        username: 'assigned2@example.com',
      },
    ],
    page: 1,
    page_size: 10,
    role: {
      code: 'developer',
      id: 'role_developer',
      is_assignable: true,
      is_system: true,
      name: '开发工程师',
      status: 'active',
    },
    total: 2,
  },
};

describe('role user assignment page', () => {
  beforeEach(() => {
    window.history.pushState({}, '', '/system/roles/role_developer/users');
  });

  afterEach(() => {
    Modal.destroyAll();
    message.destroy();
    notification.destroy();
    cleanup();
    window.localStorage.clear();
    vi.restoreAllMocks();
    window.history.pushState({}, '', '/');
  });

  it('shows assigned users and assigns or removes users', async () => {
    const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
      const path = String(input);
      const method = init?.method ?? 'GET';
      expect(init?.headers).toMatchObject({ Authorization: 'Bearer token-admin' });
      if (path.startsWith('/api/system/roles/role_developer/users?') && method === 'GET') {
        return new Response(JSON.stringify(roleUsersResponse), {
          headers: { 'Content-Type': 'application/json' },
          status: 200,
        });
      }
      if (path === '/api/system/roles/role_developer/users' && method === 'POST') {
        return new Response(
          JSON.stringify({ data: { assigned_user_ids: ['user_available'], role_code: 'developer', unchanged_user_ids: [] } }),
          { headers: { 'Content-Type': 'application/json' }, status: 200 },
        );
      }
      if (path === '/api/system/roles/role_developer/users/remove' && method === 'POST') {
        return new Response(
          JSON.stringify({ data: { removed_user_ids: ['user_assigned'], role_code: 'developer', unchanged_user_ids: [] } }),
          { headers: { 'Content-Type': 'application/json' }, status: 200 },
        );
      }
      throw new Error(`Unexpected fetch call: ${path} ${method}`);
    });
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');
    vi.stubGlobal('fetch', fetchMock);

    render(<RoleUsersPage />);

    expect(await screen.findByText('已分配用户')).toBeInTheDocument();
    expect(screen.getByText('另一个已分配用户')).toBeInTheDocument();
    expect(screen.getByText('已分配 2 个用户')).toBeInTheDocument();
    expect(screen.getByText('可分配 1 个用户')).toBeInTheDocument();

    // Assign an available user
    const assignSelect = screen.getByLabelText('分配用户');
    fireEvent.mouseDown(assignSelect);
    const options = await screen.findAllByText('待分配用户 (available@example.com)');
    fireEvent.click(options[0]);
    fireEvent.click(screen.getByRole('button', { name: '分配到该角色' }));

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([path, init]) =>
            String(path) === '/api/system/roles/role_developer/users' &&
            init?.method === 'POST' &&
            JSON.parse(String(init?.body))?.user_ids?.[0] === 'user_available',
        ),
      ).toBe(true),
    );

    // Remove an assigned user
    const assignedRow = screen.getByText('已分配用户').closest('tr');
    expect(assignedRow).not.toBeNull();
    fireEvent.click(within(assignedRow as HTMLElement).getByRole('button', { name: '移除' }));

    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(
          ([path, init]) =>
            String(path) === '/api/system/roles/role_developer/users/remove' &&
            init?.method === 'POST' &&
            JSON.parse(String(init?.body))?.user_ids?.[0] === 'user_assigned',
        ),
      ).toBe(true),
    );
  });
});
