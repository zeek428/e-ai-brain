import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import './proComponentsMock';

import MyTodosPage from '../src/pages/MyWorkspace/MyTodos';

function installTodosFetchMock(options: { truncated?: boolean } = {}) {
  const rows = [
    {
      id: 'requirement:req_001',
      todo_type: 'requirement',
      type_label: '我的需求',
      title: '评审链路需求',
      status: 'submitted',
      priority: 'P1',
      product_id: 'product_001',
      product_name: 'AI Brain',
      created_at: '2026-12-23T10:00:00Z',
      deadline: null,
      deeplink: '/delivery/requirements?assignee=admin%40example.com&title=%E8%AF%84%E5%AE%A1',
      payload: {},
    },
    {
      id: 'bug:bug_001',
      todo_type: 'bug',
      type_label: '我的 Bug',
      title: '列表筛选失灵',
      status: 'open',
      priority: 'P2',
      product_id: 'product_001',
      product_name: 'AI Brain',
      created_at: '2026-12-23T11:00:00Z',
      deadline: null,
      deeplink: '/delivery/bugs?assignee=admin%40example.com',
      payload: {},
    },
  ];
  const fetchMock = vi.fn<typeof fetch>(async (input) => {
    const url = String(input);
    if (url.includes('/api/personal-workspace/todos')) {
      return new Response(
        JSON.stringify({
          data: {
            items: rows,
            total: rows.length,
            page: 1,
            page_size: 20,
            by_type: { requirement: 1, bug: 1 },
            truncated: Boolean(options.truncated),
          },
          trace_id: 'trace_test',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }
    throw new Error(`Unexpected fetch call: ${url}`);
  });
  vi.stubGlobal('fetch', fetchMock);
  return { fetchMock };
}

describe('MyTodosPage', () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    window.localStorage.clear();
  });

  it('shows total count on the "全部" tab and per-type counts on type tabs', async () => {
    installTodosFetchMock();
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');

    render(<MyTodosPage />);

    const allTab = await screen.findByRole('tab', { name: /全部 \(2\)/ });
    expect(allTab).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /我的需求 \(1\)/ })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /我的 Bug \(1\)/ })).toBeInTheDocument();
  });

  it('shows the 100-item truncation notice when backend reports truncation', async () => {
    installTodosFetchMock({ truncated: true });
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');

    render(<MyTodosPage />);

    const notice = await screen.findByText(/「全部」视图每类最多展示近期 100 条/);
    expect(notice).toBeInTheDocument();
  });

  it('does not show the truncation notice when nothing is truncated', async () => {
    installTodosFetchMock();
    window.localStorage.setItem('ai_brain_access_token', 'token-admin');

    render(<MyTodosPage />);

    await screen.findByText('评审链路需求');
    expect(screen.queryByText(/「全部」视图每类最多展示近期/)).not.toBeInTheDocument();
  });
});
