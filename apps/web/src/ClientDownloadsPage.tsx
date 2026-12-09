import { useEffect, useState } from "react";
import { Alert, Button, Card, Descriptions, Empty, Layout, Space, Spin, Typography } from "antd";

const { Header, Content } = Layout;
type Package = { fileName: string; sha256: string; sizeBytes: number; downloadUrl: string };
type DesktopRelease = { version: string; publishedAt?: string; packages: Partial<Record<"nsis" | "msi", Package>> };
type AndroidRelease = { version: string; publishedAt?: string; package: Package };

const formatSize = (size: number) => size < 1024 * 1024 ? `${Math.ceil(size / 1024)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`;

export function ClientDownloadsPage() {
  const [desktop, setDesktop] = useState<DesktopRelease>();
  const [android, setAndroid] = useState<AndroidRelease>();
  const [loading, setLoading] = useState(true);
  const [errors, setErrors] = useState<string[]>([]);

  useEffect(() => {
    let active = true;
    Promise.allSettled([
      fetch("/api/v1/android-otp/releases/latest").then(async (response) => response.ok ? response.json() : Promise.reject(new Error("Android OTP 安装包暂不可用"))),
      fetch("/api/v1/desktop-agent/releases/latest").then(async (response) => response.ok ? response.json() : Promise.reject(new Error("桌面机器人安装包暂不可用"))),
    ]).then(([otpResult, desktopResult]) => {
      if (!active) return;
      if (otpResult.status === "fulfilled") setAndroid(otpResult.value);
      else if (!String(otpResult.reason).includes("暂不可用")) setErrors((items) => [...items, "Android OTP 版本信息加载失败"]);
      if (desktopResult.status === "fulfilled") setDesktop(desktopResult.value);
      else if (!String(desktopResult.reason).includes("暂不可用")) setErrors((items) => [...items, "桌面机器人版本信息加载失败"]);
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const packageDetails = (item: Package) => <Descriptions size="small" column={1} items={[
    { key: "file", label: "文件", children: item.fileName },
    { key: "size", label: "大小", children: formatSize(item.sizeBytes) },
    { key: "sha", label: "SHA-256", children: <Typography.Text copyable={{ text: item.sha256 }} code>{item.sha256}</Typography.Text> },
  ]} />;

  return <>
    <Header className="topbar"><div><Typography.Title level={4}>客户端安装包</Typography.Title><Typography.Text type="secondary">查看版本说明并下载 Android OTP 与桌面机器人安装包</Typography.Text></div></Header>
    <Content className="content-area"><div className="rpa-page">
      {loading && <Spin />}
      {errors.map((error) => <Alert key={error} type="warning" showIcon message={error} />)}
      {!loading && <Space orientation="vertical" size={16} style={{ display: "flex" }}>
        {android && <Card title={`健客短信接收器 · Android OTP v${android.version}`} extra={<Button type="primary" href={android.package.downloadUrl} download>下载 APK</Button>}>
          <Typography.Paragraph>Android OTP 机器人用于采集符合规则的短信验证码，并通过绑定设备安全上报到指定队列，供流程 SDK 获取。</Typography.Paragraph>
          {packageDetails(android.package)}
        </Card>}
        {desktop && <Card title={`桌面机器人 v${desktop.version}`} extra={desktop.packages?.nsis && <Button type="primary" href={desktop.packages.nsis.downloadUrl} download>下载 EXE</Button>}>
          <Typography.Paragraph>桌面机器人运行在 Windows 登录用户会话中，负责领取任务、执行流程并回传状态与日志。</Typography.Paragraph>
          <Space orientation="vertical" size={12} style={{ display: "flex" }}>
            {desktop.packages?.nsis && <div><Space style={{ marginBottom: 8 }}><Typography.Text strong>Windows EXE 安装包</Typography.Text></Space>{packageDetails(desktop.packages.nsis)}</div>}
            {desktop.packages?.msi && <div><Space style={{ marginBottom: 8 }}><Typography.Text strong>Windows MSI 安装包</Typography.Text><Button href={desktop.packages.msi.downloadUrl} download>下载 MSI</Button></Space>{packageDetails(desktop.packages.msi)}</div>}
          </Space>
        </Card>}
        {!android && !desktop && errors.length === 0 && <Empty description="暂无可下载的客户端版本" />}
      </Space>}
    </div></Content>
  </>;
}
