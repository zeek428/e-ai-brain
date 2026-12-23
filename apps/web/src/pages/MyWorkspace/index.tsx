import { PageContainer } from '@ant-design/pro-components';
import { Empty, Typography } from 'antd';
import { navigateTo } from '../../utils/navigation';
import './MyWorkspace.css';

/**
 * /my 工作台首页占位：P1 将聚合概览卡片、动态与个人资料。
 * 当前将「我的待办」作为主内容入口，避免空页面。
 */
export default function MyWorkspaceHome() {
  return (
    <PageContainer breadcrumb={{}} subTitle="个人相关信息统一入口" title="个人工作台">
      <Empty
        description={
          <span>
            概览功能建设中。前往{' '}
            <Typography.Link
              onClick={() => {
                navigateTo('/my/todos');
              }}
            >
              我的待办
            </Typography.Link>{' '}
            查看需要处理的事项。
          </span>
        }
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        style={{ padding: '64px 0' }}
      />
    </PageContainer>
  );
}
