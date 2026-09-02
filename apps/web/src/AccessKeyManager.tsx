import { useEffect, useState } from "react";
import { Alert, Button, Card, Dropdown, Form, Grid, Input, Layout, Modal, Popconfirm, Space, Statistic, Table, Tag, Tooltip, Typography, message } from "antd";
import type { TableProps } from "antd";

const { Header, Content } = Layout;

interface AccessKeyRecord {
  credentialId: string;
  name: string;
  accessKey: string;
  remark: string;
  enabled: boolean;
  deviceCount: number;
  createdAt: string;
  updatedAt: string;
  lastUsedAt?: string;
}

interface AccessKeyForm {
  name: string;
  remark?: string;
}

interface GeneratedCredential {
  accessKey: string;
  secretKey: string;
}

const formatDate = (value?: string) => value ? new Date(value).toLocaleString("zh-CN") : "-";

export function AccessKeyManager() {
  const [items, setItems] = useState<AccessKeyRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<AccessKeyRecord | null>(null);
  const [generated, setGenerated] = useState<GeneratedCredential | null>(null);
  const [form] = Form.useForm<AccessKeyForm>();
  const [messageApi, contextHolder] = message.useMessage();
  const screens = Grid.useBreakpoint();
  const compact = !screens.md;
  const enabledCount = items.filter((item) => item.enabled).length;
  const clientCount = items.reduce((total, item) => total + item.deviceCount, 0);

  async function loadAccessKeys() {
    if (typeof fetch === "undefined") return;
    setLoading(true);
    try {
      const response = await fetch("/api/v1/access-keys");
      if (!response.ok) throw new Error("ACCESS_KEY_LIST_FAILED");
      const payload = await response.json();
      setItems(Array.isArray(payload.items) ? payload.items : []);
    } catch {
      messageApi.error("AK/SK 列表加载失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadAccessKeys(); }, []);

  function openCreate() {
    setEditing(null);
    form.resetFields();
    setFormOpen(true);
  }

  function openEdit(item: AccessKeyRecord) {
    setEditing(item);
    form.setFieldsValue({ name: item.name, remark: item.remark });
    setFormOpen(true);
  }

  async function save(values: AccessKeyForm) {
    const path = editing ? `/api/v1/access-keys/${editing.credentialId}` : "/api/v1/access-keys";
    try {
      const response = await fetch(path, {
        method: editing ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: values.name.trim(), remark: values.remark?.trim() || "" }),
      });
      if (!response.ok) throw new Error("ACCESS_KEY_SAVE_FAILED");
      const result = await response.json();
      setFormOpen(false);
      if (!editing) setGenerated({ accessKey: result.accessKey, secretKey: result.secretKey });
      messageApi.success(editing ? "AK/SK 配置已保存" : "AK/SK 已生成");
      await loadAccessKeys();
    } catch {
      messageApi.error("保存失败，请稍后重试");
    }
  }

  async function setEnabled(item: AccessKeyRecord, enabled: boolean) {
    try {
      const response = await fetch(`/api/v1/access-keys/${item.credentialId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      if (!response.ok) throw new Error("ACCESS_KEY_STATUS_FAILED");
      messageApi.success(enabled ? "AK/SK 已启用" : "AK/SK 已停用，关联 API 访问已撤销");
      await loadAccessKeys();
    } catch {
      messageApi.error("状态更新失败");
    }
  }

  async function rotate(item: AccessKeyRecord) {
    try {
      const response = await fetch(`/api/v1/access-keys/${item.credentialId}/rotate`, { method: "POST" });
      if (!response.ok) throw new Error("ACCESS_KEY_ROTATE_FAILED");
      const result = await response.json();
      setGenerated({ accessKey: result.accessKey, secretKey: result.secretKey });
      messageApi.success("SK 已重新生成");
      await loadAccessKeys();
    } catch {
      messageApi.error("重新生成失败");
    }
  }

  function compactActions(item: AccessKeyRecord) {
    return <Dropdown
      trigger={["click"]}
      menu={{
        items: [
          { key: "edit", label: "编辑" },
          { key: "toggle", label: item.enabled ? "停用" : "启用", danger: item.enabled },
          { key: "rotate", label: "重新生成 SK" },
        ],
        onClick: ({ key }) => {
          if (key === "edit") openEdit(item);
          if (key === "toggle") Modal.confirm({ title: item.enabled ? "停用后关联客户端将无法继续访问 API，确认停用？" : "确认启用？", onOk: () => setEnabled(item, !item.enabled) });
          if (key === "rotate") Modal.confirm({ title: "重新生成后旧 SK 将立即失效，确认继续？", onOk: () => rotate(item) });
        },
      }}
    >
      <Button type="text" className="more-actions" aria-label="更多操作"><span aria-hidden="true">...</span></Button>
    </Dropdown>;
  }

  const columns: TableProps<AccessKeyRecord>["columns"] = [
    { title: "名称", dataIndex: "name", width: compact ? "28%" : "16%", ellipsis: true },
    { title: "Access Key", dataIndex: "accessKey", width: compact ? "52%" : "25%", render: (value: string) => <Tooltip title={value}><Typography.Text className="access-key-cell" code copyable={!compact}>{value}</Typography.Text></Tooltip> },
    { title: "状态", dataIndex: "enabled", width: "8%", responsive: ["md"], render: (enabled: boolean) => <Tag color={enabled ? "success" : "default"}>{enabled ? "已启用" : "已停用"}</Tag> },
    { title: "关联客户端", dataIndex: "deviceCount", width: "9%", align: "right", responsive: ["lg"] },
    { title: "最后使用", dataIndex: "lastUsedAt", width: "14%", responsive: ["lg"], render: formatDate },
    { title: "备注", dataIndex: "remark", width: "10%", ellipsis: true, responsive: ["xl"], render: (value: string) => value ? <Tooltip title={value}><span className="remark-cell">{value}</span></Tooltip> : "-" },
    {
      title: "操作", key: "actions", width: compact ? "20%" : "18%", align: compact ? "center" : "left",
      render: (_, item) => compact ? compactActions(item) : <Space size={8} className="queue-actions">
        <Button type="link" onClick={() => openEdit(item)}>编辑</Button>
        <Popconfirm title={item.enabled ? "停用后关联客户端将无法继续访问 API，确认停用？" : "确认启用？"} onConfirm={() => setEnabled(item, !item.enabled)}>
          <Button type="link" danger={item.enabled}>{item.enabled ? "停用" : "启用"}</Button>
        </Popconfirm>
        <Popconfirm title="重新生成后旧 SK 将立即失效，确认继续？" onConfirm={() => rotate(item)}>
          <Button type="link">重新生成</Button>
        </Popconfirm>
      </Space>,
    },
  ];

  return <>
    {contextHolder}
    <Header className="topbar">
      <div><Typography.Title level={4}>AK/SK 管理</Typography.Title><Typography.Text type="secondary">管理 API 直连访问凭证</Typography.Text></div>
      <Button type="primary" onClick={openCreate}>生成 AK/SK</Button>
    </Header>
    <Content className="content-area">
      <div className="stats">
        <Card><Statistic title="全部凭证" value={items.length} /></Card>
        <Card><Statistic title="已启用凭证" value={enabledCount} /></Card>
        <Card><Statistic title="关联客户端" value={clientCount} /></Card>
      </div>
      <Card className="table-card">
        <Table className="queue-table access-key-table" rowKey="credentialId" columns={columns} dataSource={items} loading={loading} tableLayout="fixed" locale={{ emptyText: "暂无 AK/SK" }} pagination={{ pageSize: 10, showTotal: (total) => `共 ${total} 条` }} />
      </Card>
    </Content>
    <Modal title={editing ? "编辑 AK/SK" : "生成 AK/SK"} open={formOpen} onCancel={() => setFormOpen(false)} onOk={() => form.submit()} okText={editing ? "保存" : "生成"} cancelText="取消" destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={save}>
        <Form.Item label="名称" name="name" rules={[{ required: true, message: "请输入名称" }, { max: 128 }]}><Input placeholder="例如：生产环境 API 接入" /></Form.Item>
        <Form.Item label="备注" name="remark" rules={[{ max: 500 }]}><Input.TextArea rows={3} placeholder="填写使用范围或负责人" /></Form.Item>
      </Form>
    </Modal>
    <Modal title="AK/SK 已生成" open={Boolean(generated)} onCancel={() => setGenerated(null)} footer={<Button type="primary" onClick={() => setGenerated(null)}>我已保存</Button>} destroyOnHidden>
      <Alert type="warning" showIcon title="Secret Key 仅展示一次，请妥善保存" />
      <div className="credential-result"><Typography.Text type="secondary">Access Key</Typography.Text><Typography.Text code copyable>{generated?.accessKey}</Typography.Text><Typography.Text type="secondary">Secret Key</Typography.Text><Typography.Text code copyable>{generated?.secretKey}</Typography.Text></div>
    </Modal>
  </>;
}
