import {
  CheckCircleOutlined,
  ReloadOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { PageContainer } from '@ant-design/pro-components';
import { Badge, Button, Empty, Input, Space, Table, Tabs, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useCallback, useEffect, useMemo, useState } from 'react';

import {
  fetchPersonalTodos,
  TODO_TYPE_TABS,
  type PersonalTodoItem,
} from '../../services/personalWorkspaceClient';
import { formatDisplayDateTime } from '../../utils/dateTime';
import { navigateTo } from '../../utils/navigation';
import './MyWorkspace.css';

const PRIORITY_COLORS: Record<string, string> = {
  P0: 'red',
  P1: 'orange',
  P2: 'blue',
  critical: 'red',
  major: 'orange',
  minor: 'blue',
  trivial: 'default',
  blocker: 'red',
};

const STATUS_COLORS: Record<string, string> = {
  pending: 'orange',
  waiting_human: 'orange',
  blocked: 'red',
  failed: 'red',
  submitted: 'blue',
  approved: 'green',
  rejected: 'red',
  designing: 'processing',
  open: 'orange',
  triaged: 'processing',
};

// 「全部」视图每类截断上限，与后端 _PENDING_REVIEW_PAGE_SIZE 保持一致。
const TODO_TYPE_CAP = 100;

export default function MyTodosPage() {
  const [items, setItems] = useState<PersonalTodoItem[]>([]);
  const [total, setTotal] = useState(0);
  const [byType, setByType] = useState<Record<string, number>>({});
  const [truncated, setTruncated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeType, setActiveType] = useState('all');
  const [keyword, setKeyword] = useState('');
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const load = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchPersonalTodos({
        todoType: activeType,
        keyword: appliedKeyword,
        page,
        pageSize,
      });
      setItems(data.items);
      setTotal(data.total);
      setByType(data.by_type ?? {});
      setTruncated(Boolean(data.truncated));
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : '加载待办失败，请稍后重试。');
    } finally {
      setLoading(false);
    }
  }, [activeType, appliedKeyword, page]);

  useEffect(() => {
    let cancelled = false;
    const run = async () => {
      setLoading(true);
      setError(null);
      try {
        const data = await fetchPersonalTodos({
          todoType: activeType,
          keyword: appliedKeyword,
          page,
          pageSize,
        });
        if (cancelled) {
          return;
        }
        setItems(data.items);
        setTotal(data.total);
        setByType(data.by_type ?? {});
        setTruncated(Boolean(data.truncated));
      } catch (loadError) {
        if (!cancelled) {
          setError(loadError instanceof Error ? loadError.message : '加载待办失败，请稍后重试。');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [activeType, appliedKeyword, page]);

  const columns = useMemo<ColumnsType<PersonalTodoItem>>(
    () => [
      {
        dataIndex: 'type_label',
        key: 'type',
        render: (_value, record) => <Tag>{record.type_label}</Tag>,
        title: '类型',
        width: 110,
      },
      {
        dataIndex: 'title',
        ellipsis: true,
        key: 'title',
        render: (_value, record) => (
          <a
            onClick={() => {
              navigateTo(record.deeplink);
            }}
          >
            {record.title}
          </a>
        ),
        title: '标题',
      },
      {
        dataIndex: 'product_name',
        key: 'product',
        render: (value: string) => value || '-',
        title: '产品',
        width: 150,
      },
      {
        dataIndex: 'priority',
        key: 'priority',
        render: (value: string) =>
          value && value !== 'P1' ? (
            <Tag color={PRIORITY_COLORS[value] ?? 'default'}>{value}</Tag>
          ) : (
            <Tag>P1</Tag>
          ),
        title: '优先级',
        width: 90,
      },
      {
        dataIndex: 'status',
        key: 'status',
        render: (value: string) => (
          <Tag color={STATUS_COLORS[value] ?? 'default'}>{value}</Tag>
        ),
        title: '状态',
        width: 110,
      },
      {
        dataIndex: 'created_at',
        key: 'created_at',
        render: (value: string | null) => formatDisplayDateTime(value),
        title: '创建时间',
        width: 150,
      },
      {
        key: 'actions',
        render: (_value, record) => (
          <Button
            icon={<RightOutlined />}
            onClick={() => {
              navigateTo(record.deeplink);
            }}
            size="small"
            type="primary"
          >
            去处理
          </Button>
        ),
        title: '操作',
        width: 100,
      },
    ],
    [],
  );

  const tabItems = TODO_TYPE_TABS.map((tab) => ({
    children: null,
    key: tab.key,
    label:
      tab.key === 'all'
        ? `${tab.label}${total > 0 ? ` (${total})` : ''}`
        : `${tab.label}${
            (byType[tab.key] ?? 0) > 0 ? ` (${byType[tab.key]})` : ''
          }`,
  }));

  const typedCounts = byType;

  return (
    <PageContainer
      breadcrumb={{}}
      subTitle="需要你处理的各类事项统一汇总"
      title="我的待办"
    >
      <div className="my-todo-toolbar">
        <Tabs
          activeKey={activeType}
          className="my-todo-tabs"
          items={tabItems}
          onChange={(key) => {
            setActiveType(key);
            setPage(1);
          }}
        />
        <Space className="my-todo-filters" wrap>
          <Input.Search
            allowClear
            onSearch={(value) => {
              setAppliedKeyword(value);
              setPage(1);
            }}
            placeholder="搜索标题 / 产品"
            style={{ width: 220 }}
            value={keyword}
            onChange={(event) => setKeyword(event.target.value)}
          />
          <Button icon={<ReloadOutlined />} onClick={() => void load()}>
            刷新
          </Button>
        </Space>
      </div>

      {error ? (
        <Typography.Paragraph className="my-todo-error" type="danger">
          {error}
        </Typography.Paragraph>
      ) : null}

      {activeType === 'all' && truncated ? (
        <Typography.Paragraph className="my-todo-truncated" type="secondary">
          「全部」视图每类最多展示近期 {TODO_TYPE_CAP} 条，请切换到具体类型查看完整列表。
        </Typography.Paragraph>
      ) : null}

      <Table<PersonalTodoItem>
        columns={columns}
        dataSource={items}
        loading={loading}
        locale={{
          emptyText: (
            <Empty
              description={
                activeType === 'all' ? (
                  <span>
                    <CheckCircleOutlined style={{ color: '#52c41a' }} /> 太棒了，没有待处理的事项
                  </span>
                ) : (
                  '该类型暂无待办'
                )
              }
              image={Empty.PRESENTED_IMAGE_SIMPLE}
            />
          ),
        }}
        onChange={(pagination) => {
          setPage(pagination.current ?? 1);
        }}
        pagination={{
          current: page,
          pageSize,
          showSizeChanger: false,
          showTotal: (value) => `共 ${value} 条`,
          total,
        }}
        rowKey="id"
        size="middle"
      />

      <div className="my-todo-summary" data-testid="todo-type-counts">
        {TODO_TYPE_TABS.filter((tab) => tab.key !== 'all').map((tab) => (
          <Badge
            count={typedCounts[tab.key] ?? 0}
            key={tab.key}
            overflowCount={99}
            size="small"
            style={{ backgroundColor: (typedCounts[tab.key] ?? 0) > 0 ? '#faad14' : '#d9d9d9' }}
          >
            <Tag
              onClick={() => {
                setActiveType(tab.key);
                setPage(1);
              }}
              className="my-todo-summary-tag"
            >
              {tab.label}
            </Tag>
          </Badge>
        ))}
      </div>
    </PageContainer>
  );
}
