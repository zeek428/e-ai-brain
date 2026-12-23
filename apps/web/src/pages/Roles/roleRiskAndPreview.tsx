import { Alert, Descriptions, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';

import { StatusTag } from '../../components/ManagementListPage';
import type { RoleRiskPrecheck, UserMenuPreview } from '../../services/aiBrain';

const { Text } = Typography;

export const SCOPE_TYPE_LABELS: Record<string, string> = {
  department: '部门',
  global: '全局',
  knowledge_space: '知识空间',
  product: '产品',
  review_assignment: '评审任务',
};
export const SCOPE_TYPE_COLORS: Record<string, string> = {
  department: 'cyan',
  global: 'purple',
  knowledge_space: 'geekblue',
  product: 'blue',
  review_assignment: 'gold',
};

export function renderDiagnosticReasons(reasons: string[]) {
  if (!reasons.length) {
    return <Text type="secondary">-</Text>;
  }
  return (
    <Space size={[4, 4]} wrap>
      {reasons.map((reason) => (
        <Tag key={reason}>{reason}</Tag>
      ))}
    </Space>
  );
}

function roleRiskStatusLabel(status: string) {
  if (status === 'pass') {
    return '可保存';
  }
  if (status === 'blocked') {
    return '阻断保存';
  }
  return '需关注';
}

function roleRiskStatusColor(status: string) {
  if (status === 'pass') {
    return 'success';
  }
  if (status === 'blocked') {
    return 'error';
  }
  return 'warning';
}

function roleRiskTagColor(status: string) {
  if (status === 'pass') {
    return 'green';
  }
  if (status === 'blocked') {
    return 'red';
  }
  return 'gold';
}

function renderScopeAccessCounts(counts: Record<string, Record<string, number>>) {
  const entries = Object.entries(counts);
  if (!entries.length) {
    return <Text type="secondary">未配置 scope</Text>;
  }
  return (
    <Space size={[4, 4]} wrap>
      {entries.map(([scopeType, accessCounts]) => (
        <Tag color={SCOPE_TYPE_COLORS[scopeType] ?? 'default'} key={scopeType}>
          {SCOPE_TYPE_LABELS[scopeType] ?? scopeType} · 读 {accessCounts.read ?? 0} / 写{' '}
          {accessCounts.write ?? 0} / 管 {accessCounts.admin ?? 0}
        </Tag>
      ))}
    </Space>
  );
}

export function renderUserMenuPreview(preview: UserMenuPreview | undefined) {
  if (!preview) {
    return null;
  }
  const blockedMenuColumns: ColumnsType<UserMenuPreview['blocked_menus'][number]> = [
    {
      dataIndex: 'name',
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Text strong>{row.name || row.code}</Text>
          <Text type="secondary">{row.path || row.code}</Text>
        </Space>
      ),
      title: '阻断入口',
      width: 220,
    },
    {
      dataIndex: 'message',
      render: (_, row) => (
        <Space orientation="vertical" size={4}>
          <Text>{row.message}</Text>
          {row.missing_permission_codes?.length ? (
            <Text type="secondary">缺少权限点：{row.missing_permission_codes.join('、')}</Text>
          ) : null}
        </Space>
      ),
      title: '原因',
    },
  ];
  return (
    <div className="role-user-menu-preview">
      <Space size={[8, 8]} wrap>
        <Tag color="cyan">可见菜单 {preview.summary.visible_menu_count}</Tag>
        <Tag color="blue">授权菜单 {preview.summary.granted_menu_count}</Tag>
        <Tag color={preview.summary.blocked_menu_count ? 'red' : 'green'}>
          阻断菜单 {preview.summary.blocked_menu_count}
        </Tag>
        <Tag>{preview.scope_summary || '未配置数据范围'}</Tag>
      </Space>
      <Descriptions bordered column={2} size="small">
        <Descriptions.Item label="用户" span={2}>
          {preview.user.display_name || preview.user.username || preview.user.id}
        </Descriptions.Item>
        <Descriptions.Item label="角色" span={2}>
          {renderDiagnosticReasons(preview.effective.role_codes)}
        </Descriptions.Item>
        <Descriptions.Item label="可见入口" span={2}>
          {preview.visible_menus.length ? (
            <Space size={[4, 4]} wrap>
              {preview.visible_menus.slice(0, 12).map((menu) => (
                <Tag color="cyan" key={menu.code}>
                  {menu.name || menu.code}
                </Tag>
              ))}
              {preview.visible_menus.length > 12 ? <Tag>+{preview.visible_menus.length - 12}</Tag> : null}
            </Space>
          ) : (
            <Text type="secondary">暂无可见入口</Text>
          )}
        </Descriptions.Item>
      </Descriptions>
      {preview.blocked_menus.length ? (
        <Table<UserMenuPreview['blocked_menus'][number]>
          columns={blockedMenuColumns}
          dataSource={preview.blocked_menus}
          pagination={false}
          rowKey="code"
          scroll={{ x: 720 }}
          size="small"
          tableLayout="fixed"
        />
      ) : (
        <StatusTag color="green" label="菜单视角无阻断" />
      )}
    </div>
  );
}

export function renderRoleRiskPrecheck(result: RoleRiskPrecheck | undefined) {
  if (!result) {
    return (
      <Alert
        title="保存前可先运行风险预检"
        description="预检会检查菜单权限缺口、数据范围覆盖和高风险权限，避免菜单能点但接口 Forbidden。"
        showIcon
        type="info"
      />
    );
  }
  const riskColumns: ColumnsType<RoleRiskPrecheck['risks'][number]> = [
    {
      dataIndex: 'code',
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Tag color={row.severity === 'blocked' ? 'red' : row.severity === 'risk' ? 'red' : 'gold'}>
            {row.severity}
          </Tag>
          <Text type="secondary">{row.code}</Text>
        </Space>
      ),
      title: '风险',
      width: 150,
    },
    {
      dataIndex: 'message',
      render: (_, row) => (
        <Space orientation="vertical" size={4}>
          <Text>{row.message}</Text>
          {row.permission_codes?.length ? (
            <Text type="secondary">涉及权限：{row.permission_codes.join('、')}</Text>
          ) : null}
        </Space>
      ),
      title: '说明',
    },
  ];
  return (
    <div className="role-risk-precheck-result">
      <Alert
        title={`风险预检：${roleRiskStatusLabel(result.decision.status)}`}
        description={`候选配置包含 ${result.decision.risk_count} 个风险项；${
          result.decision.can_save ? '允许保存，但建议确认提示项。' : '存在阻断项，请按修复建议处理后再保存。'
        }`}
        showIcon
        type={roleRiskStatusColor(result.decision.status)}
      />
      <Space size={[8, 8]} wrap>
        <Tag color={roleRiskTagColor(result.decision.status)}>{roleRiskStatusLabel(result.decision.status)}</Tag>
        <Tag color="cyan">候选菜单 {result.candidate.menu_count}</Tag>
        <Tag color="blue">候选权限 {result.candidate.permission_count}</Tag>
        <Tag color={result.candidate.scope_count ? 'purple' : 'gold'}>候选范围 {result.candidate.scope_count}</Tag>
        {result.candidate.high_risk_permission_count ? (
          <Tag color="red">高风险权限 {result.candidate.high_risk_permission_count}</Tag>
        ) : null}
      </Space>
      <Descriptions bordered column={1} size="small">
        <Descriptions.Item label="当前 scope">{renderScopeAccessCounts(result.scope_comparison.current)}</Descriptions.Item>
        <Descriptions.Item label="候选 scope">{renderScopeAccessCounts(result.scope_comparison.candidate)}</Descriptions.Item>
        <Descriptions.Item label="自动修复建议">
          {result.auto_fix_suggestions.length ? (
            <Space orientation="vertical" size={4}>
              {result.auto_fix_suggestions.map((suggestion) => (
                <Text key={`${suggestion.action}:${suggestion.description}`}>
                  {suggestion.description}
                  {suggestion.permission_codes?.length ? `（${suggestion.permission_codes.join('、')}）` : ''}
                </Text>
              ))}
            </Space>
          ) : (
            <Text type="secondary">暂无修复建议</Text>
          )}
        </Descriptions.Item>
      </Descriptions>
      {result.risks.length ? (
        <Table<RoleRiskPrecheck['risks'][number]>
          columns={riskColumns}
          dataSource={result.risks}
          pagination={false}
          rowKey={(row) => `${row.code}:${row.message}`}
          scroll={{ x: 640 }}
          size="small"
          tableLayout="fixed"
        />
      ) : null}
    </div>
  );
}

