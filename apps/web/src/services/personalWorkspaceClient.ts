import { apiRequest } from './apiClient';
import { requireAccessToken } from './authClient';

export type PersonalTodoItem = {
  created_at: string | null;
  deadline: string | null;
  deeplink: string;
  id: string;
  payload: Record<string, unknown>;
  priority: string;
  product_id: string;
  product_name: string;
  status: string;
  title: string;
  todo_type: string;
  type_label: string;
};

export type PersonalSummary = {
  generated_at: string | null;
  mine: { bugs: number; requirements: number };
  todos: { by_type: Record<string, number>; total: number };
  truncated: boolean;
};

export type PersonalTodoList = {
  by_type: Record<string, number>;
  items: PersonalTodoItem[];
  page: number;
  page_size: number;
  total: number;
  truncated: boolean;
};

export const TODO_TYPE_TABS: Array<{ key: string; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'human_review', label: '人工评审' },
  { key: 'decision_request', label: '协同决策' },
  { key: 'assistant_draft', label: '助理草案' },
  { key: 'knowledge_deposit', label: '知识沉淀' },
  { key: 'requirement', label: '我的需求' },
  { key: 'bug', label: '我的 Bug' },
  { key: 'ai_task', label: '异常任务' },
  { key: 'rd_work_item', label: '研发工作项' },
];

export async function fetchPersonalSummary(): Promise<PersonalSummary> {
  const token = requireAccessToken();
  return apiRequest<PersonalSummary>('/api/personal-workspace/summary', { token });
}

export async function fetchPersonalTodos(params: {
  keyword?: string;
  page?: number;
  pageSize?: number;
  productId?: string;
  todoType?: string;
}): Promise<PersonalTodoList> {
  const token = requireAccessToken();
  const query = new URLSearchParams();
  if (params.todoType && params.todoType !== 'all') {
    query.set('todo_type', params.todoType);
  }
  if (params.productId) {
    query.set('product_id', params.productId);
  }
  if (params.keyword?.trim()) {
    query.set('keyword', params.keyword.trim());
  }
  query.set('page', String(params.page ?? 1));
  query.set('page_size', String(params.pageSize ?? 20));
  return apiRequest<PersonalTodoList>(`/api/personal-workspace/todos?${query.toString()}`, {
    token,
  });
}
