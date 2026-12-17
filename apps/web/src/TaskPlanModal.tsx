import { useEffect, useRef, useState } from 'react';
import { ExcelParameterInput, UploadedInputFile } from './ExcelParameterInput';
import { Alert, DatePicker, Form, Input, InputNumber, Modal, Radio, Select, Typography, message } from 'antd';
import Ajv from 'ajv';
import Ajv2019 from 'ajv/dist/2019';
import Ajv2020 from 'ajv/dist/2020';
import type { Dayjs } from 'dayjs';
import dateLocale from 'antd/es/date-picker/locale/zh_CN';

type Schema = {
  type?: string; title?: string; description?: string; default?: unknown; enum?: unknown[];
  required?: string[]; properties?: Record<string, Schema>; minimum?: number; maximum?: number;
  minLength?: number; maxLength?: number; $schema?: string; format?: string;
  "x-task-visible"?: boolean;
  "x-task-hidden-when"?: string[];
};
type Version = { id: string; version: string; status: string; parameterSchema: Schema };
type Props = {
  open: boolean; initialProcessId?: string;
  processes: { id: string; code: string; name: string; enabled: boolean; routingPolicy?: string }[];
  agents: { id: string; name: string; status: string; receive_enabled: boolean }[];
  request: <T>(path: string, init?: RequestInit) => Promise<T>;
  onCancel: () => void; onCreated: () => void;
};

const defaults = (schema: Schema) => Object.fromEntries(Object.entries(schema.properties ?? {})
  .filter(([, field]) => field.default !== undefined)
  .map(([key, field]) => [key, typeof field.default === 'object' && field.default !== null ? JSON.stringify(field.default, null, 2) : field.default]));
const isExcel = (key: string, field: Schema) => field.type === 'string' && (field.format === 'excel' || key === 'excelPath');
const typeName = (key: string, field: Schema) => isExcel(key, field) ? 'Excel 文件' : field.enum ? '枚举' : ({ string: '文本', integer: '整数', number: '数字', boolean: '布尔', object: '对象（JSON）', array: '数组（JSON）' }[field.type ?? ''] ?? 'JSON');

export function TaskPlanModal({ open, initialProcessId, processes, agents, request, onCancel, onCreated }: Props) {
  const [form] = Form.useForm();
  const [toast, contextHolder] = message.useMessage();
  const showError = (text: string) => { setError(text); toast.error(text); };
  const processId = Form.useWatch('processId', form);
  const taskType = Form.useWatch('taskType', form);
  const onceMode = Form.useWatch('onceMode', form);
  const [version, setVersion] = useState<Version>();
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [uploading, setUploading] = useState(0);
  const [routing, setRouting] = useState<{policy: string; config: { platform?: string; browserType?: string }}>({ policy: 'LEGACY', config: {} });
  const [shops, setShops] = useState<{originType: string; shopName: string}[]>([]);
  const affinity = routing.policy === 'SHOP_AFFINITY';
  const drafts = useRef(new Map<string, UploadedInputFile>());
  const generation = useRef(0);
  const context = useRef({ open, processId, versionId: version?.id });
  context.current = { open, processId, versionId: version?.id };
  const releaseDraft = (reference?: string) => {
    const file = reference ? drafts.current.get(reference) : undefined;
    if (!file) return;
    drafts.current.delete(file.reference);
    void request(`/api/v1/task-input-files/${file.id}`, { method: 'DELETE' }).catch(() => {});
  };
  const releaseDrafts = () => { for (const reference of [...drafts.current.keys()]) releaseDraft(reference); };
  const uploadFile = async (name: string, file: File) => {
    if (!version || !processId) return;
    if (!/\.(xlsx|xls)$/i.test(file.name)) { showError('请选择 .xlsx 或 .xls Excel 文件'); return; }
    if (!file.size || file.size > 20 * 1024 * 1024) { showError('Excel 文件不能为空且不能超过 20 MiB'); return; }
    const currentGeneration = generation.current;
    const versionId = version.id;
    const formData = new FormData();
    formData.append('processId', processId); formData.append('expectedVersionId', versionId);
    formData.append('parameterName', name); formData.append('file', file);
    setUploading((count) => count + 1);
    try {
      const uploaded = await request<UploadedInputFile>('/api/v1/task-input-files', { method: 'POST', body: formData });
      drafts.current.set(uploaded.reference, uploaded);
      if (!context.current.open || context.current.versionId !== versionId || currentGeneration !== generation.current) {
        releaseDraft(uploaded.reference); return;
      }
      return uploaded;
    } catch (caught) {
      const code = caught instanceof Error ? caught.message : String(caught);
      const labels: Record<string, string> = { INPUT_FILE_CONTENT_INVALID: '文件内容不是有效的 Excel 工作簿',
        INPUT_FILE_TYPE_INVALID: '请选择 .xlsx 或 .xls 文件', INPUT_FILE_SIZE_INVALID: 'Excel 文件不能为空且不能超过 20 MiB',
        TASK_PLAN_VERSION_CHANGED: '流程版本已更新，请重新选择流程并上传文件', INPUT_FILE_UPLOAD_FAILED: 'Excel 上传失败，请稍后重试' };
      showError(labels[code] ?? 'Excel 上传失败，请检查文件与服务连接');
    } finally { setUploading((count) => count - 1); }
  };

  useEffect(() => {
    if (!open) return;
    form.resetFields();
    const process = processes.find((item) => item.id === initialProcessId);
    form.setFieldsValue({ processId: initialProcessId, name: process ? `${process.name}任务` : undefined,
      taskType: 'ONCE', onceMode: 'IMMEDIATE', browserType: 'chrome', headless: false });
    setVersion(undefined); setError('');
  }, [open, initialProcessId]);

  useEffect(() => () => { generation.current += 1; releaseDrafts(); }, []);

  useEffect(() => {
    if (!open) { generation.current += 1; releaseDrafts(); }
  }, [open]);

  useEffect(() => {
    let active = true;
    generation.current += 1;
    releaseDrafts();
    setVersion(undefined);
    setRouting({ policy: 'LEGACY', config: {} }); setShops([]); form.setFieldValue('originType', undefined);
    form.setFieldValue('inputs', {});
    form.setFieldValue('rawParameters', '{}');
    if (!open || !processId) { setLoading(false); return; }
    setLoading(true);
    request<{ items: Version[] }>(`/api/v1/processes/${processId}/versions`).then(({ items }) => {
      if (!active) return;
      const published = items.find((item) => item.status === 'PUBLISHED');
      if (!published) throw new Error('PUBLISHED_VERSION_NOT_FOUND');
      setVersion(published);
      form.setFieldValue('inputs', defaults(published.parameterSchema ?? {}));
      const selected = processes.find((p) => p.id === processId);
      if (selected?.routingPolicy && selected.routingPolicy !== 'LEGACY') {
        return request<{policy: string; config: {platform?: string; browserType?: string}}>(`/api/v1/processes/${processId}/routing`).then(async (config) => {
          if (!active) return;
          setRouting(config);
          if (config.policy === 'SHOP_AFFINITY') {
            form.setFieldValue('browserType', config.config.browserType);
            const result = await request<{items: {originType: string; shopName: string}[]}>(`/api/v1/shops?platform=${encodeURIComponent(config.config.platform ?? '')}`);
            if (active) setShops(result.items);
          }
        });
      }
    }).catch(() => { if (active) showError('流程版本或参数定义加载失败，请重新选择流程'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [open, processId, reload]);

  const schema = version?.parameterSchema ?? {};
  const fields = Object.entries(schema.properties ?? {}).filter(([key, field]) => {
    if (schema.required?.includes(key)) return true;
    const hiddenWhen = field['x-task-hidden-when'];
    return field['x-task-visible'] === true &&
      !(Array.isArray(hiddenWhen) && hiddenWhen.includes(routing.policy));
  });
  const fixedProcess = initialProcessId ? processes.find((item) => item.id === initialProcessId) : undefined;
  const submit = async () => {
    let values;
    try { values = await form.validateFields(); } catch { return; }
    if (!version || loading || saving || uploading > 0) return;
    setSaving(true); setError('');
    try {
      let parameters: Record<string, unknown> = {};
      if (!fields.length) {
        try { parameters = JSON.parse(values.rawParameters || '{}'); }
        catch { throw new Error('参数 JSON 格式不正确'); }
      } else {
        for (const [key, field] of fields) {
          const value = values.inputs?.[key];
          if (value === undefined || value === null || (value === '' && !schema.required?.includes(key))) continue;
          if (field.type === 'object' || field.type === 'array') {
            try { parameters[key] = JSON.parse(value); }
            catch { throw new Error(`${field.title || key} 必须为有效 JSON`); }
          } else parameters[key] = value;
        }
      }
      // Legacy published schemas still declare mode=validate; platform task creation must run the real publish path.
      if (schema.properties?.mode?.enum?.includes('publish')) parameters.mode = 'publish';
      if (parameters === null || Array.isArray(parameters) || typeof parameters !== 'object') throw new Error('参数必须是 JSON 对象');
      const Validator = schema.$schema?.includes('2020') ? Ajv2020 : schema.$schema?.includes('2019') ? Ajv2019 : Ajv;
      let validate;
      try { validate = new Validator({ allErrors: true, strict: false, validateFormats: false }).compile(schema); }
      catch { throw new Error('PARAMETER_SCHEMA_INVALID'); }
      if (!validate(parameters)) {
        throw new Error('流程参数不符合要求：' + validate.errors?.map((item) => {
          const key = item.keyword === 'required' ? item.params.missingProperty : item.instancePath;
          return `${key || '参数'} ${item.keyword === 'required' ? '必填' : '不符合参数定义'}`;
        }).join('；'));
      }
      const triggerType = values.taskType === 'CRON' ? 'CRON' : values.onceMode;
      if (triggerType === 'CRON' && values.cronExpression.trim().split(/\s+/).length !== 5) throw new Error('CRON_EXPRESSION_INVALID');
      await request('/api/v1/task-plans', { method: 'POST', body: JSON.stringify({
        processId: values.processId, expectedVersionId: version.id, agentId: values.agentId, name: values.name,
        ...(affinity ? { originType: values.originType } : {}),
        triggerType, cronExpression: triggerType === 'CRON' ? values.cronExpression : null,
        scheduledAt: triggerType === 'SCHEDULED' ? (values.scheduledAt as Dayjs).format('YYYY-MM-DDTHH:mm:ss') + '+08:00' : null,
        parameters, browser: { type: values.browserType,
          headless: values.headless, profileMode: affinity ? 'named' : 'ephemeral', downloadPolicy: 'task_directory' },
      }) });
      drafts.current.clear();
      onCreated();
    } catch (caught) {
      const code = caught instanceof Error ? caught.message : String(caught);
      const labels: Record<string, string> = {
        SHOP_AGENT_CONFLICT: '店铺已绑定其他机器，请通过迁移操作调整',
        SHOP_BINDING_MIGRATING: '店铺正在迁移，请稍后创建任务',
        SHOP_AGENT_UNAVAILABLE: '店铺绑定机器已撤销，请先迁移',
        SHOP_DIRECTORY_UNAVAILABLE: '店铺目录暂时不可用，请稍后重试',
        SHOP_DIRECTORY_NOT_CONFIGURED: '店铺目录尚未配置，请联系管理员',
        SHOP_PROFILE_NOT_SUPPORTED: '流程版本或浏览器不支持店铺共享登录环境',
        TASK_PLAN_VERSION_CHANGED: '流程已发布新版本，参数已重新加载，请核对后再提交',
        PARAMETERS_INVALID: '流程参数校验失败，请核对必填项和参数类型',
        PARAMETER_SCHEMA_INVALID: '流程参数定义无效，请联系流程发布人修正',
        CRON_EXPRESSION_INVALID: 'Cron 表达式无效，请填写五段表达式，例如 0 9 * * *',
        CRON_EXPRESSION_REQUIRED_OR_FORBIDDEN: '请检查 Cron 表达式与任务类型',
        SCHEDULED_TIME_INVALID: '执行时间必须晚于当前时间（北京时间）',
        PUBLISHED_VERSION_NOT_FOUND: '流程暂无可用版本', VERSION_UNAVAILABLE: '流程版本已停用，请重新选择',
        REQUEST_FAILED: '创建任务失败，请检查服务连接和配置后重试',
        'Failed to fetch': '连接服务失败，请稍后重试', USERNAME_REQUIRED: '请输入操作用户名',
        INPUT_FILE_NOT_FOUND: '上传文件已失效，请重新上传', INPUT_FILE_BINDING_INVALID: '文件与流程版本不匹配，请重新上传',
        INPUT_FILE_OWNER_MISMATCH: '请使用当前用户名重新上传文件', INPUT_FILE_PARAMETER_INVALID: '此参数未声明为 Excel 文件类型',
      };
      showError(labels[code] ?? code);
      if (code === 'TASK_PLAN_VERSION_CHANGED') setReload((value) => value + 1);
    } finally { setSaving(false); }
  };

  return <Modal title="创建任务" open={open} onCancel={onCancel} onOk={() => void submit()}
    okText="创建" cancelText="取消" confirmLoading={saving} width={720}
    styles={{ body: { maxHeight: '65vh', overflowY: 'auto', paddingRight: 8 } }}
    okButtonProps={{ disabled: !version || loading || uploading > 0 }}>
    {contextHolder}
    {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 16 }} />}
    <Form form={form} layout="vertical">
      {initialProcessId ? <>
        <Typography.Paragraph>当前流程：{fixedProcess ? `${fixedProcess.code} - ${fixedProcess.name}` : '正在加载流程…'}</Typography.Paragraph>
        <Form.Item name="processId" hidden rules={[{ required: true, message: '未找到当前流程' }]}><Input /></Form.Item>
      </> : <Form.Item name="processId" label="流程" rules={[{ required: true, message: '请选择流程' }]}>
        <Select loading={loading} onChange={(id) => {
          setError(''); const process = processes.find((item) => item.id === id);
          form.setFieldValue('name', `${process?.name ?? ''}任务`);
        }} options={processes.filter((item) => item.enabled).map((item) => ({ value: item.id, label: `${item.code} - ${item.name}` }))} />
      </Form.Item>}
      {loading && <Typography.Paragraph>正在加载流程版本及参数定义…</Typography.Paragraph>}
      {version && <>
        <Typography.Paragraph>绑定版本：{version.version}</Typography.Paragraph>
        <Alert type="info" showIcon style={{ marginBottom: 16 }} title={schema.required?.length ? `必填参数：${schema.required.join('、')}` : '此流程没有必填参数'}
          description="创建后固定绑定版本。Excel 可直接上传，由 Agent 下载；手填路径则须指向 Agent 机器上的文件。" />
      </>}
      <Form.Item name="name" label="任务名称" rules={[{ required: true, message: '请输入任务名称' }]}><Input /></Form.Item>
      {affinity && <><Alert type="info" title="店铺固定分配：同店复用机器与浏览器登录目录，机器离线时等待恢复" style={{marginBottom:16}} /><Form.Item name="originType" label="店铺" rules={[{required:true,message:'请选择店铺'}]}>
        <Select showSearch optionFilterProp="label" onChange={(value)=>{
          const shop=shops.find(s=>s.originType===value);
          if(shop){form.setFieldValue(['inputs','shopName'],shop.shopName);form.setFieldValue(['inputs','originType'],shop.originType);}
        }} options={shops.map((s) => ({value:s.originType,label:`${s.shopName}（${s.originType}）`}))} />
      </Form.Item></>}
      {!affinity && <Form.Item name="agentId" label="执行 Agent" rules={[{ required: routing.policy === 'LEGACY' || routing.policy === 'FIXED_AGENT', message: '请选择执行 Agent' }]}>
        <Select options={agents.filter((item) => item.status === 'ONLINE' && item.receive_enabled).map((item) => ({ value: item.id, label: item.name }))} />
      </Form.Item>}
      <Form.Item name="taskType" label="任务类型"><Radio.Group options={[{ value: 'ONCE', label: '一次性任务' }, { value: 'CRON', label: '周期任务（Cron）' }]} /></Form.Item>
      {taskType !== 'CRON' && <Form.Item name="onceMode" label="执行方式"><Radio.Group options={[{ value: 'IMMEDIATE', label: '立即执行' }, { value: 'SCHEDULED', label: '指定时间执行一次' }]} /></Form.Item>}
      {taskType !== 'CRON' && onceMode === 'SCHEDULED' && <Form.Item name="scheduledAt" label="执行时间（北京时间）" rules={[{ required: true, message: '请选择执行时间' }]}>
        <DatePicker locale={dateLocale} placeholder="选择执行日期和时间" showTime format="YYYY-MM-DD HH:mm:ss" style={{ width: '100%' }} />
      </Form.Item>}
      {taskType === 'CRON' && <Form.Item name="cronExpression" label="Cron 表达式" extra="北京时间，五段格式（分 时 日 月 周）；0 9 * * * 表示每天 09:00" rules={[{ required: true, message: '请输入 Cron 表达式' }]}><Input placeholder="0 9 * * *" /></Form.Item>}
      {version && <>
        <Typography.Title level={5}>流程入参</Typography.Title>
        {fields.map(([key, field]) => <Form.Item key={`${version.id}:${key}`} name={['inputs', key]} label={field.title || key} extra={<><Typography.Text type="secondary">类型：{typeName(key, field)}</Typography.Text>{field.description && <div>{field.description}</div>}</>}
          rules={[{ required: schema.required?.includes(key), message: `请填写 ${field.title || key}` }]}>
          {isExcel(key, field) ? <ExcelParameterInput title={field.title || key} uploadByDefault={field.format === 'excel'} upload={(file) => uploadFile(key, file)} release={releaseDraft} busy={uploading > 0} />
            : field.type === 'string' && field.format === 'password' ? <Input.Password autoComplete="new-password" maxLength={field.maxLength} />
            : field.enum ? <Select allowClear options={field.enum.map((value) => ({ value: value as string, label: String(value) }))} />
            : field.type === 'boolean' ? <Select allowClear options={[{ value: true, label: '是' }, { value: false, label: '否' }]} />
            : field.type === 'number' || field.type === 'integer' ? <InputNumber style={{ width: '100%' }} precision={field.type === 'integer' ? 0 : undefined} min={field.minimum} max={field.maximum} />
            : field.type === 'object' || field.type === 'array' ? <Input.TextArea rows={3} placeholder={field.type === 'array' ? '[]' : '{}'} />
            : <Input maxLength={field.maxLength} />}
        </Form.Item>)}
        {!fields.length && <Form.Item name="rawParameters" label="参数 JSON"><Input.TextArea rows={3} placeholder="{}" /></Form.Item>}
      </>}
      <Form.Item name="browserType" label="浏览器"><Select disabled={affinity} options={[{ value: 'chrome', label: 'Chrome' }, { value: 'sincerely', label: 'Sincerely' }]} /></Form.Item>
      <Form.Item name="headless" label="无头模式"><Select options={[{ value: false, label: '否' }, { value: true, label: '是' }]} /></Form.Item>
    </Form>
  </Modal>;
}
