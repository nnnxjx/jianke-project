# 09. 部署、运维、安全与测试设计

## 1. 环境

| 环境 | 用途 | 数据 |
|---|---|---|
| local | 开发和单元测试 | 隔离数据库，COS 测试前缀/凭据 |
| test | 自动化和联调 | 独立租户、测试 COS bucket |
| staging | 发布候选验证 | 脱敏业务数据、真实 COS 沙箱 |
| production | 生产 | 独立数据库、私有 COS、完整审计 |

所有环境均使用 COS；环境差异只通过 Nacos 中的 bucket、prefix、endpoint 和凭据引用区分，不在代码中切换 LocalStorage。

## 2. 部署

服务端容器：API、Realtime、Scheduler、Worker。运行配置统一从 Nacos YAML 加载；Kubernetes 只注入 Nacos 地址、命名空间、分组和 Data ID。启用 Nacos 认证时，用户名和密码通过 Secret 注入。COS 使用独立 bucket 或前缀：

当前 API 部署资产：

- `apps/api/Dockerfile`：以 `apps/api/` 为构建上下文构建 `rpa-platform-api` 镜像。
- `Jenkinsfile`：复用 `jianke-library@master` 的 `pythonCD` 流水线。
- `kubernetes/rpa-platform-api.yaml`：Deployment、Service、Ingress 和健康探针。

Nacos 启动参数：

```text
RPA_CONFIG_SOURCE=nacos
NACOS_SERVER_ADDRESSES=http://172.24.30.15:8848
NACOS_NAMESPACE=22e429e7-4764-4f69-89ab-e597da783169
NACOS_GROUP=jk-mall
NACOS_DATA_ID=rpa-platform-api
```

Nacos YAML 至少包含 `database.host`、`database.port`、`database.name`、`database.username` 和 `database.password`；连接池参数使用 `pool_size`、`max_overflow`、`pool_recycle_seconds`。

```text
cos://rpa-prod/
  artifacts/{tenant}/{process}/{version}/{sha256}.zip
  executions/{tenant}/{execution}/{type}/{file}
  logs/{tenant}/{yyyy}/{mm}/{execution}.ndjson.gz
```

Agent 通过签名下载 URL 只读 artifacts，执行附件通过短期上传 URL 写 executions；Web 不直接获得 COS 长期密钥。

## 3. 监控和告警

指标：API 延迟/错误、Scheduler 延迟、队列长度、lease 过期、Agent 在线率、环境安装耗时、日志 spool、COS 失败、OTP 投递和匹配。

告警：

- 计划触发延迟 > 60 秒。
- 队列任务超过阈值。
- Agent 离线超过配置时间。
- `FAILED/AGENT_LEASE_EXPIRED` 比例异常。
- OTP 过期率或匹配延迟异常。
- COS 下载/上传连续失败。

所有日志带 `trace_id`、`tenant_id`、`execution_id`（可用时）。

## 4. 安全基线

- 服务端默认使用 TLS 1.2+、HSTS、短期 Token 和刷新轮换。桌面 Agent 默认兼容 HTTP 部署（包括生产）；HTTP 下绑定码和设备 Token 明文传输，生产部署建议使用 HTTPS。Agent 不得静默降级或绕过无效 HTTPS 证书。
- COS 私有、STS 最小权限、下载/上传 URL 短期有效。
- 流程包签名和 SHA-256，禁止运行未发布或哈希不一致制品。
- Web 防 CSRF、XSS、CSP、敏感字段不进入 URL。
- SQL 参数化，租户条件自动注入，审计不可修改。
- Agent 禁止任意 shell，Tauri capability 最小化。
- Android 使用 Keystore、加密 Room、设备可撤销。
- OTP 明文不落日志、COS、数据库普通字段或 Agent。

## 5. 备份与灾备

- MySQL 每日全量、binlog 持续归档，目标 RPO 15 分钟、RTO 2 小时。
- COS 开启版本、生命周期和跨区域复制（按成本选择）。
- Redis 不作为事实源，可丢失后重建通知。
- 每月恢复演练：数据库、COS、签名密钥和 Agent 下载链路。

## 6. 测试分层

### 单元测试

- 版本策略解析、Cron 时区、参数 Schema、串并行闸门、错误分类、脱敏。
- 流程首版本一体化创建、版本状态驱动流程状态、最后版本删除联动和 COS 清理。
- OTP 匹配和消费事务使用内存 fake/数据库事务测试。

### 集成测试

- API + MySQL + Redis + COS adapter 测试替身；生产链路仍必须使用真实 COS 配置验证。
- 多 Scheduler 触发幂等。
- Agent claim/renew/log/complete fencing。
- SDK 直连 OTP，不经过 Agent。

### E2E

- React：发布流程 -> 新建最新版本计划 -> 立即执行 -> 任务日志。
- React：指定版本、定时计划、暂停、重试、配置错误。
- Agent：首次 venv、缓存复用、浏览器启动、取消和断网补报。
- Android：绑定、采集、outbox、恢复网络、设备撤销。
- OTP：当前两个执行竞争同一通道时只有一个活动 Session，第二个执行返回 `CHANNEL_BUSY`；本期改造后（本期已实施，MySQL live 已验证、真机待验证）同手机号不同 channel 竞争返回 `PHONE_BUSY`，不同手机号并行。

### 混沌和压力

- API 节点重启、Redis 重启、COS 5xx、网络抖动、Agent 进程崩溃。
- 100 个并行任务、多个串行任务公平性、日志高峰和长任务续租。
- OTP 大量重复上报、消息过期、消费竞争。

## 7. 发布流程

```mermaid
flowchart LR
    Commit[代码提交] --> CI[Lint/Test/Scan]
    CI --> Package[流程包构建 + lock + hash]
    Package --> Review[流程版本审核]
    Review --> Staging[Staging 部署]
    Staging --> E2E[E2E/回归]
    E2E --> Approve[生产审批]
    Approve --> Deploy[API/Worker/Web/Agent/Android 发布]
    Deploy --> Observe[指标观察]
    Observe --> Rollback[签名回滚/版本停用]
```

## 8. 验收清单

### 功能

- [ ] 流程和不可变版本发布。
- [ ] 计划可选指定版本/最新版本。
- [ ] 立即/定时触发和失火策略。
- [ ] 指定/自动 Agent 路由。
- [ ] SERIAL/PARALLEL 本地闸门。
- [ ] 实时日志、附件、结果和审计。
- [ ] Android OTP 上报，`rpa_sdk` 直接等待/消费。

### 稳定性

- [ ] 重复请求不重复任务。
- [ ] lease fencing 阻止旧 Agent 写入。
- [ ] 断网日志和结果补报。
- [ ] COS 下载校验和环境缓存原子安装。
- [ ] OTP 不串码、不重复消费。

### 安全

- [ ] RBAC 和租户隔离。
- [ ] 敏感字段脱敏和加密。
- [ ] Agent/Android 可撤销。
- [ ] 流程包、更新包和 COS 对象签名/哈希校验。
- [ ] 审计完整可检索。

## 9. 交付阶段

1. **阶段 0**：契约、数据库迁移、流程包模板、rpa_sdk fake server。
2. **阶段 1**：后端流程/计划/执行、React 核心页面、Tauri Agent 首次执行。
3. **阶段 2**：日志、COS、断网恢复、Android OTP、rpa_sdk OTP。
4. **阶段 3**：定时调度、自动路由、灰度更新、监控告警和生产压测。



## Agent 在线状态与租约恢复（2026-11-04）

Agent 默认每 5 秒在 run_cycle 起始处向中心发送心跳。`agent_device.status` 是最后一次上报状态，不代表实时在线；有效在线以 `last_seen_at` 距服务端 UTC 当前时间不超过 30 秒计算。Agent 列表 API 返回过期 ONLINE 为 OFFLINE，领取接口也必须拒绝过期心跳，避免孤儿 Agent 接新任务。Web Agent 页面每 5 秒刷新机器列表。

Tauri Agent 运行于当前登录 Windows 用户交互会话，以支持可见浏览器自动化；不是 Session 0 服务。自动启动复选框写入当前用户 Run 项，启动 watchdog 监护桌面进程；异常退出后自动重启，正常退出则停止。用户登出或关机后停止心跳。

Agent claim 成功即进入 `RUNNING`；已领取租约过期转 `FAILED/AGENT_LEASE_EXPIRED`，不重新排队、不自动重领。只有未领取的 `QUEUED` 执行可以再次 claim。claim 和回收写 `PLATFORM` 日志。

桌面 Agent 自动启动使用当前用户 Run 项；开启后启动 watchdog 监护桌面进程，异常退出后自动重启，正常退出则停止。服务端租约负责识别失联执行，Agent 重启后不重放已 claim 任务。

Agent 操作日志 V1 读写默认关闭。启用前须核对 Ingress、反代与服务直连。读写均使用禁用代理头改写的容器入口，只接受配置的实际网关对端。隔离测试覆盖 API，实际部署边界另行验收。详见 [Agent 操作日志 V1](25-agent-operation-log-v1.md)。
