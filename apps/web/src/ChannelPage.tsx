import { lazy, Suspense, useEffect, useState } from "react";
import { App as AntApp, Button, Card, Descriptions, Dropdown, Form, Input, InputNumber, Layout, Menu, Modal, Popconfirm, Select, Space, Spin, Statistic, Table, Tag, Tooltip, Typography, message } from "antd";
import type { TableProps } from "antd";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { RpaMvpPage } from "./RpaMvpPage";
import { mapOtpError, readApiError } from "./errorMessages";
import { ClientDownloadsPage } from "./ClientDownloadsPage";
import { ShopManagementPage } from "./ShopManagementPage";
const AccessKeyManager = lazy(() => import("./AccessKeyManager").then(({ AccessKeyManager: component }) => ({ default: component })));

const { Header, Sider, Content } = Layout;
export interface Queue { queueId: string; queueName: string; pendingCount: number; consumedCount: number; consumeOrder: "FIFO" | "LIFO"; messageTtlMinutes: number; remark: string; status?: "ACTIVE"; createdAt: string; }
interface QueueForm { queueName: string; consumeOrder: "FIFO" | "LIFO"; messageTtlMinutes: number; remark?: string; }
interface QueueMessage { messageId: string; channelId?: string; status: string; enqueuedAt: string; expiresAt?: string; consumedAt?: string; consumer?: string; sender?: string; content?: string; }
interface QueueChannel { channelId: string; phoneNumber: string; queueId: string; senderPattern: string; keywordPatterns: string[]; codeRegex?: string | null; ttlSeconds: number; deviceId?: string | null; }
const apiBase = "";
const formatDate = (value?: string) => value ? new Date(value).toLocaleString("zh-CN") : "-";
const normalizeQueueName = (value: string) => value.trim().toLocaleLowerCase();

export function ChannelPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const activePath = ["/processes", "/task-plans", "/agents", "/shops", "/downloads"].includes(location.pathname) ? location.pathname : location.pathname === "/access-keys" ? "/access-keys" : "/queues";
  const [narrowLayout, setNarrowLayout] = useState(false);
  const [siderCollapsed, setSiderCollapsed] = useState(false);
  const [queues, setQueues] = useState<Queue[]>([]);
  const [queuesLoading, setQueuesLoading] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [messages, setMessages] = useState<QueueMessage[]>([]);
  const [messageTotal, setMessageTotal] = useState(0);
  const [messagePage, setMessagePage] = useState(1);
  const [channels, setChannels] = useState<QueueChannel[]>([]);
  const [form] = Form.useForm<QueueForm>();
  const [messageApi, contextHolder] = message.useMessage();
  const selected = queues.find((queue) => queue.queueId === selectedId) ?? null;
  async function loadQueues(keyword = "") {
    if (typeof fetch === "undefined") return;
    const query = keyword.trim() ? "?keyword=" + encodeURIComponent(keyword.trim()) : "";
    setQueuesLoading(true);
    try {
      const response = await fetch(apiBase + "/api/v1/otp/queues" + query);
      if (!response.ok) throw new Error("QUEUE_LIST_FAILED");
      const payload = await response.json();
      setQueues(Array.isArray(payload.items) ? payload.items : []);
    } catch {
      setQueues([]);
    } finally {
      setQueuesLoading(false);
    }
  }
  useEffect(() => { loadQueues(); }, []);
  function loadMessages(queueId: string, page = 1) {
    if (typeof fetch === "undefined") return;
    fetch(apiBase + "/api/v1/otp/queues/" + queueId + "/messages?page=" + page + "&pageSize=10").then((response) => response.ok ? response.json() : Promise.reject()).then((payload) => { setMessages(Array.isArray(payload.items) ? payload.items : []); setMessageTotal(Number(payload.total ?? 0)); }).catch(() => { setMessages([]); setMessageTotal(0); });
  }
  function loadChannels(queueId: string) {
    setChannels([]);
    if (typeof fetch === "undefined") return;
    fetch(apiBase + "/api/v1/otp/queues/" + queueId + "/channels").then((response) => response.ok ? response.json() : Promise.reject()).then((payload) => { setChannels(Array.isArray(payload.items) ? payload.items : []); }).catch(() => { setChannels([]); });
  }
  async function resetMessages(queueId: string) {
    try {
      const response = await fetch(apiBase + "/api/v1/otp/queues/" + queueId + "/messages/reset", { method: "POST" });
      if (!response.ok) throw new Error("QUEUE_MESSAGE_RESET_FAILED");
      const payload = await response.json();
      messageApi.success("已重置 " + Number(payload?.resetCount ?? 0) + " 条未消费消息");
      loadMessages(queueId, messagePage);
      loadQueues(search);
    } catch {
      messageApi.error("重置失败，请稍后重试");
    }
  }
  function openDetail(queue: Queue) { setSelectedId(queue.queueId); setDetailOpen(true); setMessagePage(1); setMessages([]); setMessageTotal(0); loadMessages(queue.queueId); loadChannels(queue.queueId); }
  function openCreate() { setSelectedId(null); setEditingId(null); form.resetFields(); form.setFieldsValue({ consumeOrder: "FIFO", messageTtlMinutes: 5 }); setFormOpen(true); }
  function openEdit(queue: Queue) { setSelectedId(queue.queueId); setEditingId(queue.queueId); form.setFieldsValue({ queueName: queue.queueName, consumeOrder: queue.consumeOrder, messageTtlMinutes: queue.messageTtlMinutes, remark: queue.remark }); setFormOpen(true); }
  async function save(values: QueueForm) {
    const payload = { queueName: values.queueName, consumeOrder: values.consumeOrder, messageTtlMinutes: values.messageTtlMinutes, remark: values.remark || "" };
    const path = apiBase + "/api/v1/otp/queues" + (editingId ? "/" + editingId : "");
    try {
      const response = typeof fetch === "undefined" ? null : await fetch(path, { method: editingId ? "PATCH" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (response && !response.ok) {
        let code: string | undefined;
        try { code = (await response.json()).code; } catch { /* non-JSON body */ }
        if (response.status === 409 && code === "QUEUE_NAME_EXISTS") {
          form.setFields([{ name: "queueName", errors: [mapOtpError("QUEUE_NAME_EXISTS")] }]);
          return;
        }
        messageApi.error(mapOtpError(code, "保存失败，请稍后重试"));
        return;
      }
      const result = response ? await response.json() : null;
      const queue: Queue = result?.queueId ? result : { queueId: editingId || "queue-" + Date.now(), queueName: values.queueName, pendingCount: selected?.pendingCount || 0, consumedCount: selected?.consumedCount || 0, consumeOrder: values.consumeOrder, messageTtlMinutes: values.messageTtlMinutes, remark: values.remark || "", createdAt: new Date().toISOString() };
      if (result?.queueId) loadQueues(search); else setQueues((items) => editingId ? items.map((item) => item.queueId === editingId ? { ...item, ...queue } : item) : [queue, ...items]);
      setFormOpen(false); messageApi.success(editingId ? "队列配置已保存" : "队列已创建");
    } catch { messageApi.error("保存失败，请稍后重试"); }
  }
  async function remove(queue: Queue) {
    try {
      if (typeof fetch !== "undefined") {
        const response = await fetch(apiBase + "/api/v1/otp/queues/" + queue.queueId, { method: "DELETE" });
        if (!response.ok) { messageApi.error(await readApiError(response, "删除失败，请稍后重试")); return; }
        loadQueues(search);
      } else setQueues((items) => items.filter((item) => item.queueId !== queue.queueId));
      setDetailOpen(false); messageApi.success("队列已删除");
    } catch { messageApi.error("删除失败，请稍后重试"); }
  }
  function compactQueueActions(queue: Queue) {
    return <Dropdown
      trigger={["click"]}
      menu={{
        items: [{ key: "detail", label: "详情" }, { key: "edit", label: "编辑" }, { key: "delete", label: "删除", danger: true }],
        onClick: ({ key }) => {
          if (key === "detail") openDetail(queue);
          if (key === "edit") openEdit(queue);
          if (key === "delete") Modal.confirm({ title: "确认删除此队列？", onOk: () => remove(queue) });
        },
      }}
    >
      <Button type="text" className="more-actions" aria-label="更多操作"><span aria-hidden="true">...</span></Button>
    </Dropdown>;
  }
  const queueColumns: TableProps<Queue>["columns"] = [
    { title: "队列 ID", dataIndex: "queueId", width: "24%", render: (id: string) => <Tooltip title={id}><span className="queue-id-cell">{id}</span></Tooltip> },
    { title: "队列名称", dataIndex: "queueName", width: "15%", ellipsis: true, render: (name: string, queue) => <Button type="link" className="queue-name-link" onClick={() => openDetail(queue)}>{name}</Button> },
    { title: "待消费", dataIndex: "pendingCount", width: "6%", align: "right", className: "queue-secondary-md", onHeaderCell: () => ({ className: "queue-secondary-md" }) }, { title: "已消费", dataIndex: "consumedCount", width: "6%", align: "right", className: "queue-secondary-md", onHeaderCell: () => ({ className: "queue-secondary-md" }) },
    { title: "消费顺序", dataIndex: "consumeOrder", width: "10%", className: "queue-secondary-lg", onHeaderCell: () => ({ className: "queue-secondary-lg" }), render: (order: string) => order === "FIFO" ? "先进先出" : "后进先出" },
    { title: "消息失效时长（分钟）", dataIndex: "messageTtlMinutes", width: "13%", align: "right", className: "queue-secondary-lg", onHeaderCell: () => ({ className: "queue-secondary-lg" }) }, { title: "备注", dataIndex: "remark", width: "8%", ellipsis: true, className: "queue-secondary-lg", onHeaderCell: () => ({ className: "queue-secondary-lg" }), render: (value: string) => value ? <Tooltip title={value}><span className="remark-cell">{value}</span></Tooltip> : "-" },
    { title: "操作", key: "actions", width: "18%", render: (_, queue) => <><Space size={4} className="queue-actions desktop-row-actions"><Button type="link" onClick={() => openDetail(queue)}>详情</Button><Button type="link" onClick={() => openEdit(queue)}>编辑</Button><Popconfirm title="确认删除此队列？" onConfirm={() => remove(queue)}><Button type="link" danger>删除</Button></Popconfirm></Space><span className="mobile-row-actions">{compactQueueActions(queue)}</span></> },
  ];
  const channelColumns: TableProps<QueueChannel>["columns"] = [
    { title: "通道 ID", dataIndex: "channelId", width: 180 },
    { title: "手机号", dataIndex: "phoneNumber", render: (value: string) => value || "-" },
    { title: "设备", dataIndex: "deviceId", render: (value?: string | null) => value || "-" },
    { title: "发送方匹配", dataIndex: "senderPattern" },
    { title: "关键字", dataIndex: "keywordPatterns", render: (value: string[]) => Array.isArray(value) ? value.join("、") : "-" },
    { title: "有效期（秒）", dataIndex: "ttlSeconds", align: "right" },
  ];
  const messageColumns: TableProps<QueueMessage>["columns"] = [
    { title: "消息 ID", dataIndex: "messageId", width: 180 }, { title: "通道 ID", dataIndex: "channelId", width: 160, render: (value?: string) => value || "-" }, { title: "状态", dataIndex: "status", render: (value: string) => <Tag color={value === "CONSUMED" ? "success" : value === "EXPIRED" ? "default" : "processing"}>{value}</Tag> },
    { title: "入队时间", dataIndex: "enqueuedAt", render: formatDate }, { title: "失效时间", dataIndex: "expiresAt", render: formatDate }, { title: "消费时间", dataIndex: "consumedAt", render: formatDate }, { title: "消费者", dataIndex: "consumer", render: (value?: string) => value || "-" }, { title: "发送方", dataIndex: "sender", render: (value?: string) => value || "-" }, { title: "消息内容", dataIndex: "content", ellipsis: true },
  ];
  return <AntApp>
    {contextHolder}
    <Layout className="app-shell">
      <Sider breakpoint="lg" collapsedWidth="0" collapsed={siderCollapsed} onBreakpoint={(broken) => { setNarrowLayout(broken); setSiderCollapsed(broken); }} onCollapse={setSiderCollapsed}>
        <div className="brand"><img className="brand-icon" src="/rpa-icon.svg" alt="" />RPA 控制台</div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[activePath]}
          onClick={({ key }) => { navigate(String(key)); if (narrowLayout) setSiderCollapsed(true); }}
          items={[{ key: "/queues", label: "队列管理" }, { key: "/access-keys", label: "AK/SK 管理" }, { key: "/processes", label: "流程管理" }, { key: "/task-plans", label: "任务计划" }, { key: "/agents", label: "机器人管理" }, { key: "/shops", label: "店铺账号管理" }, { key: "/downloads", label: "客户端安装包" }]}
        />
      </Sider>
      <Layout>
        <Routes>
          <Route path="/rpa" element={<Navigate to="/processes" replace />} />
          <Route path="/rpa/processes" element={<Navigate to="/processes" replace />} />
          <Route path="/rpa/plans" element={<Navigate to="/task-plans" replace />} />
          <Route path="/rpa/executions" element={<Navigate to="/task-plans" replace />} />
          <Route path="/rpa/agents" element={<Navigate to="/agents" replace />} />
          <Route path="/processes" element={<RpaMvpPage section="processes" />} />
          <Route path="/task-plans" element={<RpaMvpPage section="plans" />} />
          <Route path="/executions" element={<Navigate to="/task-plans" replace />} />
          <Route path="/agents" element={<RpaMvpPage section="agents" />} />
          <Route path="/shops" element={<ShopManagementPage />} />
          <Route path="/downloads" element={<ClientDownloadsPage />} />
          <Route path="/access-keys" element={<Suspense fallback={<div className="route-loading"><Spin /></div>}><AccessKeyManager /></Suspense>} />
          <Route path="/queues" element={<>
            <Header className="topbar">
              <div><Typography.Title level={4}>队列管理</Typography.Title><Typography.Text type="secondary">配置消息队列与消费策略</Typography.Text></div>
              <Button type="primary" onClick={openCreate}>新增队列</Button>
            </Header>
            <Content className="content-area">
              <div className="stats">
                <Card><Statistic title="全部队列" value={queues.length} /></Card>
                <Card><Statistic title="待消费消息" value={queues.reduce((sum, q) => sum + q.pendingCount, 0)} /></Card>
                <Card><Statistic title="已消费消息" value={queues.reduce((sum, q) => sum + q.consumedCount, 0)} /></Card>
              </div>
              <Card className="table-card">
                <div className="table-toolbar"><Input.Search allowClear enterButton="搜索" placeholder="搜索队列名称或 ID" value={search} onChange={(event) => setSearch(event.target.value)} onSearch={loadQueues} /><Button onClick={() => { setSearch(""); loadQueues(""); }}>重置</Button></div>
                <Table className="queue-table" rowKey="queueId" columns={queueColumns} dataSource={queues} loading={queuesLoading} tableLayout="fixed" pagination={{ pageSize: 8, showTotal: (total) => "共 " + total + " 条" }} />
              </Card>
            </Content>
          </>} />
          <Route path="*" element={<Navigate to="/queues" replace />} />
        </Routes>
      </Layout>
    </Layout>
    <Modal title={selected ? "队列详情：" + selected.queueName : "队列详情"} open={detailOpen} onCancel={() => setDetailOpen(false)} footer={null} width={1100} destroyOnHidden>
      {selected && <><Descriptions bordered column={{ xs: 1, sm: 2 }} items={[{ key: "id", label: "队列 ID", children: selected.queueId }, { key: "name", label: "队列名称", children: selected.queueName }, { key: "pending", label: "待消费", children: selected.pendingCount }, { key: "consumed", label: "已消费", children: selected.consumedCount }, { key: "order", label: "消费顺序", children: selected.consumeOrder === "FIFO" ? "先进先出" : "后进先出" }, { key: "ttl", label: "消息失效时长", children: selected.messageTtlMinutes + " 分钟" }, { key: "remark", label: "备注", children: selected.remark || "-" }]} /><Typography.Title level={5} className="message-title">关联通道</Typography.Title><Table rowKey="channelId" columns={channelColumns} dataSource={channels} scroll={{ x: 900 }} locale={{ emptyText: "暂无关联通道" }} pagination={false} size="small" /><div className="message-header" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, margin: "16px 0 8px" }}><Typography.Title level={5} className="message-title" style={{ margin: 0 }}>消息列表</Typography.Title><Popconfirm title="重置未消费消息" description={"将把该队列下 " + (selected?.pendingCount ?? 0) + " 条待消费消息标记为已消费，正在等待验证码的任务会失败。"} okText="确认重置" cancelText="取消" disabled={!selected?.pendingCount} onConfirm={() => selected && resetMessages(selected.queueId)}><Button size="small" danger disabled={!selected?.pendingCount}>重置未消费消息</Button></Popconfirm></div><Table rowKey="messageId" columns={messageColumns} dataSource={messages} scroll={{ x: 1000 }} locale={{ emptyText: "暂无消息" }} pagination={{ current: messagePage, pageSize: 10, total: messageTotal, onChange: (page) => { setMessagePage(page); loadMessages(selected.queueId, page); } }} /></>}
    </Modal>
    <Modal title={editingId ? "编辑队列" : "新增队列"} open={formOpen} onCancel={() => setFormOpen(false)} onOk={() => form.submit()} okText="保存" cancelText="取消" destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={save}>
        <Form.Item label="队列名称" name="queueName" rules={[{ required: true, message: "请输入队列名称" }, { validator: (_, value: string) => { const normalized = normalizeQueueName(value || ""); const duplicate = queues.some((queue) => queue.queueId !== editingId && normalizeQueueName(queue.queueName) === normalized); return duplicate ? Promise.reject(new Error("队列名称已存在")) : Promise.resolve(); } }]}><Input placeholder="例如：拼多多验证码" /></Form.Item>
        <Form.Item label="消费顺序" name="consumeOrder" rules={[{ required: true }]}><Select options={[{ value: "FIFO", label: "先进先出（FIFO）" }, { value: "LIFO", label: "后进先出（LIFO）" }]} /></Form.Item>
        <Form.Item label="消息失效时长（分钟）" name="messageTtlMinutes" extra="消息进入队列后超过此时长将自动失效" rules={[{ required: true, message: "请输入消息失效时长" }]}><InputNumber min={1} max={10080} precision={0} style={{ width: "100%" }} /></Form.Item>
        <Form.Item label="备注" name="remark"><Input.TextArea rows={3} placeholder="填写队列用途或其他说明" /></Form.Item>
      </Form>
    </Modal>
  </AntApp>;
}
