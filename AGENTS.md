# 项目工程规范

本文件是仓库级开发基线。产品设计细节以 `docs/rpa-platform/` 对应分册为准；实现、测试和评审必须同时满足本文件与具体分册。新增能力或改变既有语义时，先更新设计文档，再修改代码。

## Web 结构规范

- 使用 React + TypeScript + Ant Design + React Router。
- RPA 菜单固定为 `/processes`、`/task-plans`、`/executions`、`/agents`；队列和 AK/SK 保持独立菜单。
- 统一使用 `Sider + Header + Content` 外壳。页面标题、说明和主要新增动作放在 Header 右侧；Content 放统计、筛选和表格。
- 流程列表操作为“编辑、详情、删除”，不提供流程级启停按钮。流程状态由版本状态派生：存在 `PUBLISHED` 版本为“启动”，否则为“禁用”。版本启停和删除在流程详情中完成。
- Modal 的 `okText`、`cancelText` 必须显式设置为中文；错误统一使用中文错误码映射和 message toast。

## API 设计规范

- 路径使用 `/api/v1`，资源名复数，JSON 使用 camelCase，数据库字段使用 snake_case。
- 写操作校验用户名、业务状态并写审计；重复请求使用 `X-Request-Id` 或唯一约束保证幂等。
- 流程新增必须同时提交首个版本 ZIP；服务端校验 `rpa.yaml`、入口、lock 文件和 `schemas/result.json` 后上传 COS 并发布。
- 禁止创建没有版本的空流程；旧的 `POST /api/v1/processes` 只返回 `PACKAGE_REQUIRED`，新流程统一使用 `POST /api/v1/processes/with-version`。
- Web 新增流程必须先上传并解析 ZIP，`code/version/name/description/owner` 以包内 `rpa.yaml` 为首建事实来源；兼容字段只能在 manifest 缺少可选值时补齐，不能覆盖包内值。
- 流程版本只有 `PUBLISHED`、`RETIRED`。版本状态编辑和删除由版本接口完成；删除最后一个版本时服务端删除流程。
- 计划创建时绑定当时最新的 `PUBLISHED` 版本，后续发布新版本不改变已有计划绑定。
- 错误响应至少包含稳定 `code`，并同步登记到 API 契约文档。
- 流程开发必须提供可直接执行的 `rpa-process` CLI；CLI 至少支持包校验和“使用包创建流程并发布首版本”。未安装时使用 `python scripts/rpa-process.py` 源码入口。

## 数据库规范

- MySQL/MariaDB 使用 `utf8mb4`、`utf8mb4_unicode_ci`、UTC `DATETIME(6)`；主键由应用生成 26 位 ULID。
- MVP 不创建物理外键；关联由 Repository/Application Service 在事务内校验。
- 长度大于 64 的字符串列不直接建立索引；唯一/快速查询使用 SHA-256 `CHAR(64)` 哈希列。
- `created_by` 等操作者字段保存用户名快照。新增字段必须带中文 `COMMENT`，同步 SQLAlchemy schema、迁移、ER 图和字段说明。

## 配置规范

- 开发、测试、预发布、生产统一使用腾讯云 COS，不因环境切换回本地文件存储。
- 数据库、COS、Scheduler 和连接池配置统一从 Nacos YAML 读取；真实密钥不得提交仓库。
- `artifact_prefix`、`execution_prefix` 是 COS object key 前缀，默认分别为 `artifacts/`、`executions/`。
- Kubernetes 只注入 Nacos 地址、namespace、group、data ID 和认证 Secret。
- 单元测试显式使用 `RPA_CONFIG_SOURCE=env` 和隔离 SQLite；真实数据库测试显式启用 Nacos/live 标记。

## 变更与验证

- 设计变更至少同步术语/契约、总体架构、Web、后端、数据库、API 和 MVP 文档中受影响章节。
- 代码变更必须补充对应测试，并运行 API、Agent、Web 测试和 Web 构建。
- 目标态能力必须明确标注为后续扩展，不得覆盖当前 MVP 事实。
