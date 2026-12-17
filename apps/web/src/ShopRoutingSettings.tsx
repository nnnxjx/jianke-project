import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Form, Input, Select, Space, Table, Typography, Modal, message, Tag, Descriptions, Spin } from 'antd';
import { mapOtpError } from './errorMessages';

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

type Shop = {originType:string; shopName:string; platform:string; platformName?:string};
type LoginSummary = {originType:string; loginMethod:string; revision:number; hasPassword:boolean};
const loginMethodLabels: Record<string,string> = {MANUAL:'人工登录', PASSWORD:'账号密码'};

export function ShopBindings({request, refreshKey = 0}: {request:Request; refreshKey?:number}) {
  const [items,setItems]=useState<Record<string,unknown>[]>([]);
  const [summaries,setSummaries]=useState<LoginSummary[]>([]);
  const [bindingError,setBindingError]=useState('');
  const [summaryError,setSummaryError]=useState('');
  const [shopError,setShopError]=useState('');
  const [shopsLoading,setShopsLoading]=useState(true);
  const [summaryLoading,setSummaryLoading]=useState(true);
  const [refresh,setRefresh]=useState(0);
  const [toast,contextHolder]=message.useMessage();
  const [loginShop,setLoginShop]=useState<Shop>();
  const [migration,setMigration]=useState<Record<string,unknown>>();
  const [shops,setShops]=useState<Shop[]>([]);
  const [keyword,setKeyword]=useState('');
  const [platform,setPlatform]=useState<string>();
  const [configurationStatus,setConfigurationStatus]=useState<'ALL'|'CONFIGURED'|'UNCONFIGURED'>('ALL');
  const reload=()=>setRefresh(value=>value+1);
  useEffect(()=>{
    let active=true;
    setShopsLoading(true); setSummaryLoading(true); setShopError(''); setBindingError(''); setSummaryError('');
    void request<{items:Shop[]}>('/api/v1/shops').then(result=>{
      if(!Array.isArray(result.items))throw new Error('REQUEST_FAILED');
      if(active)setShops(result.items);
    }).catch(error=>{
      if(!active)return;
      const text=mapOtpError(error instanceof Error?error.message:undefined,'店铺目录加载失败，请稍后重试');
      setShops([]); setShopError(text); toast.error(text);
    }).finally(()=>{if(active)setShopsLoading(false);});
    void request<{items:LoginSummary[]}>('/api/v1/shop-login-configs').then(result=>{
      if(!Array.isArray(result.items))throw new Error('REQUEST_FAILED');
      if(active)setSummaries(result.items);
    }).catch(()=>{
      if(!active)return;
      setSummaries([]); setSummaryError('登录配置状态加载失败，请稍后重试');
      toast.error('登录配置状态加载失败，请稍后重试');
    }).finally(()=>{if(active)setSummaryLoading(false);});
    void request<{items:Record<string,unknown>[]}>('/api/v1/shop-agent-bindings').then(result=>{
      if(!Array.isArray(result.items))throw new Error('REQUEST_FAILED');
      if(active)setItems(result.items);
    }).catch(()=>{
      if(!active)return;
      setItems([]); setBindingError('店铺绑定加载失败，请稍后重试'); toast.error('店铺绑定加载失败，请稍后重试');
    });
    return()=>{active=false;};
  },[request,refreshKey,refresh,toast]);
  const summaryByShop=new Map(summaries.map(item=>[item.originType,item]));
  const bindingByShop=new Map(items.map(item=>[String(item.originType),item]));
  const platforms=Array.from(new Map(shops.map(shop=>[shop.platform,shop.platformName||shop.platform])).entries());
  const query=keyword.trim().toLocaleLowerCase();
  const filtered=shops.map((shop,index)=>({shop,index})).filter(({shop})=>
    (!platform||shop.platform===platform)
    &&(!query||`${shop.shopName} ${shop.originType}`.toLocaleLowerCase().includes(query))
    &&(summaryLoading||summaryError||configurationStatus==='ALL'
      ||(configurationStatus==='CONFIGURED'?summaryByShop.has(shop.originType):!summaryByShop.has(shop.originType)))
  ).sort((left,right)=>{
    if(summaryLoading||summaryError)return left.index-right.index;
    const leftConfigured=summaryByShop.has(left.shop.originType);
    const rightConfigured=summaryByShop.has(right.shop.originType);
    return Number(rightConfigured)-Number(leftConfigured)||left.index-right.index;
  }).map(({shop})=>shop);
  return <>{contextHolder}<Card size="small" title="店铺列表">
    <Space orientation="vertical" size={16} style={{display:'flex'}}>
      <Typography.Text type="secondary">维护店铺登录资料，无需先绑定机器人。已配置仅表示资料已保存，不代表网站已登录。</Typography.Text>
      <Space wrap>
        <Input aria-label="搜索店铺" placeholder="搜索店铺名称或标识" allowClear value={keyword} onChange={event=>setKeyword(event.target.value)} style={{width:260}}/>
        <Select aria-label="筛选平台" placeholder="全部平台" allowClear value={platform} onChange={setPlatform} style={{width:180}}
          options={platforms.map(([value,label])=>({value,label}))}/>
        <Select aria-label="筛选配置状态" value={configurationStatus} onChange={setConfigurationStatus}
          disabled={summaryLoading||Boolean(summaryError)} style={{width:160}}
          options={[{value:'ALL',label:'全部配置状态'},{value:'CONFIGURED',label:'已配置'},{value:'UNCONFIGURED',label:'未配置'}]}/>
      </Space>
      {shopError&&<Alert type="error" showIcon title={shopError} action={<Button onClick={reload}>重试店铺加载</Button>}/>}
      {summaryError&&<Alert type="error" showIcon title={summaryError} action={<Button onClick={reload}>重试配置状态</Button>}/>}
      {bindingError&&<Alert type="error" showIcon title={bindingError} action={<Button onClick={reload}>重试绑定加载</Button>}/>}
      {shopsLoading&&<Typography.Text type="secondary">正在加载店铺目录</Typography.Text>}
      <Table rowKey="originType" loading={shopsLoading} dataSource={filtered} scroll={{x:900}} pagination={{defaultPageSize:10,showSizeChanger:true}}
        expandable={{rowExpandable:shop=>bindingByShop.has(shop.originType),expandedRowRender:shop=>{
          const binding=bindingByShop.get(shop.originType)!;
          return <Descriptions size="small" items={[
            {key:'status',label:'机器状态',children:({ONLINE:'在线',OFFLINE:'离线，等待原机器',REVOKED:'已撤销，需迁移',MISSING:'机器不存在'} as Record<string,string>)[String(binding.agentStatus)]??'未知'},
            {key:'binding',label:'绑定状态',children:binding.status==='MIGRATING'?'迁移中':'正常'},
            {key:'browser',label:'浏览器',children:String(binding.browserType??'—')},
            {key:'profile',label:'Profile',children:String(binding.profileId??'—')},
            {key:'revision',label:'代次',children:String(binding.revision??'—')},
          ]}/>;
        }}}
        locale={{emptyText:shopError?'店铺目录加载失败，请重试':shops.length===0?'上游目录暂无店铺':'没有符合条件的店铺'}} columns={[
          {title:'店铺名称',dataIndex:'shopName',render:(name:string,shop:Shop)=><><Typography.Text>{name}</Typography.Text><br/><Typography.Text type="secondary">{shop.originType}</Typography.Text></>},
          {title:'平台',dataIndex:'platform',render:(value:string,shop:Shop)=>shop.platformName||value},
          {title:'登录方式',render:(_,shop:Shop)=>summaryLoading?'加载中':summaryError?'—':(summaryByShop.get(shop.originType)?.loginMethod==='SMS'?'历史配置（需调整）':loginMethodLabels[summaryByShop.get(shop.originType)?.loginMethod??'']??'—')},
          {title:'配置状态',render:(_,shop:Shop)=><Tag color={summaryByShop.has(shop.originType)&&!summaryError?'green':'default'}>{summaryLoading?'加载中':summaryError?'状态未知':summaryByShop.has(shop.originType)?'已配置':'未配置'}</Tag>},
          {title:'机器人',render:(_,shop:Shop)=>{const binding=bindingByShop.get(shop.originType);return bindingError?'状态未知':binding?String(binding.agentName??binding.agentId):'未绑定';}},
          {title:'操作',render:(_,shop:Shop)=>{const binding=bindingByShop.get(shop.originType);return <Space>
            <Button type="link" onClick={()=>setLoginShop(shop)}>{summaryLoading||summaryError?'登录配置':summaryByShop.has(shop.originType)?'编辑登录配置':'配置登录'}</Button>
            {binding&&<Button type="link" onClick={()=>setMigration(binding)}>迁移机器</Button>}
          </Space>;}},
        ]}/>
      {loginShop&&<LoginSettings key={loginShop.originType} shop={loginShop} request={request} onClose={()=>setLoginShop(undefined)} onSaved={()=>{setLoginShop(undefined);reload();toast.success('登录配置已保存');}}/>}
      {migration&&<MigrationSettings binding={migration} request={request} onClose={()=>{setMigration(undefined);reload();}}/>}
    </Space>
  </Card></>;
}

function migrationRequestId() {
  // getRandomValues is available on intranet HTTP pages as well as HTTPS.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

function MigrationSettings({binding,request,onClose}:{binding:Record<string,unknown>;request:Request;onClose:()=>void}) {
  const [agents,setAgents]=useState<{id:string;name:string;status:string}[]>([]);const [target,setTarget]=useState<string>();
  const [migrationId,setMigrationId]=useState<string>(String(binding.migrationId??''));const [error,setError]=useState('');const [busy,setBusy]=useState(false);
  const [confirm,setConfirm]=useState(false);
  useEffect(()=>{request<{items:{id:string;name:string;status:string}[]}>('/api/v1/agents').then(r=>setAgents(r.items)).catch(()=>setError('机器列表加载失败'));},[]);
  const perform=async(action:string)=>{setBusy(true);setError('');try{
    const body=action==='migrations'?{targetAgentId:target,expectedRevision:binding.revision,requestId:migrationRequestId()}:
      {migrationId,expectedRevision:binding.revision,oldEnvironmentStopped:confirm,targetLoginVerified:confirm};
    const result=await request<{migrationId:string}>(`/api/v1/shop-agent-bindings/${binding.id}/${action}`,{method:'POST',body:JSON.stringify(body)});
    if(action==='migrations')setMigrationId(result.migrationId);else onClose();
  }catch(e){
    const code=e instanceof Error?e.message:'';
    setError(({
      AGENT_NOT_FOUND:'目标机器不可用，请重新选择',
      SHOP_BINDING_ACTIVE_EXECUTIONS:'仍有待运行/运行任务，请取消或等待完成后再提交',
      SHOP_BINDING_REVISION_CHANGED:'绑定已改变，请关闭并重新打开',
      SHOP_MIGRATION_CONFIRMATION_REQUIRED:'请确认旧机停止及目标登录环境',
    } as Record<string,string>)[code]??'迁移操作失败');
  }finally{setBusy(false);}};
  return <Modal title={`迁移店铺：${binding.originType}`} open onCancel={onClose} footer={null}>
    {error&&<Alert type="error" title={error}/>}
    <Typography.Paragraph>开始后暂停该店新任务，待现有任务排空，并人工确认旧环境停止。新机器需要重新核对登录；历史执行保留。</Typography.Paragraph>
    {!migrationId?<><Select style={{width:'100%'}} value={target} onChange={setTarget} placeholder="选择目标机器" options={agents.filter(a=>a.id!==binding.agentId&&a.status!=='REVOKED').map(a=>({value:a.id,label:a.name}))}/><Button loading={busy} disabled={!target} onClick={()=>void perform('migrations')}>开始迁移</Button></>:
      <><Select style={{width:'100%',marginBottom:16}} value={confirm} onChange={setConfirm} options={[{value:false,label:'尚未完成环境确认'},{value:true,label:'已确认旧环境停止、目标环境登录核验完成'}]}/>
      <Button loading={busy} disabled={!confirm} onClick={()=>void perform('migration-completions')}>确认完成迁移</Button><Button disabled={busy} onClick={()=>void perform('migration-cancellations')}>取消迁移</Button></>}
  </Modal>;
}

type LoginConfig = {revision:number; loginMethod:string; loginAccount?:string; loginPhone?:string; otpChannelId?:string; hasPassword:boolean};

function LoginSettings({shop,request,onClose,onSaved}:{shop:Shop;request:Request;onClose:()=>void;onSaved:()=>void}) {
  const [form]=Form.useForm();
  const [config,setConfig]=useState<LoginConfig>();
  const [loading,setLoading]=useState(true);
  const [readError,setReadError]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const [changingPassword,setChangingPassword]=useState(false);
  const saving=useRef(false);
  const [toast,contextHolder]=message.useMessage();
  const method=Form.useWatch('loginMethod',form);
  useEffect(()=>{
    let active=true;setLoading(true);setReadError('');
    void request<LoginConfig>(`/api/v1/shops/${encodeURIComponent(shop.originType)}/login-config`).then(result=>{
      if(!Number.isInteger(result.revision)||!['MANUAL','PASSWORD','SMS'].includes(result.loginMethod))throw new Error('REQUEST_FAILED');
      if(active){setConfig(result);form.setFieldsValue({loginMethod:result.loginMethod==='SMS'?undefined:result.loginMethod,loginAccount:result.loginAccount,loginPhone:result.loginPhone});}
    }).catch(()=>{if(active){setReadError('登录配置读取失败，请重试');toast.error('登录配置读取失败，请重试');}}).finally(()=>{if(active)setLoading(false);});
    return()=>{active=false;};
  },[shop.originType,request,refresh,form,toast]);
  const save=async(values:Record<string,string>)=>{
    if(!config||saving.current||loading||readError||!['MANUAL','PASSWORD'].includes(values.loginMethod))return;
    // A very fast submit after changing methods can precede dynamic field
    // registration. Validate the active fields here as well as in Form.Item.
    if(values.loginMethod==='PASSWORD'){
      const errors=[];
      if(!values.loginAccount?.trim())errors.push({name:'loginAccount',errors:['请填写登录账号']});
      if((!config.hasPassword||changingPassword)&&!values.password)errors.push({name:'password',errors:['请填写密码']});
      if(errors.length){form.setFields(errors);return;}
    }
    saving.current=true;setBusy(true);setError('');
    try{
      const body:Record<string,unknown>={loginMethod:values.loginMethod,expectedRevision:config.revision};
      if(values.loginMethod==='PASSWORD'){
        body.loginAccount=values.loginAccount.trim();
        body.loginPhone=(values.loginPhone??'').trim();
        if(values.password)body.password=values.password;

      }
      await request(`/api/v1/shops/${encodeURIComponent(shop.originType)}/login-config`,{method:'PUT',body:JSON.stringify(body)});
      onSaved();
    }catch(e){
      const code=e instanceof Error?e.message:'';
      const text=({SHOP_CREDENTIAL_KEY_REQUIRED:'服务端尚未配置密码加密密钥，请联系管理员',SHOP_BINDING_ACTIVE_EXECUTIONS:'店铺有待运行或运行中的任务，请先排空',SHOP_BINDING_MIGRATING:'店铺正在迁移，请完成后再修改',LOGIN_CONFIG_REVISION_CHANGED:'配置已更新，请关闭后重新打开',LOGIN_CONFIG_INVALID:'登录配置不完整，请检查填写内容'} as Record<string,string>)[code]??mapOtpError(code,'登录配置保存失败，请稍后重试');
      setError(text);toast.error(text);
    }finally{saving.current=false;setBusy(false);}
  };
  return <Modal title={`登录配置：${shop.shopName}`} open onCancel={()=>{if(!busy)onClose();}} onOk={()=>form.submit()} okText="保存" cancelText="取消" confirmLoading={busy}
    closable={!busy} mask={{closable:!busy}} keyboard={!busy}
    okButtonProps={{disabled:loading||Boolean(readError)}} cancelButtonProps={{disabled:busy}}>
    {contextHolder}
    <Descriptions size="small" column={1} items={[{key:'shop',label:'店铺',children:shop.shopName},{key:'platform',label:'平台',children:shop.platformName||shop.platform}]}/>
    <Typography.Paragraph type="secondary">保存的是登录资料，不代表已完成网站登录。</Typography.Paragraph>
    {readError&&<Alert type="error" showIcon title={readError} action={<Button onClick={()=>setRefresh(value=>value+1)}>重试读取</Button>}/>}
    {error&&<Alert type="error" showIcon title={error}/>}
    {loading?<Spin description="正在读取登录配置"><div style={{height:160}}/></Spin>:!readError&&<Form form={form} layout="vertical" onFinish={save} disabled={busy}>
      {config?.loginMethod==='SMS'&&<Alert type="warning" showIcon title="原短信验证码方式已下线，请选择人工登录或账号密码后保存。"/>}
      <Form.Item name="loginMethod" label="登录方式" rules={[{required:true,message:'请选择登录方式'}]}><Select options={Object.entries(loginMethodLabels).map(([value,label])=>({value,label}))}/></Form.Item>
      {method==='MANUAL'&&<Alert type="info" showIcon title="使用机器人上的浏览器人工登录，平台不自动填写账号或获取验证码。"/>}
      {method==='PASSWORD'&&<>
        <Form.Item name="loginAccount" label="登录账号" rules={[{required:true,whitespace:true,message:'请填写登录账号'}]}><Input autoComplete="off" maxLength={256}/></Form.Item>
        <Form.Item name="loginPhone" label="手机号" extra="选填，仅供查看，绑定关系以第三方平台为准"><Input type="tel" autoComplete="off" maxLength={32} placeholder="可填写第三方平台已绑定的手机号"/></Form.Item>
        {config?.hasPassword&&!changingPassword?<Space><Typography.Text>密码已设置</Typography.Text><Button type="link" onClick={()=>setChangingPassword(true)}>修改密码</Button></Space>:<>
          <Form.Item name="password" label={config?.hasPassword?'新密码':'登录密码'} rules={[{required:true,message:'请填写密码'}]} extra={config?.hasPassword?'保存后替换原密码':'密码仅用于流程登录，不回显'}><Input.Password autoComplete="new-password" maxLength={4096}/></Form.Item>
          {config?.hasPassword&&<Button type="link" onClick={()=>{form.setFieldValue('password',undefined);setChangingPassword(false);}}>取消修改密码</Button>}
        </>}
      </>}
    </Form>}
  </Modal>;
}
