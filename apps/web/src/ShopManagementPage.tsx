import { useCallback, useState } from 'react';
import { Button, Layout, Typography } from 'antd';
import { ShopBindings } from './ShopRoutingSettings';

const { Header, Content } = Layout;

export function ShopManagementPage({ username = 'web-user' }: { username?: string } = {}) {
  const [refreshKey, setRefreshKey] = useState(0);
  const request = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const separator = path.includes('?') ? '&' : '?';
    const response = await fetch(`${path}${separator}username=${encodeURIComponent(username)}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...init?.headers },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.code ?? 'REQUEST_FAILED');
    }
    return response.json();
  }, [username]);

  return <>
    <Header className="topbar">
      <div>
        <Typography.Title level={4}>店铺账号管理</Typography.Title>
        <Typography.Text type="secondary">按店铺维护登录资料与机器人绑定</Typography.Text>
      </div>
      <Button onClick={() => setRefreshKey(value => value + 1)}>刷新</Button>
    </Header>
    <Content className="content-area">
      <div className="rpa-page"><ShopBindings request={request} refreshKey={refreshKey} /></div>
    </Content>
  </>;
}
