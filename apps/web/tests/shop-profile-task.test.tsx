import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { TaskPlanModal } from '../src/TaskPlanModal';
import { ShopRoutingSettings, ShopBindings } from '../src/ShopRoutingSettings';

afterEach(cleanup);

it.each(['LEGACY', 'LOAD_BALANCED', 'FIXED_AGENT', 'SHOP_AFFINITY'])(
  'applies optional login field visibility for %s', async (policy) => {
    const login = { type: 'string', 'x-task-visible': true, 'x-task-hidden-when': ['SHOP_AFFINITY'] };
    const parameterSchema = { type: 'object', required: ['product'], properties: {
      product: { ...login, title: '商品名称' },
      phone: { ...login, title: '登录手机号' },
      password: { ...login, title: '登录密码', format: 'password' },
    }};
    const request = async (path: string) => {
      if (path.endsWith('/versions')) return { items: [{ id: 'v1', version: '1', status: 'PUBLISHED', parameterSchema }] };
      if (path.endsWith('/routing')) return { policy, config: { platform: 'ks', browserType: 'sincerely' } };
      return { items: [] };
    };
    render(<TaskPlanModal open initialProcessId="p1" agents={[]} request={request as never}
      processes={[{ id: 'p1', code: 'ks', name: '快手', enabled: true, routingPolicy: policy }]}
      onCancel={vi.fn()} onCreated={vi.fn()} />);
    if (policy === 'SHOP_AFFINITY') {
      await screen.findByLabelText('店铺');
      expect(screen.queryByLabelText('登录手机号')).not.toBeInTheDocument();
      expect(screen.queryByLabelText('登录密码')).not.toBeInTheDocument();
    } else {
      expect(await screen.findByLabelText('登录密码')).toHaveAttribute('type', 'password');
      expect(screen.getByLabelText('登录手机号')).toBeInTheDocument();
    }
    expect(screen.getByLabelText('商品名称')).toBeInTheDocument();
  });

it('selects originType for affinity without requiring a manually chosen Agent', async () => {
  const writes: unknown[] = [];
  const request = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/versions')) return { items: [{ id: 'v1', version: '1.0', status: 'PUBLISHED', parameterSchema: { type: 'object' } }] };
    if (path.includes('/shops')) return { items: [{ originType: '003', shopName: '测试店', platform: 'tmall' }] };
    if (path.endsWith('/routing')) return { policy: 'SHOP_AFFINITY', config: { platform: 'tmall', browserType: 'chrome' }, revision: 1 };
    if (init?.method === 'POST') { writes.push(JSON.parse(String(init.body))); return { id: 'plan' }; }
    return { items: [] };
  });
  render(<TaskPlanModal open initialProcessId="p1" processes={[{ id: 'p1', code: 'tmall', name: '天猫', enabled: true, routingPolicy: 'SHOP_AFFINITY' }]} agents={[]} request={request as never} onCancel={() => {}} onCreated={() => {}} />);
  fireEvent.mouseDown(await screen.findByLabelText('店铺'));
  fireEvent.click(await screen.findByText('测试店（003）'));
  fireEvent.click(screen.getByRole('button', { name: '创 建' }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({ originType: '003', browser: { type: 'chrome' } });
  expect(screen.queryByLabelText('执行 Agent')).not.toBeInTheDocument();
});

it('saves process routing through its revision instead of changing existing plans',async()=>{
  const writes:unknown[]=[];
  const request=vi.fn(async(_path:string,init?:RequestInit)=>{
    if(init?.method==='PATCH'){writes.push(JSON.parse(String(init.body)));return {policy:'LOAD_BALANCED',config:{},revision:3};}
    return {policy:'LOAD_BALANCED',config:{},revision:2};
  });
  const saved=vi.fn();
  render(<ShopRoutingSettings processId="p1" request={request as never} onSaved={saved}/>);
  const button=await screen.findByRole('button',{name:'保存策略'});
  await waitFor(()=>expect(button).not.toBeDisabled());
  fireEvent.click(button);
  await waitFor(()=>expect(saved).toHaveBeenCalledOnce());
  expect(writes).toEqual([{policy:'LOAD_BALANCED',config:{},expectedRevision:2}]);
});

it('shows password replacement without exposing the configured password',async()=>{
  const request=vi.fn(async(path:string)=>{
    if(path==='/api/v1/shops')return {items:[{originType:'003',shopName:'测试店',platform:'tmall'}]};
    if(path.endsWith('/login-config'))return {revision:1,loginMethod:'PASSWORD',loginAccount:'test-account',hasPassword:true};
    if(path.includes('/shop-agent-bindings'))return {items:[{id:'b1',originType:'003',agentId:'a1',status:'ACTIVE',revision:1,profileId:'profile',browserType:'chrome'}]};
    return {items:[]};
  });
  render(<ShopBindings request={request as never}/>);
  fireEvent.click(await screen.findByRole('button',{name:'配置登录'}));
  expect(await screen.findByText('密码已设置')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'修改密码'}));
  expect(await screen.findByLabelText('新密码')).toHaveValue('');
  await waitFor(()=>expect(screen.getByLabelText('登录账号')).toHaveValue('test-account'));
  expect(screen.getByText('保存的是登录资料，不代表已完成网站登录。')).toBeInTheDocument();
});
