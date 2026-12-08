import { useEffect, useState } from 'react';
import { Alert, Button, Card, Form, Input, Select, Table, Typography, Modal } from 'antd';

type Request = <T>(path: string, init?: RequestInit) => Promise<T>;
type Routing = {policy: string; config: {platform?: string; browserType?: string}; revision: number};
export function ShopRoutingSettings({processId, request, onSaved}: {processId: string; request: Request; onSaved: () => void}) {
  const [form] = Form.useForm();
  const [config, setConfig] = useState<Routing>();
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const policy = Form.useWatch('policy', form);
  useEffect(() => {
    let active = true;
    request<Routing>(`/api/v1/processes/${processId}/routing`).then((r) => {
      if (active) {setConfig(r); form.setFieldsValue({policy:r.policy,...r.config});}
    }).catch(() => {if(active)setError('路由配置加载失败');});
    return () => {active=false;};
  }, [processId]);
  const save = async () => {
    if (!config) return;
    const values = await form.validateFields(); setSaving(true); setError('');
    try {
      const result = await request<Routing>(`/api/v1/processes/${processId}/routing`, {method:'PATCH',body:JSON.stringify({
        policy:values.policy, expectedRevision:config.revision,
        config:values.policy === 'SHOP_AFFINITY' ? {platform:values.platform.trim(),browserType:values.browserType} : {},
      })});
      setConfig(result); onSaved();
    } catch (e) {
      const code=e instanceof Error?e.message:'';
      setError(({ROUTING_REVISION_CHANGED:'配置已被修改，请关闭后重新打开',SHOP_PROFILE_NOT_SUPPORTED:'当前流程版本未声明支持该平台的共享Profile',USERNAME_REQUIRED:'请填写操作用户名'} as Record<string,string>)[code]??'路由配置保存失败');
    } finally {setSaving(false);}
  };
  return <Card size="small" title="任务分配策略" style={{marginTop:16}}>
    {error&&<Alert type="error" title={error} />}
    <Typography.Paragraph type="secondary">策略修改仅影响新计划。店铺固定分配会复用机器和登录目录；已有绑定需要通过迁移调整。</Typography.Paragraph>
    <Form form={form} layout="inline">
      <Form.Item name="policy" label="分配策略" rules={[{required:true}]}><Select style={{width:180}} options={[
        {value:'LEGACY',label:'保持原有行为'},{value:'LOAD_BALANCED',label:'按负载分配'},{value:'FIXED_AGENT',label:'手动指定机器'},{value:'SHOP_AFFINITY',label:'店铺固定分配'},
      ]}/></Form.Item>
      {policy==='SHOP_AFFINITY'&&<><Form.Item name="platform" label="平台编码" rules={[{required:true,message:'请填写平台编码'}]}><Input placeholder="tmall / jd / ks" /></Form.Item>
        <Form.Item name="browserType" label="共享浏览器" rules={[{required:true}]}><Select style={{width:140}} options={[{value:'chrome',label:'Chrome'},{value:'sincerely',label:'Sincerely'}]}/></Form.Item></>}
      <Button loading={saving} disabled={!config} onClick={() => void save()}>保存策略</Button>
    </Form>
  </Card>;
}

export function ShopBindings({request}: {request:Request}) {
  const [items,setItems]=useState<Record<string,unknown>[]>([]);
  const [error,setError]=useState('');
  const [loginOrigin,setLoginOrigin]=useState<string>();
  const [migration,setMigration]=useState<Record<string,unknown>>();
  const [shops,setShops]=useState<{originType:string;shopName:string}[]>([]);
  useEffect(()=>{request<{items:{originType:string;shopName:string}[]}>('/api/v1/shops').then(r=>setShops(r.items)).catch(()=>{});},[]);
  const load=()=>request<{items:Record<string,unknown>[]}>('/api/v1/shop-agent-bindings').then(r=>{setItems(r.items);setError('');}).catch(()=>setError('店铺绑定加载失败'));
  useEffect(()=>{void load();},[]);
  return <Card size="small" title="店铺机器与共享Profile" extra={<Button onClick={()=>void load()}>刷新绑定</Button>} style={{marginTop:16}}>
    {error&&<Alert type="error" title={error}/>}
    <Select placeholder="选择店铺维护登录配置" style={{width:300,marginBottom:16}} value={loginOrigin} onChange={setLoginOrigin} options={shops.map(s=>({value:s.originType,label:`${s.shopName}（${s.originType}）`}))}/>
    <Table rowKey="id" dataSource={items} columns={[
      {title:'店铺标识',dataIndex:'originType'},{title:'Agent',dataIndex:'agentName',render:(v,r)=>String(v??r.agentId)},
      {title:'机器状态',dataIndex:'agentStatus',render:(v)=>({ONLINE:'在线',OFFLINE:'离线，等待原机器',REVOKED:'已撤销，需迁移',MISSING:'机器不存在'} as Record<string,string>)[String(v)]??String(v??'-')},
      {title:'绑定状态',dataIndex:'status'},{title:'代次',dataIndex:'revision'},
      {title:'Profile',dataIndex:'profileId'},{title:'浏览器',dataIndex:'browserType'},
      {title:'登录配置',render:(_,r)=><Button onClick={()=>setLoginOrigin(String(r.originType))}>维护登录</Button>},
      {title:'迁移',render:(_,r)=><Button onClick={()=>setMigration(r)}>迁移机器</Button>},
    ]}/>
    {loginOrigin&&<LoginSettings origin={loginOrigin} request={request} onClose={()=>setLoginOrigin(undefined)}/>}
    {migration&&<MigrationSettings binding={migration} request={request} onClose={()=>{setMigration(undefined);void load();}}/>}
  </Card>;
}

function MigrationSettings({binding,request,onClose}:{binding:Record<string,unknown>;request:Request;onClose:()=>void}) {
  const [agents,setAgents]=useState<{id:string;name:string;status:string}[]>([]);const [target,setTarget]=useState<string>();
  const [migrationId,setMigrationId]=useState<string>(String(binding.migrationId??''));const [error,setError]=useState('');const [busy,setBusy]=useState(false);
  const [confirm,setConfirm]=useState(false);
  useEffect(()=>{request<{items:{id:string;name:string;status:string}[]}>('/api/v1/agents').then(r=>setAgents(r.items)).catch(()=>setError('机器列表加载失败'));},[]);
  const perform=async(action:string)=>{setBusy(true);setError('');try{
    const body=action==='migrations'?{targetAgentId:target,expectedRevision:binding.revision,requestId:crypto.randomUUID()}:
      {migrationId,expectedRevision:binding.revision,oldEnvironmentStopped:confirm,targetLoginVerified:confirm};
    const result=await request<{migrationId:string}>(`/api/v1/shop-agent-bindings/${binding.id}/${action}`,{method:'POST',body:JSON.stringify(body)});
    if(action==='migrations')setMigrationId(result.migrationId);else onClose();
  }catch(e){const code=e instanceof Error?e.message:'';setError(({SHOP_BINDING_ACTIVE_EXECUTIONS:'仍有待运行/运行任务，请取消或等待完成后再提交',SHOP_BINDING_REVISION_CHANGED:'绑定已改变，请关闭并重新打开',SHOP_MIGRATION_CONFIRMATION_REQUIRED:'请确认旧机停止及目标登录环境'} as Record<string,string>)[code]??'迁移操作失败');}finally{setBusy(false);}};
  return <Modal title={`迁移店铺：${binding.originType}`} open onCancel={onClose} footer={null}>
    {error&&<Alert type="error" title={error}/>}
    <Typography.Paragraph>开始后暂停该店新任务，待现有任务排空，并人工确认旧环境停止。新机器需要重新核对登录；历史执行保留。</Typography.Paragraph>
    {!migrationId?<><Select style={{width:'100%'}} value={target} onChange={setTarget} placeholder="选择目标机器" options={agents.filter(a=>a.id!==binding.agentId&&a.status!=='REVOKED').map(a=>({value:a.id,label:a.name}))}/><Button loading={busy} disabled={!target} onClick={()=>void perform('migrations')}>开始迁移</Button></>:
      <><Select style={{width:'100%',marginBottom:16}} value={confirm} onChange={setConfirm} options={[{value:false,label:'尚未完成环境确认'},{value:true,label:'已确认旧环境停止、目标环境登录核验完成'}]}/>
      <Button loading={busy} disabled={!confirm} onClick={()=>void perform('migration-completions')}>确认完成迁移</Button><Button disabled={busy} onClick={()=>void perform('migration-cancellations')}>取消迁移</Button></>}
  </Modal>;
}

function LoginSettings({origin,request,onClose}:{origin:string;request:Request;onClose:()=>void}) {
  const [form]=Form.useForm(); const [revision,setRevision]=useState(0); const [error,setError]=useState('');const [busy,setBusy]=useState(false);
  useEffect(()=>{let active=true;request<Record<string,unknown>>(`/api/v1/shops/${encodeURIComponent(origin)}/login-config`).then(r=>{if(active){setRevision(Number(r.revision));form.setFieldsValue(r);}}).catch(()=>{if(active)setError('登录配置读取失败');});return()=>{active=false;};},[origin]);
  const save=async()=>{const v=await form.validateFields();setBusy(true);setError('');try{
    const body={...v,expectedRevision:revision}; if(!body.password)delete body.password;
    await request(`/api/v1/shops/${encodeURIComponent(origin)}/login-config`,{method:'PUT',body:JSON.stringify(body)});onClose();
  }catch(e){const code=e instanceof Error?e.message:'';setError(({SHOP_CREDENTIAL_KEY_REQUIRED:'服务端尚未配置密码加密密钥，请先配置Nacos',SHOP_BINDING_ACTIVE_EXECUTIONS:'店铺有待运行或运行中的任务，请先排空',LOGIN_CONFIG_REVISION_CHANGED:'配置已更新，请关闭后重新打开'} as Record<string,string>)[code]??'登录配置保存失败');}finally{setBusy(false);}};
  return <Modal title={`店铺登录配置：${origin}`} open onCancel={onClose} onOk={()=>void save()} okText="保存" cancelText="取消" confirmLoading={busy}>
    {error&&<Alert type="error" title={error}/>}
    <Typography.Paragraph type="secondary">密码仅可替换，不回显；留空保持原密码。修改前请排空店铺任务。</Typography.Paragraph>
    <Form form={form} layout="vertical" initialValues={{loginMethod:'MANUAL'}}>
      <Form.Item name="loginMethod" label="登录方式" rules={[{required:true}]}><Select options={[{value:'MANUAL',label:'人工登录'},{value:'PASSWORD',label:'账号密码'},{value:'SMS',label:'短信验证码'}]}/></Form.Item>
      <Form.Item name="loginAccount" label="登录账号"><Input autoComplete="off"/></Form.Item>
      <Form.Item name="password" label="替换密码"><Input.Password autoComplete="new-password"/></Form.Item>
      <Form.Item name="loginPhone" label="登录手机号"><Input/></Form.Item>
      <Form.Item name="otpChannelId" label="短信通道 ID"><Input/></Form.Item>
    </Form>
  </Modal>;
}
