import { ShopRoutingSettings } from "./ShopRoutingSettings";
import { TaskPlanModal } from "./TaskPlanModal";
import { useEffect, useRef, useState } from "react";
import { Button, Card, Descriptions, Form, Input, InputNumber, Layout, Modal, Pagination, Popconfirm, Select, Space, Table, Tabs, Tag, Typography, message } from "antd";

type Process = { routingPolicy?: string; id: string; code: string; name: string; description?: string; owner?: string; enabled: boolean; latestVersion?: string; versionCount?: number; versionList?: string; latestVersionStatus?: string; updatedAt?: string; createdAt?: string };
type Version = { id: string; processId: string; version: string; status: string; artifactSha256: string; artifactSize: number; publishedAt?: string; createdBy?: string };
type Plan = { id: string; processId: string; processVersionId: string; processVersion?: string; agentId?: string | null; name: string; triggerType: "IMMEDIATE" | "SCHEDULED" | "CRON"; cronExpression?: string; scheduledAt?: string; nextFireAt?: string; executionTime?: string; lastFireAt?: string; enabled: boolean; createdBy: string; parameters?: Record<string, unknown>; browser?: Record<string, unknown> };
type ExecutionStatus = "PENDING_ASSIGNMENT" | "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";
type Execution = { id: string; planId?: string; processVersionId: string; agentId?: string; agentName?: string; status: ExecutionStatus; createdAt?: string; outputSnapshot?: Record<string, unknown>; inputSnapshot?: Record<string, unknown>; errorCode?: string; errorMessage?: string; exitCode?: number };
type Agent = { id: string; name: string; status: string; receive_enabled: boolean; last_seen_at?: string };
type Log = { seq: number; eventTime?: string; event_time?: string; logSource?: "PLATFORM" | "PROCESS"; log_source?: "PLATFORM" | "PROCESS"; level: string; event: string; message: string; fields?: Record<string, unknown> };

const usernamePath = (path: string, username: string) => {
  const separator = path.includes("?") ? "&" : "?";
  return `${path}${separator}username=${encodeURIComponent(username)}`;
};
const format = (value?: string) => {
  if (!value) return "-";
  // Legacy database timestamps represent UTC even when the API omitted Z.
  const utcValue = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  const date = new Date(utcValue);
  if (Number.isNaN(date.getTime())) return "-";
  return date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
};
const { Header, Content } = Layout;

export type RpaSection = "processes" | "plans" | "agents";

export function RpaMvpPage({ section, username = "web-user" }: { section?: RpaSection; username?: string } = {}) {
  const api = async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(usernamePath(path, username), { ...init, headers: { ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }), ...(init?.headers ?? {}) } });
    if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.code ?? "REQUEST_FAILED"); }
    return response.json();
  };

  const [processes, setProcesses] = useState<Process[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [versions, setVersions] = useState<Version[]>([]);
  const [selectedProcess, setSelectedProcess] = useState<Process | null>(null);
  const [selectedExecution, setSelectedExecution] = useState<Execution | null>(null);
  const [logs, setLogs] = useState<Log[]>([]);
  const [logCursor, setLogCursor] = useState(0);
  const [logPageSize, setLogPageSize] = useState(10);
  const [logPage, setLogPage] = useState(1);
  const [logPageCursors, setLogPageCursors] = useState<number[]>([0]);
  const [logsHaveMore, setLogsHaveMore] = useState(false);
  const [logLevel, setLogLevel] = useState<string>();
  const [logSource, setLogSource] = useState<string>();
  const [bindCode, setBindCode] = useState("");
  const [bindExpiresAt, setBindExpiresAt] = useState("");
  const [versionOpen, setVersionOpen] = useState(false);
  const [processOpen, setProcessOpen] = useState(false);
  const [editingProcessId, setEditingProcessId] = useState<string | null>(null);
  const [planOpen, setPlanOpen] = useState(false);
  const [planProcessId, setPlanProcessId] = useState<string>();
  const [bindTarget, setBindTarget] = useState<Agent>();
  const [bindOpen, setBindOpen] = useState(false);
  const [packageFile, setPackageFile] = useState<File | undefined>();
  const [versionPublishing, setVersionPublishing] = useState(false);
  const versionPublishInFlight = useRef(false);
  const [packageInspecting, setPackageInspecting] = useState(false);
  const [packageMetadataFields, setPackageMetadataFields] = useState({ name: false, description: false, owner: false });
  const [processForm] = Form.useForm();
  const [versionForm] = Form.useForm();
  const [toast, contextHolder] = message.useMessage();
  const errorText = (error: unknown, fallback: string) => {
    const code = (error instanceof Error ? error.message : String(error)).replace(/^Error:\s*/, "");
    const labels: Record<string, string> = {
      REQUEST_FAILED: "请求失败，请稍后重试",
      USERNAME_REQUIRED: "请输入操作用户名",
      PROCESS_CREATE_FAILED: "流程创建失败，请稍后重试",
      PACKAGE_REQUIRED: "请选择流程 ZIP 包",
      VERSION_REQUIRED: "请输入版本号",
      MANIFEST_IDENTITY_MISMATCH: "流程包编码或版本与填写内容不一致",
      MANIFEST_METADATA_MISMATCH: "流程包元数据与提交内容不一致，请重新解析流程包",
      MANIFEST_REQUIRED: "流程包缺少 rpa.yaml",
      RESULT_SCHEMA_REQUIRED: "流程已开启结果采集，请提供配置的结果 Schema",
      OUTPUTS_CONFIG_INVALID: "outputs 必须为对象，enabled 必须为 true 或 false",
      PACKAGE_ZIP_INVALID: "流程 ZIP 包格式无效",
      PACKAGE_SIZE_INVALID: "流程包大小无效",
      PACKAGE_INSPECT_FAILED: "流程包解析失败",
      MANIFEST_IDENTITY_REQUIRED: "流程包缺少 code 或 version",
      PROCESS_NOT_FOUND: "流程不存在",
      PROCESS_CODE_ALREADY_EXISTS: "流程编码已存在",
      PROCESS_VERSION_NOT_FOUND: "流程版本不存在",
      VERSION_ALREADY_EXISTS: "该版本已存在",
      UPLOAD_FAILED: "流程包上传失败",
      ARTIFACT_NOT_FOUND: "流程制品不存在",
      AGENT_NOT_FOUND: "机器人不存在或已删除",
      AGENT_NOT_UNBOUND: "请先解绑机器人",
      AGENT_HAS_RUNNING_EXECUTIONS: "机器人有运行中的任务，请等待任务结束后再解绑",
      AGENT_HAS_ACTIVE_WORK: "机器人仍有关联的有效计划或未结束任务，请先处理后再删除",
      EXECUTION_NOT_FOUND: "执行记录不存在",
      TASK_PLAN_NOT_FOUND: "任务计划不存在",
      INVALID_JSON: "参数 JSON 格式不正确",
      PUBLISHED_VERSION_NOT_FOUND: "流程暂无可用版本",
      VERSION_UNAVAILABLE: "所选流程版本不可用",
    };
    return labels[code] ?? (code && !code.startsWith("Error") ? code : fallback);
  };
  const reportError = (error: unknown, fallback: string) => toast.error(errorText(error, fallback));

  const inspectProcessPackage = async (file: File) => {
    setPackageInspecting(true);
    try {
      const form = new FormData(); form.append("package", file);
      const response = await fetch("/api/v1/processes/package/inspect", { method: "POST", body: form });
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.code ?? "PACKAGE_INSPECT_FAILED"); }
      const info = await response.json();
      processForm.setFieldsValue({ code: info.code, name: info.name, version: info.version, description: info.description, owner: info.owner });
      setPackageMetadataFields({ name: Boolean(info.manifest?.name), description: Object.prototype.hasOwnProperty.call(info.manifest ?? {}, "description"), owner: Object.prototype.hasOwnProperty.call(info.manifest ?? {}, "owner") });
      toast.success("流程包信息已加载");
    } catch (err) { reportError(err, "流程包解析失败，请检查流程包"); }
    finally { setPackageInspecting(false); }
  };

  const loadAll = async () => {
    try {
      const [p, pl, e, a] = await Promise.all([
        api<{ items: Process[] }>("/api/v1/processes"),
        api<{ items: Plan[] }>("/api/v1/task-plans"),
        api<{ items: Execution[] }>("/api/v1/executions"),
        api<{ items: Agent[] }>("/api/v1/agents"),
      ]);
      setProcesses(p.items); setPlans(pl.items); setExecutions(e.items); setAgents(a.items);
    } catch (err) { reportError(err, "数据加载失败，请稍后重试"); }
  };
  useEffect(() => {
    void loadAll();
    if (section !== "agents" && section !== "plans") return;
    const timer = window.setInterval(() => { void loadAll(); }, 5000);
    return () => window.clearInterval(timer);
  }, [section]);
  const createProcess = async (values: { code: string; name: string; version?: string; package?: { file?: File }; description?: string; owner?: string }) => {
    if (editingProcessId) {
      try { await api(`/api/v1/processes/${editingProcessId}`, { method: "PATCH", body: JSON.stringify({ name: values.name, description: values.description ?? "", owner: values.owner ?? "" }) }); processForm.resetFields(); setProcessOpen(false); setEditingProcessId(null); toast.success("流程信息已保存"); await loadAll(); } catch (err) { reportError(err, "流程保存失败，请稍后重试"); }
      return;
    }
    const file = values.package?.file;
    if (!file) { reportError("PACKAGE_REQUIRED", "请选择流程 ZIP 包"); return; }
    const version = values.version?.trim();
    if (!version) { reportError("VERSION_REQUIRED", "请输入首个版本号"); return; }
    try {
      const form = new FormData();
      form.append("code", values.code); form.append("name", values.name); form.append("version", version); form.append("description", values.description ?? ""); form.append("owner", values.owner ?? ""); form.append("package", file);
      const response = await fetch(usernamePath("/api/v1/processes/with-version", username), { method: "POST", body: form });
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.code ?? "REQUEST_FAILED"); }
      processForm.resetFields(); setProcessOpen(false); toast.success("流程及首个版本已创建"); await loadAll();
    } catch (err) { reportError(err, "流程创建失败，请检查流程包后重试"); }
  };
  const openEditProcess = (row: Process) => { setEditingProcessId(row.id); setPackageMetadataFields({ name: false, description: false, owner: false }); processForm.setFieldsValue({ code: row.code, name: row.name, description: row.description ?? "", owner: row.owner ?? "" }); setProcessOpen(true); };
  const deleteProcess = async (row: Process) => { try { await api(`/api/v1/processes/${row.id}`, { method: "DELETE" }); setVersionOpen(false); toast.success("流程已删除"); await loadAll(); } catch (err) { reportError(err, "流程删除失败，请稍后重试"); } };
  const openVersions = async (row: Process) => { try { const result = await api<{ items: Version[] }>(`/api/v1/processes/${row.id}/versions`); setSelectedProcess(row); setVersions(result.items); setVersionOpen(true); } catch (err) { reportError(err, "版本列表加载失败，请稍后重试"); } };
  const setVersionStatus = async (version: Version) => { try { await api(`/api/v1/process-versions/${version.id}/status`, { method: "PATCH", body: JSON.stringify({ status: version.status === "PUBLISHED" ? "RETIRED" : "PUBLISHED" }) }); toast.success(version.status === "PUBLISHED" ? "版本已停用" : "版本已启用"); if (selectedProcess) { const result = await api<{ items: Version[] }>(`/api/v1/processes/${selectedProcess.id}/versions`); setVersions(result.items); } await loadAll(); } catch (err) { reportError(err, "版本状态更新失败，请稍后重试"); } };
  const deleteVersion = async (version: Version) => { try { const result = await api<{ processDeleted?: boolean }>(`/api/v1/process-versions/${version.id}`, { method: "DELETE" }); toast.success("版本已删除"); if (result.processDeleted) { setVersionOpen(false); setSelectedProcess(null); } else if (selectedProcess) { const versionsResult = await api<{ items: Version[] }>(`/api/v1/processes/${selectedProcess.id}/versions`); setVersions(versionsResult.items); } await loadAll(); } catch (err) { reportError(err, "版本删除失败，请稍后重试"); } };
  const publishVersion = async (values: Record<string, unknown>) => {
    if (!selectedProcess || versionPublishInFlight.current) return;
    const file = packageFile;
    if (!file) { reportError("PACKAGE_REQUIRED", "请选择流程 ZIP 包"); return; }
    versionPublishInFlight.current = true;
    setVersionPublishing(true);
    try {
      const form = new FormData();
      form.append("package", file);
      const response = await fetch(usernamePath(`/api/v1/processes/${selectedProcess.id}/versions/upload?version=${encodeURIComponent(String(values.version))}`, username), { method: "POST", body: form });
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.code ?? "UPLOAD_FAILED"); }
      toast.success("版本已发布");
      versionForm.resetFields();
      setPackageFile(undefined);
      const result = await api<{ items: Version[] }>(`/api/v1/processes/${selectedProcess.id}/versions`);
      setVersions(result.items);
      await loadAll();
    } catch (err) { reportError(err, "版本发布失败，请稍后重试"); }
    finally {
      versionPublishInFlight.current = false;
      setVersionPublishing(false);
    }
  };
  const openTaskCreation = (processId?: string) => { setPlanProcessId(processId); setPlanOpen(true); };
  const setPlan = async (plan: Plan) => { try { await api(`/api/v1/task-plans/${plan.id}/${plan.enabled ? "pause" : "resume"}`, { method: "POST" }); toast.success(plan.enabled ? "计划已暂停" : "计划已恢复"); await loadAll(); } catch (err) { reportError(err, "计划状态更新失败，请稍后重试"); } };
  const createBindCode = async (target?: Agent) => {
    try {
      const result = await api<{ code: string; expiresAt: string }>("/api/v1/agents/bind-codes", {
        method: "POST",
        body: target ? JSON.stringify({ targetAgentId: target.id }) : undefined,
      });
      setBindTarget(target);
      setBindCode(result.code);
      setBindExpiresAt(result.expiresAt);
      setBindOpen(true);
    } catch (err) {
      reportError(err, "绑定码生成失败，请稍后重试");
    }
  };
  const controlAgent = async (agent: Agent, action: "unbind" | "pause-receive" | "resume-receive" | "delete") => {
    const path = `/api/v1/agents/${agent.id}`;
    const success = { unbind: "机器人已解绑", "pause-receive": "已暂停领取", "resume-receive": "已恢复领取", delete: "机器人已删除" };
    try {
      if (action === "delete") await api(path, { method: "DELETE" });
      else await api(`${path}/${action}`, { method: "POST" });
      toast.success(success[action]);
      await loadAll();
    } catch (err) {
      reportError(err, "机器人操作失败，请稍后重试");
    }
  };
  const loadLogs = async (id: string, source?: string, level?: string, cursor = 0, pageSize = logPageSize) => {
    const query = new URLSearchParams({ limit: String(pageSize), afterSeq: String(cursor) });
    if (source) query.set("logSource", source);
    if (level) query.set("level", level);
    const result = await api<{ items: Log[]; nextCursor?: number; hasMore?: boolean }>(`/api/v1/executions/${id}/logs?${query}`);
    const normalized = result.items.map((item) => ({ ...item, logSource: item.logSource ?? item.log_source ?? "PROCESS", eventTime: item.eventTime ?? item.event_time }));
    setLogs(normalized);
    setLogCursor(result.nextCursor ?? (normalized.length ? normalized[normalized.length - 1].seq : cursor));
    setLogsHaveMore(Boolean(result.hasMore));
  };
  const openExecution = async (execution: Execution) => { try { const detail = await api<Execution>(`/api/v1/executions/${execution.id}`); setSelectedExecution(detail); setLogSource(undefined); setLogLevel(undefined); setLogs([]); setLogCursor(0); setLogPage(1); setLogPageCursors([0]); setLogsHaveMore(false); await loadLogs(execution.id); } catch (err) { reportError(err, "执行详情加载失败，请稍后重试"); } };
  const changeLogFilter = (source?: string, level?: string) => {
    setLogSource(source); setLogLevel(level); setLogs([]); setLogCursor(0); setLogPage(1); setLogPageCursors([0]);
    if (selectedExecution) void loadLogs(selectedExecution.id, source, level).catch((err) => reportError(err, "执行日志加载失败，请稍后重试"));
  };
  const changeLogPage = (page: number, pageSize: number) => {
    if (!selectedExecution) return;
    if (pageSize !== logPageSize) {
      setLogPageSize(pageSize); setLogs([]); setLogCursor(0); setLogPage(1); setLogPageCursors([0]);
      void loadLogs(selectedExecution.id, logSource, logLevel, 0, pageSize).catch((err) => reportError(err, "执行日志加载失败，请稍后重试"));
      return;
    }
    if (page < logPage) {
      const cursors = logPageCursors.slice(0, page);
      const cursor = cursors[page - 1] ?? 0;
      setLogPageCursors(cursors); setLogPage(page);
      void loadLogs(selectedExecution.id, logSource, logLevel, cursor).catch((err) => reportError(err, "执行日志加载失败，请稍后重试"));
      return;
    }
    if (page > logPage && logsHaveMore) {
      const cursor = logCursor;
      setLogPageCursors((current) => [...current.slice(0, logPage), cursor]); setLogPage(page);
      void loadLogs(selectedExecution.id, logSource, logLevel, cursor).catch((err) => reportError(err, "执行日志加载失败，请稍后重试"));
    }
  };
  useEffect(() => {
    if (!selectedExecution) return;
    const activeStatuses: ExecutionStatus[] = ["PENDING_ASSIGNMENT", "QUEUED", "RUNNING"];
    if (!activeStatuses.includes(selectedExecution.status)) return;
    const timer = window.setInterval(() => {
      void api<Execution>(`/api/v1/executions/${selectedExecution.id}`).then(setSelectedExecution).catch((err) => reportError(err, "执行状态刷新失败，请稍后重试"));
      void loadLogs(selectedExecution.id, logSource, logLevel, logPageCursors[logPage - 1] ?? 0).catch((err) => reportError(err, "执行日志刷新失败，请稍后重试"));
    }, 3000);
    return () => window.clearInterval(timer);
  }, [selectedExecution?.id, selectedExecution?.status, logSource, logLevel, logPage, logPageCursors, logPageSize]);
  const cancelExecution = async (execution: Execution) => { try { await api(`/api/v1/executions/${execution.id}/cancel`, { method: "POST" }); toast.success("已请求取消执行"); await loadAll(); } catch (err) { reportError(err, "取消执行失败，请稍后重试"); } };
  const latestExecutionForPlan = (planId: string) => executions
    .filter((execution) => execution.planId === planId)
    .sort((left, right) => (right.createdAt ?? "").localeCompare(left.createdAt ?? ""))[0];
  const executionLabel = (status?: ExecutionStatus) => status === "PENDING_ASSIGNMENT" ? "待分配"
    : status === "QUEUED" ? "待运行"
    : status === "RUNNING" ? "运行中"
      : status === "SUCCEEDED" ? "成功"
        : status === "FAILED" ? "失败"
          : status === "CANCELLED" ? "已取消" : "待运行";
  const executionColor = (status?: ExecutionStatus) => status === "SUCCEEDED" ? "green"
    : status === "FAILED" ? "red"
      : status === "CANCELLED" ? "default" : "blue";

  return <>
    {contextHolder}
    <Header className="topbar"><div><Typography.Title level={4}>{section === "processes" ? "流程管理" : section === "plans" ? "任务计划" : section === "agents" ? "机器人管理" : "流程运行平台"}</Typography.Title><Typography.Text type="secondary">{section === "processes" ? "维护流程目录并发布可执行版本" : section === "plans" ? "配置流程版本、浏览器和触发策略" : section === "agents" ? "绑定并管控桌面机器人" : "流程、计划与桌面机器人"}</Typography.Text></div><Space>{section === "processes" && <Button type="primary" onClick={() => { setEditingProcessId(null); processForm.resetFields(); setPackageMetadataFields({ name: false, description: false, owner: false }); setProcessOpen(true); }}>新增流程</Button>}{section === "plans" && <Button type="primary" onClick={() => openTaskCreation()}>新增任务</Button>}{section === "agents" && <Button type="primary" onClick={() => void createBindCode()}>生成绑定码</Button>}</Space></Header>
    <Content className="content-area"><div className="rpa-page">
      {section === "processes" && <div className="rpa-stats"><Card><Typography.Text type="secondary">流程总数</Typography.Text><Typography.Title level={3}>{processes.length}</Typography.Title></Card><Card><Typography.Text type="secondary">启用流程</Typography.Text><Typography.Title level={3}>{processes.filter((item) => item.enabled).length}</Typography.Title></Card></div>}
      {section === "plans" && <div className="rpa-stats"><Card><Typography.Text type="secondary">计划总数</Typography.Text><Typography.Title level={3}>{plans.length}</Typography.Title></Card><Card><Typography.Text type="secondary">启用调度</Typography.Text><Typography.Title level={3}>{plans.filter((item) => item.enabled && item.triggerType !== "IMMEDIATE").length}</Typography.Title></Card></div>}
      {section === "agents" && <div className="rpa-stats"><Card><Typography.Text type="secondary">机器人总数</Typography.Text><Typography.Title level={3}>{agents.length}</Typography.Title></Card><Card><Typography.Text type="secondary">在线机器人</Typography.Text><Typography.Title level={3}>{agents.filter((item) => item.status === "ONLINE").length}</Typography.Title></Card></div>}
    <Tabs activeKey={section} renderTabBar={section ? () => <></> : undefined} items={[
      { key: "processes", label: "流程与版本", children: <Table rowKey="id" dataSource={processes} columns={[{ title: "编码", dataIndex: "code" }, { title: "名称", dataIndex: "name" }, { title: "最新版本", dataIndex: "latestVersion", render: (v: string) => v || "-" }, { title: "版本列表", dataIndex: "versionList", render: (v: string) => v || "-" }, { title: "状态", dataIndex: "enabled", render: (v: boolean) => <Tag color={v ? "green" : "default"}>{v ? "启动" : "禁用"}</Tag> }, { title: "更新时间", dataIndex: "updatedAt", render: format }, { title: "操作", render: (_: unknown, row: Process) => <Space><Button type="link" disabled={!row.enabled} onClick={() => openTaskCreation(row.id)}>创建任务</Button><Button type="link" onClick={() => openEditProcess(row)}>编辑</Button><Button type="link" onClick={() => void openVersions(row)}>详情</Button><Popconfirm title="确认删除此流程及其所有版本？" onConfirm={() => void deleteProcess(row)}><Button type="link" danger>删除</Button></Popconfirm></Space> }]} /> },
      { key: "plans", label: "计划", children: <Table rowKey="id" dataSource={plans} columns={[
        { title: "名称", dataIndex: "name" },
        { title: "创建人", dataIndex: "createdBy" },
        { title: "任务类型", dataIndex: "triggerType", render: (v: string) => v === "CRON" ? "周期任务" : v === "SCHEDULED" ? "一次性（指定时间）" : "一次性（立即）" },
        { title: "执行时间", dataIndex: "executionTime", render: format },
        { title: "版本", dataIndex: "processVersion", render: (v: string) => v || "-" },
        { title: "状态", dataIndex: "enabled", render: (enabled: boolean, row: Plan) => {
          const latest = latestExecutionForPlan(row.id);
          if (latest) return <Tag color={executionColor(latest.status)}>{executionLabel(latest.status)}</Tag>;
          if (row.triggerType === "IMMEDIATE") return <Tag color="blue">待运行</Tag>;
          if (row.lastFireAt && row.triggerType === "SCHEDULED") return <Tag color="default">已触发</Tag>;
          return <Tag color={enabled ? "green" : "default"}>{enabled ? "启用" : "暂停"}</Tag>;
        } },
        { title: "操作", render: (_: unknown, row: Plan) => {
          const latest = latestExecutionForPlan(row.id);
          return <Space>
            {latest && <Button type="link" onClick={() => void openExecution(latest)}>详情和日志</Button>}
            {latest && ["PENDING_ASSIGNMENT", "QUEUED", "RUNNING"].includes(latest.status) && <Button type="link" danger onClick={() => void cancelExecution(latest)}>取消执行</Button>}
            {row.triggerType !== "IMMEDIATE" && !(row.triggerType === "SCHEDULED" && row.lastFireAt) && <Button type="link" onClick={() => void setPlan(row)}>{row.enabled ? "暂停" : "恢复"}</Button>}
          </Space>;
        } },
      ]} /> },
      { key: "agents", label: "机器人列表", children: <Table rowKey="id" dataSource={agents} columns={[
        { title: "机器", dataIndex: "name", render: (name: string, row: Agent) => <>
          <div>{name}</div><Typography.Text type="secondary" copyable>{row.id}</Typography.Text>
        </> },
        { title: "状态", dataIndex: "status", render: (value: string) => {
          const labels: Record<string, string> = { ONLINE: "在线", OFFLINE: "离线", REVOKED: "已解绑", PENDING: "待绑定" };
          return <Tag color={value === "ONLINE" ? "green" : value === "REVOKED" ? "red" : "default"}>{labels[value] ?? value}</Tag>;
        } },
        { title: "领取", dataIndex: "receive_enabled", render: (enabled: boolean, row: Agent) =>
          row.status === "REVOKED" ? "不可领取" : enabled ? "允许" : "暂停" },
        { title: "最近心跳", dataIndex: "last_seen_at", render: format },
        { title: "操作", render: (_: unknown, row: Agent) => row.status === "REVOKED" ? <Space>
          <Button type="link" onClick={() => void createBindCode(row)}>重新绑定</Button>
          <Popconfirm title="删除这台机器人？" description="历史执行仍可查询，再次绑定将生成新记录。"
            okText="删除" cancelText="取消" onConfirm={() => controlAgent(row, "delete")}>
            <Button type="link" danger>删除</Button>
          </Popconfirm>
        </Space> : <Space>
          <Button type="link" onClick={() => void controlAgent(row, row.receive_enabled ? "pause-receive" : "resume-receive")}>
            {row.receive_enabled ? "暂停领取" : "恢复领取"}
          </Button>
          <Popconfirm title="解绑这台机器人？" description="解绑后旧凭证失效，可从原记录重新绑定。"
            okText="解绑" cancelText="取消" onConfirm={() => controlAgent(row, "unbind")}>
            <Button type="link" danger>解绑</Button>
          </Popconfirm>
        </Space> },
      ]} /> },
    ]} />
      </div></Content>
    <Modal title={editingProcessId ? "编辑流程" : "新增流程"} open={processOpen} onCancel={() => { setProcessOpen(false); setEditingProcessId(null); }} onOk={() => processForm.submit()} okText={editingProcessId ? "保存" : "创建"} cancelText="取消"><Form form={processForm} layout="vertical" onFinish={createProcess}><Form.Item label="首个流程包" name={["package", "file"]} getValueProps={() => ({})} getValueFromEvent={(event: { target: HTMLInputElement }) => event.target.files?.[0]} rules={[{ required: !editingProcessId, message: "请先上传流程 ZIP 包" }]}><input type="file" accept=".zip,application/zip" disabled={Boolean(editingProcessId) || packageInspecting} onChange={(event) => { const file = event.target.files?.[0]; if (file) void inspectProcessPackage(file); }} /></Form.Item><Form.Item label="流程编码（来自流程包）" name="code" rules={[{ required: true }]}><Input disabled /></Form.Item><Form.Item label="流程名称（来自流程包）" name="name" rules={[{ required: true }]}><Input disabled /></Form.Item><Form.Item label="流程说明" name="description"><Input.TextArea rows={3} disabled={!editingProcessId && packageMetadataFields.description} /></Form.Item><Form.Item label="负责人" name="owner"><Input disabled={!editingProcessId && packageMetadataFields.owner} /></Form.Item>{!editingProcessId && <Form.Item label="首个版本号（来自流程包）" name="version" rules={[{ required: true }]}><Input disabled /></Form.Item>}</Form></Modal>
    <Modal title={selectedProcess ? `流程详情：${selectedProcess.name}` : "流程详情"} open={versionOpen} onCancel={() => setVersionOpen(false)} cancelText="关闭" footer={null} width={1000}>{selectedProcess && <Descriptions bordered size="small" column={2} items={[{ key: "code", label: "流程编码", children: selectedProcess.code }, { key: "owner", label: "负责人", children: selectedProcess.owner || "-" }, { key: "description", label: "流程说明", children: selectedProcess.description || "-" }, { key: "updated", label: "更新时间", children: format(selectedProcess.updatedAt) }]} />}<Button style={{ marginTop: 16 }} type="primary" disabled={!selectedProcess?.enabled} onClick={() => { setVersionOpen(false); openTaskCreation(selectedProcess?.id); }}>创建任务</Button>{selectedProcess && <ShopRoutingSettings processId={selectedProcess.id} request={api} onSaved={() => void loadAll()} />}<Card size="small" title="发布新版本" style={{ marginTop: 16 }}><Form form={versionForm} layout="inline" onFinish={publishVersion}><Form.Item name="version" rules={[{ required: true }]}><Input placeholder="1.0.0" /></Form.Item><Form.Item label="流程 ZIP" required><input type="file" accept=".zip,application/zip" onChange={(event) => setPackageFile(event.target.files?.[0])} /></Form.Item><Button type="primary" htmlType="submit" loading={versionPublishing} disabled={versionPublishing}>上传并发布</Button></Form></Card><Table rowKey="id" size="small" dataSource={versions} columns={[{ title: "版本", dataIndex: "version" }, { title: "状态", dataIndex: "status", render: (v: string) => <Tag color={v === "PUBLISHED" ? "green" : "default"}>{v === "PUBLISHED" ? "启动" : "禁用"}</Tag> }, { title: "大小", dataIndex: "artifactSize" }, { title: "SHA-256", dataIndex: "artifactSha256", ellipsis: true }, { title: "发布时间", dataIndex: "publishedAt", render: format }, { title: "发布人", dataIndex: "createdBy" }, { title: "操作", render: (_: unknown, version: Version) => <Space><Button type="link" onClick={() => void setVersionStatus(version)}>{version.status === "PUBLISHED" ? "停用" : "启用"}</Button><Popconfirm title="确认删除此版本？如果这是最后一个版本，流程也会被删除。" onConfirm={() => void deleteVersion(version)}><Button type="link" danger>删除</Button></Popconfirm></Space> }]} /></Modal>
    <TaskPlanModal open={planOpen} initialProcessId={planProcessId} processes={processes} agents={agents} request={api}
      onCancel={() => setPlanOpen(false)} onCreated={() => { setPlanOpen(false); toast.success("任务已创建"); void loadAll(); }} />
    <Modal title={bindTarget ? "机器人重绑码" : "机器人绑定码"} okText="确定" cancelText="取消" open={bindOpen} onCancel={() => setBindOpen(false)} footer={<Button onClick={() => setBindOpen(false)}>关闭</Button>}><Typography.Paragraph>{bindTarget ? `此一次性绑定码用于恢复 ${bindTarget.name}（${bindTarget.id}）。` : "请在桌面 Agent 中使用此一次性绑定码。"}</Typography.Paragraph><Typography.Title level={2} copyable>{bindCode}</Typography.Title><Typography.Text type="secondary">过期时间（北京时间）：{format(bindExpiresAt)}</Typography.Text></Modal>
    <Modal title={selectedExecution ? `执行详情：${selectedExecution.id}` : "执行详情"} open={!!selectedExecution} onCancel={() => setSelectedExecution(null)} footer={null} width={980}>
      {selectedExecution && <>
        <Descriptions bordered size="small" column={{ xs: 1, sm: 1, md: 3 }} items={[
          { key: "status", label: "状态", children: <Tag color={executionColor(selectedExecution.status)}>{executionLabel(selectedExecution.status)}</Tag> },
          { key: "agent", label: "执行 Agent", children: selectedExecution.agentId ? `${selectedExecution.agentName || "未知 Agent"} (${selectedExecution.agentId})` : "待分配" },
          { key: "exit", label: "退出码", children: selectedExecution.exitCode ?? "-" },
          { key: "error", label: "错误", span: "filled", children: selectedExecution.errorMessage || selectedExecution.errorCode || "-" },
        ]} />
        <Tabs defaultActiveKey="logs" items={[
          { key: "logs", label: "执行日志", children: <>
            <Space wrap style={{ marginBottom: 12 }}>
              <Select allowClear placeholder="日志来源" value={logSource} onChange={(value) => changeLogFilter(value, logLevel)} options={[{ value: "PLATFORM", label: "平台日志" }, { value: "PROCESS", label: "流程日志" }]} />
              <Select allowClear placeholder="日志级别" value={logLevel} onChange={(value) => changeLogFilter(logSource, value)} options={["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"].map((value) => ({ value, label: value }))} />
            </Space>
            <Table size="small" tableLayout="fixed" scroll={{ x: 840, y: "40vh" }} rowKey="seq" dataSource={logs} pagination={false} columns={[
              { title: "序号", dataIndex: "seq", width: 70 },
              { title: "来源", dataIndex: "logSource", width: 82, render: (value: string) => <Tag>{value}</Tag> },
              { title: "级别", dataIndex: "level", width: 98 },
              { title: "事件", dataIndex: "event", width: 170 },
              { title: "消息", dataIndex: "message", render: (value: string) => <Typography.Text copyable style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{value}</Typography.Text> },
              { title: "时间", dataIndex: "eventTime", width: 176, render: format },
            ]} />
            <Pagination
              style={{ marginTop: 12, textAlign: "right" }}
              current={logPage}
              pageSize={logPageSize}
              pageSizeOptions={["10", "30", "50", "100"]}
              showSizeChanger
              showQuickJumper={false}
              total={logsHaveMore ? logPage * logPageSize + 1 : (logPage - 1) * logPageSize + logs.length}
              showTotal={() => logsHaveMore ? `第 ${logPage} 页` : `共 ${(logPage - 1) * logPageSize + logs.length} 条`}
              locale={{ prev_page: "上一页", next_page: "下一页", items_per_page: "条/页", page: "页" }}
              onChange={changeLogPage}
            />
          </> },
          { key: "input", label: "输入参数", children: <ExecutionJson value={selectedExecution.inputSnapshot ?? {}} /> },
          { key: "output", label: "输出结果", children: selectedExecution.outputSnapshot == null
            ? "暂无业务结果，请查看状态和日志"
            : <ExecutionJson value={selectedExecution.outputSnapshot} /> },
        ]} />
      </>}
    </Modal>
  </>;
}

function ExecutionJson({ value }: { value: Record<string, unknown> }) {
  const json = JSON.stringify(value, null, 2);
  return <>
    <Typography.Paragraph copyable={{ text: json, tooltips: ["复制", "已复制"] }} style={{ textAlign: "right", marginBottom: 8 }}>
      复制 JSON
    </Typography.Paragraph>
    <pre className="execution-json">{json}</pre>
  </>;
}
