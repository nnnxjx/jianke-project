import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { BrowserRouter } from 'react-router-dom';
import { ChannelPage } from '../src/ChannelPage';
import { ShopBindings } from '../src/ShopRoutingSettings';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.pushState({}, '', '/');
});

const shop = { originType: '003', shopName: '测试店', platform: 'tmall', platformName: '天猫' };

it.each([false, true])('sends migration on HTTP without randomUUID (target rejected: %s)', async targetRejected => {
  const getRandomValues = vi.fn((bytes: Uint8Array) => bytes.fill(0x7a));
  vi.stubGlobal('crypto', { getRandomValues });
  const path = '/api/v1/shop-agent-bindings/binding-1/migrations';
  const request = vi.fn(async (url: string, _init?: RequestInit) => {
    if (url === '/api/v1/shops') return { items: [shop] };
    if (url === '/api/v1/shop-agent-bindings') {
      return { items: [{ id: 'binding-1', originType: shop.originType, agentId: 'old-agent', revision: 3 }] };
    }
    if (url === '/api/v1/agents') return { items: [{ id: 'new-agent', name: '目标机器', status: 'ONLINE' }] };
    if (url === path) {
      if (targetRejected) throw new Error('AGENT_NOT_FOUND');
      return { migrationId: 'migration-1' };
    }
    return { items: [] };
  });

  render(<ShopBindings request={request as never} />);
  fireEvent.click(await screen.findByRole('button', { name: '迁移机器' }));
  const dialog = await screen.findByRole('dialog');
  fireEvent.mouseDown(within(dialog).getByRole('combobox'));
  fireEvent.click(await screen.findByText('目标机器', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(within(dialog).getByRole('button', { name: '开始迁移' }));

  await waitFor(() => expect(request).toHaveBeenCalledWith(path, {
    method: 'POST',
    body: JSON.stringify({ targetAgentId: 'new-agent', expectedRevision: 3, requestId: '7a'.repeat(16) }),
  }));
  expect(getRandomValues).toHaveBeenCalledTimes(1);
  if (targetRejected) {
    expect(await within(dialog).findByText('目标机器不可用，请重新选择')).toBeInTheDocument();
  } else {
    expect(await within(dialog).findByRole('button', { name: '确认完成迁移' })).toBeInTheDocument();
  }
});

it.each([
  ['SHOP_DIRECTORY_NOT_CONFIGURED', '店铺目录尚未配置，请联系管理员补齐 Nacos shop_directory'],
  ['SHOP_DIRECTORY_UNAVAILABLE', '店铺目录暂时不可用，请稍后重试'],
])('shows %s instead of silently displaying an empty selector, then retries', async (code, text) => {
  let available = false;
  const request = vi.fn(async (path: string) => {
    if (path === '/api/v1/shops') {
      if (!available) throw new Error(code);
      return { items: [shop] };
    }
    return { items: [] };
  });
  render(<ShopBindings request={request as never} />);
  await waitFor(() => expect(screen.getAllByRole('alert').some(alert => alert.textContent?.includes(text))).toBe(true));
  expect(screen.queryByText('上游目录暂无店铺')).not.toBeInTheDocument();
  available = true;
  fireEvent.click(screen.getByRole('button', { name: '重试店铺加载' }));
  expect(await screen.findByText('测试店')).toBeInTheDocument();
  expect(await screen.findByRole('button', { name: '配置登录' })).toBeEnabled();
  expect(request.mock.calls.filter(([path]) => path === '/api/v1/shops')).toHaveLength(2);
});

it('distinguishes a successfully loaded empty catalogue from a request failure', async () => {
  const request = vi.fn(async () => ({ items: [] }));
  render(<ShopBindings request={request as never} />);
  expect(await screen.findByText('上游目录暂无店铺')).toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});

it('loads unbound shops, shows loading state and opens their login configuration', async () => {
  let finish: (value: { items: typeof shop[] }) => void = () => {};
  const request = vi.fn((path: string) => {
    if (path === '/api/v1/shops') return new Promise<{ items: typeof shop[] }>(resolve => { finish = resolve; });
    if (path.endsWith('/login-config')) return Promise.resolve({ revision: 0, loginMethod: 'MANUAL' });
    return Promise.resolve({ items: [] });
  });
  render(<ShopBindings request={request as never} />);
  expect(screen.queryByRole('button', { name: '配置登录' })).not.toBeInTheDocument();
  expect(screen.getByText('正在加载店铺目录')).toBeInTheDocument();
  await act(async () => { finish({ items: [shop] }); });
  fireEvent.click(await screen.findByRole('button', { name: '配置登录' }));
  expect(await screen.findByRole('dialog')).toBeInTheDocument();
  expect(request).toHaveBeenCalledWith('/api/v1/shops/003/login-config');
});

it('navigates from robots to a standalone shop menu and preserves API username transport', async () => {
  const fetcher = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    if (url.pathname === '/api/v1/shops' || url.pathname === '/api/v1/shop-agent-bindings') {
      expect(url.searchParams.get('username')).toBe('web-user');
      expect(new Headers(init?.headers).has('X-Username')).toBe(false);
    }
    return new Response(JSON.stringify({ items: [] }), { status: 200 });
  });
  vi.stubGlobal('fetch', fetcher);
  window.history.pushState({}, '', '/agents');
  render(<BrowserRouter><ChannelPage /></BrowserRouter>);
  expect(await screen.findByRole('heading', { name: '机器人管理' })).toBeInTheDocument();
  expect(screen.queryByPlaceholderText('选择店铺维护登录配置')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('menuitem', { name: '店铺账号管理' }));
  expect(await screen.findByRole('heading', { name: '店铺账号管理' })).toBeInTheDocument();
  expect(window.location.pathname).toBe('/shops');
  expect(screen.getByRole('menuitem', { name: '店铺账号管理' })).toHaveClass('ant-menu-item-selected');
  await screen.findByText('上游目录暂无店铺');
  const before = fetcher.mock.calls.filter(([input]) => new URL(String(input), 'http://localhost').pathname === '/api/v1/shops').length;
  fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
  await waitFor(() => expect(fetcher.mock.calls.filter(([input]) => new URL(String(input), 'http://localhost').pathname === '/api/v1/shops')).toHaveLength(before + 1));
});

it('opens the shop page directly without redirecting to queues', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ items: [] }), { status: 200 })));
  window.history.pushState({}, '', '/shops');
  render(<BrowserRouter><ChannelPage /></BrowserRouter>);
  expect(await screen.findByRole('heading', { name: '店铺账号管理' })).toBeInTheDocument();
  expect(window.location.pathname).toBe('/shops');
  expect(within(screen.getByRole('menu')).getByRole('menuitem', { name: '机器人管理' })).toBeInTheDocument();
});

it('keeps unbound shops usable when binding-list loading fails', async () => {
  const request = vi.fn(async (path: string) => {
    if (path === '/api/v1/shops') return { items: [shop] };
    throw new Error('REQUEST_FAILED');
  });
  render(<ShopBindings request={request as never} />);
  await waitFor(() => expect(screen.getAllByRole('alert').some(alert => alert.textContent?.includes('店铺绑定加载失败'))).toBe(true));
  expect(await screen.findByText('测试店')).toBeInTheDocument();
  expect(await screen.findByRole('button', { name: '登录配置' })).toBeEnabled();
  expect(screen.getByRole('button', { name: '重试绑定加载' })).toBeInTheDocument();
});

it('ignores a late directory failure after a newer refresh has succeeded', async () => {
  let rejectOld: (error: Error) => void = () => {};
  let calls = 0;
  const request = vi.fn((path: string) => {
    if (path === '/api/v1/shops' && calls++ === 0) return new Promise((_resolve, reject) => { rejectOld = reject; });
    return Promise.resolve({ items: path === '/api/v1/shops' ? [shop] : [] });
  });
  const { rerender } = render(<ShopBindings request={request as never} refreshKey={0} />);
  rerender(<ShopBindings request={request as never} refreshKey={1} />);
  expect(await screen.findByText('测试店')).toBeInTheDocument();
  await act(async () => { rejectOld(new Error('SHOP_DIRECTORY_UNAVAILABLE')); });
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '配置登录' })).toBeEnabled();
});

it('saves login configuration from the standalone page with username and revision', async () => {
  const writes: { url: URL; body: Record<string, unknown> }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    let payload: unknown = { items: [] };
    if (url.pathname === '/api/v1/shops') payload = { items: [shop] };
    if (url.pathname.endsWith('/login-config')) {
      payload = { revision: 3, loginMethod: 'PASSWORD', loginAccount: 'existing-account', hasPassword: true };
      if (init?.method === 'PUT') writes.push({ url, body: JSON.parse(String(init.body)) });
    }
    return new Response(JSON.stringify(payload), { status: 200 });
  }));
  window.history.pushState({}, '', '/shops');
  render(<BrowserRouter><ChannelPage /></BrowserRouter>);
  fireEvent.click(await screen.findByRole('button', { name: '配置登录' }));
  const dialog = await screen.findByRole('dialog');
  await waitFor(() => expect(within(dialog).getByLabelText('登录账号')).toHaveValue('existing-account'));
  expect(within(dialog).getByText('密码已设置')).toBeInTheDocument();
  expect(within(dialog).queryByLabelText('新密码')).not.toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText('登录账号'), { target: { value: 'changed-account' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].url.searchParams.get('username')).toBe('web-user');
  expect(writes[0].body).toMatchObject({ loginMethod: 'PASSWORD', loginAccount: 'changed-account', expectedRevision: 3 });
  expect(writes[0].body).not.toHaveProperty('password');
  expect(writes[0].body).not.toHaveProperty('credentialRef');
});

type TestLoginConfig = {revision:number; loginMethod:string; hasPassword:boolean; loginAccount?:string; loginPhone?:string; otpChannelId?:string};
function loginRequest(config: TestLoginConfig = { revision: 0, loginMethod: 'MANUAL', hasPassword: false }, extra?: (path: string) => unknown) {
  const writes: Record<string, unknown>[] = [];
  const request = vi.fn(async (path: string, init?: RequestInit): Promise<unknown> => {
    if (init?.method === 'PUT') { writes.push(JSON.parse(String(init.body))); return { ...config, revision: config.revision + 1 }; }
    if (path === '/api/v1/shops') return { items: [shop] };
    if (path === '/api/v1/shop-login-configs') return { items: config.revision ? [{ ...config, originType: shop.originType }] : [] };
    if (path.endsWith('/login-config')) return config;
    return extra?.(path) ?? { items: [] };
  });
  return { request, writes };
}

async function openLogin(request: ReturnType<typeof loginRequest>['request'], configured = false) {
  render(<ShopBindings request={request as never} />);
  fireEvent.click(await screen.findByRole('button', { name: configured ? '编辑登录配置' : '配置登录' }));
  const dialog = await screen.findByRole('dialog');
  await within(dialog).findByLabelText('登录方式');
  expect(within(dialog).getByText('登录配置：测试店')).toBeInTheDocument();
  return dialog;
}

async function selectMethod(dialog: HTMLElement, label: string) {
  fireEvent.mouseDown(within(dialog).getByLabelText('登录方式'));
  fireEvent.click(await screen.findByText(label, { selector: '.ant-select-item-option-content' }));
}

it('uses one bulk summary request, lists unbound shops, searches and filters platforms', async () => {
  const request = vi.fn(async (path: string) => {
    if (path === '/api/v1/shops') return { items: [shop, { originType: '010', shopName: '京东药店', platform: 'jd', platformName: '京东' }] };
    if (path === '/api/v1/shop-login-configs') return { items: [{ originType: '003', loginMethod: 'PASSWORD', revision: 2, hasPassword: true }] };
    return { items: [] };
  });
  render(<ShopBindings request={request as never} />);
  expect(await screen.findByText('已配置')).toBeInTheDocument();
  expect(screen.getByText('未配置')).toBeInTheDocument();
  expect(screen.getAllByText('未绑定')).toHaveLength(2);
  expect(request).toHaveBeenCalledTimes(3);
  expect(request.mock.calls.some(([path]) => path.endsWith('/login-config'))).toBe(false);
  fireEvent.change(screen.getByRole('textbox', { name: '搜索店铺' }), { target: { value: '003' } });
  expect(screen.getByText('测试店')).toBeInTheDocument();
  expect(screen.queryByText('京东药店')).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole('textbox', { name: '搜索店铺' }), { target: { value: '' } });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选平台' }));
  fireEvent.click(await screen.findByText('京东', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByText('京东药店')).toBeInTheDocument();
  expect(screen.queryByText('测试店')).not.toBeInTheDocument();
});

it('filters configured shops and sorts them first while preserving source order within each group', async () => {
  const request = vi.fn(async (path: string) => {
    if (path === '/api/v1/shops') return { items: [
      { originType: 'u1', shopName: '未配置甲', platform: 'jd' },
      { originType: 'c1', shopName: '已配置甲', platform: 'tmall' },
      { originType: 'u2', shopName: '未配置乙', platform: 'jd' },
      { originType: 'c2', shopName: '已配置乙', platform: 'tmall' },
    ] };
    if (path === '/api/v1/shop-login-configs') return { items: [
      { originType: 'c1', loginMethod: 'PASSWORD', revision: 1, hasPassword: true },
      { originType: 'c2', loginMethod: 'MANUAL', revision: 1, hasPassword: false },
    ] };
    return { items: [] };
  });
  render(<ShopBindings request={request as never} />);
  await screen.findByText('已配置甲');
  const rowNames = () => Array.from(document.querySelectorAll('tbody tr.ant-table-row-level-0'))
    .map(row => row.textContent ?? '')
    .map(text => ['已配置甲', '已配置乙', '未配置甲', '未配置乙'].find(name => text.includes(name)));
  expect(rowNames()).toEqual(['已配置甲', '已配置乙', '未配置甲', '未配置乙']);

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选配置状态' }));
  fireEvent.click(await screen.findByText('已配置', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByText('已配置甲')).toBeInTheDocument();
  expect(screen.getByText('已配置乙')).toBeInTheDocument();
  expect(screen.queryByText('未配置甲')).not.toBeInTheDocument();
  expect(screen.queryByText('未配置乙')).not.toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选配置状态' }));
  fireEvent.click(await screen.findByText('未配置', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByText('未配置甲')).toBeInTheDocument();
  expect(screen.getByText('未配置乙')).toBeInTheDocument();
  expect(screen.queryByText('已配置甲')).not.toBeInTheDocument();
  expect(screen.queryByText('已配置乙')).not.toBeInTheDocument();
});

it('shows only manual instructions and refreshes the summary after save', async () => {
  let saved = false;
  const request = vi.fn(async (path: string, init?: RequestInit) => {
    if (init?.method === 'PUT') { saved = true; return { revision: 1 }; }
    if (path === '/api/v1/shops') return { items: [shop] };
    if (path === '/api/v1/shop-login-configs') return { items: saved ? [{ originType: '003', loginMethod: 'MANUAL', revision: 1, hasPassword: false }] : [] };
    if (path.endsWith('/login-config')) return { revision: 0, loginMethod: 'MANUAL', hasPassword: false };
    return { items: [] };
  });
  const dialog = await openLogin(request);
  expect(within(dialog).queryByLabelText('登录账号')).not.toBeInTheDocument();
  expect(within(dialog).queryByLabelText('登录手机号')).not.toBeInTheDocument();
  expect(within(dialog).queryByLabelText('登录密码')).not.toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  expect(await screen.findByText('已配置')).toBeInTheDocument();
  expect(await screen.findByText('登录配置已保存')).toBeInTheDocument();
  const write = request.mock.calls.find(([, init]) => init?.method === 'PUT');
  expect(JSON.parse(String(write?.[1]?.body))).toEqual({ loginMethod: 'MANUAL', expectedRevision: 0 });
  expect(request.mock.calls.some(([path]) => path === '/api/v1/otp/queues')).toBe(false);
});

it('requires a new password only when none exists and submits only active fields', async () => {
  const { request, writes } = loginRequest();
  const dialog = await openLogin(request);
  await selectMethod(dialog, '账号密码');
  await within(dialog).findByLabelText('登录密码');
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  expect(await within(dialog).findByText('请填写密码')).toBeInTheDocument();
  expect(writes).toHaveLength(0);
  fireEvent.change(within(dialog).getByLabelText('登录账号'), { target: { value: ' user ' } });
  fireEvent.change(within(dialog).getByLabelText('登录密码'), { target: { value: 'test-secret' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toEqual({ loginMethod: 'PASSWORD', loginAccount: 'user', loginPhone: '', password: 'test-secret', expectedRevision: 0 });
});

it('replaces an existing password only after explicit editing and keeps it when cancelled', async () => {
  const { request, writes } = loginRequest({ revision: 3, loginMethod: 'PASSWORD', hasPassword: true, loginAccount: 'user' });
  const dialog = await openLogin(request, true);
  fireEvent.click(within(dialog).getByRole('button', { name: '修改密码' }));
  fireEvent.change(within(dialog).getByLabelText('新密码'), { target: { value: 'discard-this' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '取消修改密码' }));
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toEqual({ loginMethod: 'PASSWORD', loginAccount: 'user', loginPhone: '', expectedRevision: 3 });
});



it('blocks saving after a read failure, then supports retry', async () => {
  let available = false;
  const { request } = loginRequest();
  const wrapped = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/login-config') && !available) throw new Error('REQUEST_FAILED');
    return request(path, init);
  });
  render(<ShopBindings request={wrapped as never} />);
  fireEvent.click(await screen.findByRole('button', { name: '配置登录' }));
  const dialog = await screen.findByRole('dialog');
  expect(await within(dialog).findByRole('button', { name: '重试读取' })).toBeEnabled();
  expect(within(dialog).getByRole('button', { name: '保 存' })).toBeDisabled();
  available = true;
  fireEvent.click(within(dialog).getByRole('button', { name: '重试读取' }));
  expect(await within(dialog).findByLabelText('登录方式')).toBeEnabled();
  expect(within(dialog).getByRole('button', { name: '保 存' })).toBeEnabled();
});

it('keeps summary failures distinct from unconfigured shops', async () => {
  const request = vi.fn(async (path: string) => {
    if (path === '/api/v1/shop-login-configs') throw new Error('REQUEST_FAILED');
    return { items: path === '/api/v1/shops' ? [shop] : [] };
  });
  render(<ShopBindings request={request as never} />);
  expect(await screen.findByText('登录配置状态加载失败，请稍后重试')).toBeInTheDocument();
  expect(screen.getByText('状态未知')).toBeInTheDocument();
  expect(screen.queryByText('未配置')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '登录配置' })).toBeEnabled();
});



it('prevents duplicate saves while a request is pending', async () => {
  const { request } = loginRequest();
  let finish: (value: unknown) => void = () => {};
  let writes = 0;
  const wrapped = vi.fn(async (path: string, init?: RequestInit) => {
    if (init?.method === 'PUT') { writes++; return new Promise(resolve => { finish = resolve; }); }
    return request(path, init);
  });
  const dialog = await openLogin(wrapped);
  const save = within(dialog).getByRole('button', { name: '保 存' });
  fireEvent.click(save);
  fireEvent.click(save);
  await waitFor(() => expect(writes).toBe(1));
  expect(within(dialog).getByRole('button', { name: '取 消' })).toBeDisabled();
  await act(async () => { finish({ revision: 1 }); });
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
});



it('reports revision conflicts without closing the form', async () => {
  const { request } = loginRequest();
  const wrapped = vi.fn(async (path: string, init?: RequestInit) => {
    if (init?.method === 'PUT') throw new Error('LOGIN_CONFIG_REVISION_CHANGED');
    return request(path, init);
  });
  const dialog = await openLogin(wrapped);
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  expect(await within(dialog).findByText('配置已更新，请关闭后重新打开')).toBeInTheDocument();
  expect(within(dialog).getByRole('button', { name: '保 存' })).toBeEnabled();
});

it('offers only manual and password login without loading OTP channels', async () => {
  const { request } = loginRequest();
  const dialog = await openLogin(request);
  fireEvent.mouseDown(within(dialog).getByLabelText('登录方式'));
  expect(await screen.findByText('账号密码', { selector: '.ant-select-item-option-content' })).toBeInTheDocument();
  expect(screen.queryByText('短信验证码', { selector: '.ant-select-item-option-content' })).not.toBeInTheDocument();
  expect(request.mock.calls.some(([path]) => path.startsWith('/api/v1/otp/'))).toBe(false);
});

it.each([' 13800138000 ', ''])('saves the optional display phone %s without binding a channel', async phone => {
  const { request, writes } = loginRequest({ revision: 3, loginMethod: 'PASSWORD', hasPassword: true, loginAccount: 'user', loginPhone: '13900139000' });
  const dialog = await openLogin(request, true);
  const input = within(dialog).getByLabelText('手机号');
  expect(input).toHaveValue('13900139000');
  expect(input).not.toBeRequired();
  expect(within(dialog).getByText('选填，仅供查看，绑定关系以第三方平台为准')).toBeInTheDocument();
  expect(within(dialog).queryByLabelText('短信通道')).not.toBeInTheDocument();
  fireEvent.change(input, { target: { value: phone } });
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toEqual({ expectedRevision: 3, loginMethod: 'PASSWORD', loginAccount: 'user', loginPhone: phone.trim() });
  expect(request.mock.calls.some(([path]) => path.startsWith('/api/v1/otp/'))).toBe(false);
});

it('requires an explicit choice for historical SMS rather than silently changing it', async () => {
  const { request, writes } = loginRequest({ revision: 1, loginMethod: 'SMS', hasPassword: false, loginPhone: '13800138000', otpChannelId: 'old-channel' });
  const dialog = await openLogin(request, true);
  expect(within(dialog).getByText('原短信验证码方式已下线，请选择人工登录或账号密码后保存。')).toBeInTheDocument();
  expect(screen.getByText('历史配置（需调整）')).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  expect(await within(dialog).findByText('请选择登录方式')).toBeInTheDocument();
  expect(writes).toHaveLength(0);
  await selectMethod(dialog, '人工登录');
  fireEvent.click(within(dialog).getByRole('button', { name: '保 存' }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toEqual({ expectedRevision: 1, loginMethod: 'MANUAL' });
  expect(request.mock.calls.some(([path]) => path.startsWith('/api/v1/otp/'))).toBe(false);
});
