import { PageContainer, type ProColumns } from '@ant-design/pro-components';
import { Alert, Button, Form, Input, Select, Space, Spin, Table, Tag, Typography, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useCallback, useEffect, useMemo, useState } from 'react';

import {
  formatRemoteRowsError,
  normalizeRemoteRowsError,
  type RemoteRowsError,
} from '../../hooks/useRemoteRows';
import {
  assignSystemRoleUsers,
  fetchSystemRoleUsers,
  removeSystemRoleUsers,
  type RoleAssignedUser,
  type RoleAvailableUser,
  type RoleUsersResult,
} from '../../services/aiBrain';
import { formatMutationError } from '../../utils/managementCrud';

const { Text } = Typography;

type AssignFormValues = {
  user_ids: string[];
};

function parseRoleId(pathname: string) {
  const match = pathname.match(/^\/system\/roles\/([^/]+)\/users\/?$/);
  return match?.[1] ? decodeURIComponent(match[1]) : '';
}

function roleStatusTag(status: string) {
  return status === 'active' ? (
    <Tag color="green">启用</Tag>
  ) : (
    <Tag color="default">停用</Tag>
  );
}

function assignedColumns(onRemove: (row: RoleAssignedUser) => void): ColumnsType<RoleAssignedUser> {
  return [
    {
      dataIndex: 'display_name',
      title: '显示名称',
      width: 200,
      render: (_, row) => row.display_name || '-',
    },
    {
      dataIndex: 'username',
      title: '登录账号',
      width: 260,
      render: (_, row) => row.username || '-',
    },
    {
      dataIndex: 'status',
      title: '用户状态',
      width: 120,
      render: (_, row) =>
        row.status === 'active' ? (
          <Tag color="green">启用</Tag>
        ) : row.status === 'missing' ? (
          <Tag color="red">账号已删除</Tag>
        ) : (
          <Tag color="default">停用</Tag>
        ),
    },
    {
      key: 'actions',
      title: '操作',
      width: 120,
      render: (_, row) => (
        <Button danger onClick={() => onRemove(row)} type="link">
          移除
        </Button>
      ),
    },
  ];
}

function availableOptions(users: RoleAvailableUser[]) {
  return users.map((user) => ({
    label: user.display_name ? `${user.display_name} (${user.username || user.id})` : user.username || user.id,
    value: user.id,
  }));
}

export default function RoleUsersPage() {
  const roleId = useMemo(() => parseRoleId(window.location.pathname), []);
  const [form] = Form.useForm<AssignFormValues>();
  const [result, setResult] = useState<RoleUsersResult>();
  const [error, setError] = useState<RemoteRowsError>();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [keyword, setKeyword] = useState('');

  const load = useCallback(async () => {
    if (!roleId) {
      setLoading(false);
      setError({ message: '缺少角色 ID 参数' });
      return;
    }
    setLoading(true);
    try {
      const next = await fetchSystemRoleUsers(roleId, {
        keyword: keyword.trim() || undefined,
        page,
        pageSize,
      });
      setResult(next);
      setError(undefined);
      form.setFieldsValue({ user_ids: [] });
    } catch (loadError) {
      setError(normalizeRemoteRowsError(loadError));
      setResult(undefined);
    } finally {
      setLoading(false);
    }
  }, [form, keyword, page, pageSize, roleId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleRemove = useCallback(
    async (row: RoleAssignedUser) => {
      if (!roleId) {
        return;
      }
      setSaving(true);
      try {
        await removeSystemRoleUsers(roleId, [row.id]);
        message.success('已从该角色移除用户');
        await load();
      } catch (removeError) {
        message.error(formatMutationError(removeError));
      } finally {
        setSaving(false);
      }
    },
    [load, roleId],
  );

  const handleAssign = useCallback(async () => {
    if (!roleId) {
      return;
    }
    const values = await form.validateFields();
    if (!values.user_ids?.length) {
      message.warning('请先选择要分配的用户');
      return;
    }
    setSaving(true);
    try {
      await assignSystemRoleUsers(roleId, values.user_ids);
      message.success('已分配用户到该角色');
      await load();
    } catch (assignError) {
      message.error(formatMutationError(assignError));
    } finally {
      setSaving(false);
    }
  }, [form, load, roleId]);

  const columns = useMemo(() => assignedColumns((row) => void handleRemove(row)), [handleRemove]);
  const role = result?.role;
  const assignedTotal = result?.assigned_total ?? result?.total ?? 0;
  const availableUsers = result?.available_users ?? [];

  return (
    <PageContainer
      breadcrumb={{
        items: [
          { title: '系统管理' },
          { title: '角色管理', href: '/system/roles' },
          { title: role ? `分配用户 · ${role.name}` : '分配用户' },
        ],
      }}
      extra={
        <Button href="/system/roles" type="default">
          返回角色管理
        </Button>
      }
      title={role ? `分配用户 · ${role.name}` : '分配用户'}
    >
      <Spin spinning={loading}>
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          {error ? <Alert showIcon title={formatRemoteRowsError(error)} type="error" /> : null}
          {role ? (
            <Space size={[8, 8]} wrap>
              <Tag color="blue">{role.code}</Tag>
              {roleStatusTag(role.status)}
              <Tag color={role.is_system ? 'purple' : 'default'}>
                {role.is_system ? '系统角色' : '自定义角色'}
              </Tag>
              <Tag color={assignedTotal > 0 ? 'orange' : 'default'}>{`已分配 ${assignedTotal} 个用户`}</Tag>
              <Tag color="default">{`可分配 ${availableUsers.length} 个用户`}</Tag>
            </Space>
          ) : null}
          <Space wrap>
            <Input.Search
              allowClear
              aria-label="搜索已分配用户"
              onChange={(event) => {
                setKeyword(event.target.value);
                setPage(1);
              }}
              placeholder="搜索已分配用户（显示名称或登录账号）"
              style={{ width: 320 }}
            />
          </Space>
          <Form<AssignFormValues> form={form} layout="vertical">
            <Form.Item
              extra="从系统启用账号中选择要分配到该角色的用户，提交后用户立即获得该角色权限。"
              label="分配用户"
              name="user_ids"
            >
              <Select
                allowClear
                disabled={!availableUsers.length || role?.status !== 'active' || !role?.is_assignable}
                filterOption={(input, option) =>
                  String(option?.label ?? '').toLowerCase().includes(input.toLowerCase())
                }
                mode="multiple"
                options={availableOptions(availableUsers)}
                placeholder={
                  role?.status !== 'active'
                    ? '角色已停用，不能分配用户'
                    : availableUsers.length
                      ? '请选择要分配的用户（可多选）'
                      : '没有可分配的用户'
                }
                showSearch
                style={{ width: '100%' }}
              />
            </Form.Item>
            <Space>
              <Button
                disabled={!availableUsers.length || role?.status !== 'active' || !role?.is_assignable}
                loading={saving}
                onClick={() => void handleAssign()}
                type="primary"
              >
                分配到该角色
              </Button>
            </Space>
          </Form>
          <div>
            <Text strong>当前占用该角色的用户</Text>
            <Table<RoleAssignedUser>
              columns={columns}
              dataSource={result?.items ?? []}
              locale={{ emptyText: '当前没有用户使用该角色' }}
              pagination={{
                current: result?.page ?? page,
                onChange: (nextPage, nextPageSize) => {
                  setPage(nextPage);
                  setPageSize(nextPageSize ?? pageSize);
                },
                pageSize: result?.page_size ?? pageSize,
                showSizeChanger: true,
                showTotal: (total) => `共 ${total} 条`,
                total: assignedTotal,
              }}
              rowKey="id"
              scroll={{ x: 760 }}
              size="small"
              tableLayout="fixed"
            />
          </div>
        </Space>
      </Spin>
    </PageContainer>
  );
}
