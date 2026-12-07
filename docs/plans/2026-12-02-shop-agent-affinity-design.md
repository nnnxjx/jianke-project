# 店铺固定 Agent 与浏览器登录态复用方案

> 最新店铺来源及身份设计见[V3：复用外部店铺目录](2026-12-02-external-shop-profile-design.md)：不新增店铺主数据表，使用originType关联运行资源。

> 本文为V1讨论稿。2026-12-02依据“同一店铺跨流程/独立RPA共用Profile、Web配置策略、后续统一账号管理”补充了[V2方案](2026-12-02-shop-shared-profile-design.md)，V2为当前推荐方案。下文manifest决定路由、按账号生成Profile键及仅新增一表的设计均已由V2调整；原SQL仅作历史草案，不应直接实施。

状态：待评审，尚未实现。日期：2026-12-02（北京时间）。依据当前工作区与 develop 3a35ab6。本文为拟新增能力，不覆盖现行 MVP；评审采纳后先同步正式设计分册再开发。SQL 草案见仓库 outputs/2026-12-02-shop-affinity/schema-proposal.sql，仅供评审，不是可执行发布迁移。

## 1. 推荐方案与边界

采用“显式路由策略 + 首次选择 Agent 后持久绑定”，新增 shop_agent_binding 一张表，扩展 task_plan / task_execution。流程版本在 rpa.yaml 声明路由配置；计划固定当时的版本、参数与策略，发布新版本不改变已有计划。绑定跨流程/跨流程版本共享，不以 process_id 参与店铺身份键。

Hash 用于将店铺身份转为固定长度的唯一查询键，不用于每次按 Agent 数量取模。增加 Agent 不移动已有绑定；不自动负载再均衡或离线转派。

首期每个亲和任务只对应一个店铺身份。旧流程中 accounts 数组含多个店铺时，需拆成每店一个计划/执行后再开启该策略；不把一个多店执行绑定到多台 Agent。

固定机器不能保证不会出现业务平台风控，也不能让登录态永久有效。必须配合持久 Profile、同 Profile 互斥、登录后核对店铺、过期时重新登录。Profile 属于 Agent 所在 Windows 用户，机器重装或更换运行用户可能丢失本地登录态。

## 2. 路由策略和优先级

| routing.policy | 使用方式 | 分配行为 |
|---|---|---|
| LOAD_BALANCED | 版本缺省策略；未指定agentId | 沿用现有普通分配入口；普通选机规则与现有代码/AGENTS差异单独处理，不夹带变更 |
| FIXED_AGENT | LOAD_BALANCED请求显式传agentId后解析得到；也可manifest声明并要求请求传agentId | 指定机器，不建立店铺共享绑定 |
| SHOP_AFFINITY | manifest显式开启 | 解析店铺身份，查或建立唯一绑定，后续使用同一Agent |

SHOP_AFFINITY 不允许任务请求降级为 LOAD_BALANCED。显式 agentId 规则：无绑定时可指定为首次目标；已有绑定且一致则接受；不一致返回409 SHOP_AGENT_CONFLICT，要求走迁移操作。不允许静默覆盖绑定。

不开亲和策略时无需店铺字段。开启后缺少platform/店铺标识则返回422 SHOP_IDENTITY_REQUIRED，不静默退回普通分配。前端可以在“创建任务”中展示策略及原因，策略源为已绑定版本。

## 3. 流程声明及任务请求

建议manifest配置：

```yaml
routing:
  policy: SHOP_AFFINITY
  platformCode: tmall
  shopIdPointer: /shopId
  shopNamePointer: /shopName
  allowShopNameFallback: true
  accountKeyPointer: /accountKey

parameters:
  type: object
  required: [shopName, loginPhone]
  properties:
    shopId: {type: string, description: 稳定店铺ID，优先使用}
    shopName: {type: string, description: 店铺名称}
    accountKey: {type: string, description: 可选稳定账号标识，不填写密码或Token}
    loginPhone: {type: string, description: 登录手机号}
```

platformCode 为版本内已校验平台编码；命名可与现有流程保持一致，但同一业务平台必须统一。JSON Pointer 按RFC 6901解析，只从已验证的parameters读取；目标必须为非空字符串。shopIdPointer、accountKeyPointer可省略；指向可选字段时允许缺值。字符串Schema保持标准type，不增加自定义type。

shopId 优先；缺少ID且允许fallback时用shopName。店铺ID/名称去首尾空白并统一Unicode NFC，保留大小写和内部空格，不进行可能合并不同店铺的猜测。平台编码规范为约定小写枚举。规范化算法带版本号，升级算法不能自动改已有身份。

```text
canonicalIdentity = JSON(["v1", platformCode, "ID"或"NAME", normalizedShopValue])
shopKeyHash = SHA256(UTF8(canonicalIdentity))  # 64位小写hex
```

服务端根据manifest和入参计算，不信任调用方提交的hash/本地路径。原有parameters.shopName可以继续供业务使用，无需重复填写顶层shopName。若任务接口另外传路由身份则必须与参数一致，否则拒绝。

SVC/普通任务创建请求维持现有结构，示例：

```json
{
  "expectedVersionId": "01...",
  "parameters": {"shopId": "shop-123", "shopName": "旗舰店", "loginPhone": "<手机号>"},
  "browser": {"type": "sincerely", "headless": false}
}
```

此处仅展示受影响字段，Web仍传现有processId/name/triggerType等必填字段；SVC的username默认system约定不变，普通管理API仍用query username。

以NAME建立绑定后，改名或后来补ID都视为不同身份；不得自动猜测合并。上线前优先补齐稳定ID；历史身份改名/别名合并为后续显式迁移能力。显示名可更新，ID身份不随显示名变化。

## 4. 新增表及旧表扩展

### shop_agent_binding：新增1张表

| 字段 | 类型 | 用途 |
|---|---|---|
| id | CHAR(26) | 应用生成ULID主键 |
| shop_key_hash | CHAR(64) | 平台+店铺身份的SHA-256，唯一索引 |
| identity_version | SMALLINT | 规范化算法版本，首期1 |
| platform_code | VARCHAR(32) | 平台编码快照 |
| shop_identity_type | VARCHAR(16) | ID / NAME |
| shop_identity | VARCHAR(256) | 规范化店铺ID或名称，不直接建立索引 |
| shop_name | VARCHAR(256) | 店铺显示名称快照，不直接建立索引 |
| agent_id | VARCHAR(26) | 当前固定Agent，无物理外键 |
| status | VARCHAR(16) | ACTIVE / MIGRATING；迁移中禁止生成新亲和执行 |
| revision | BIGINT | 绑定代次，首次1，每次迁移加1 |
| migration_id | CHAR(26) NULL | 本轮迁移ULID，用于确认/取消操作幂等定位 |
| migration_target_agent_id | VARCHAR(26) NULL | 迁移中的目标Agent，完成前不替换agent_id |
| migration_started_at | DATETIME(6) NULL | 迁移开始时间UTC |
| created_by / updated_by | VARCHAR(128) | 操作用户名快照 |
| created_at / updated_at | DATETIME(6) | UTC时间 |

索引：PRIMARY KEY(id)、UNIQUE(shop_key_hash)、INDEX(agent_id,status)。不对长店铺名、用户名建立索引。表和列均含中文COMMENT，utf8mb4/utf8mb4_unicode_ci，不新增物理外键。

首期不单独创建店铺主数据表或绑定历史表。绑定是路由注册表，不承担完整店铺/凭据管理；历史迁移记录使用已有audit_event。

### task_plan：增加3个字段

| 字段 | 类型 | 用途 |
|---|---|---|
| routing_policy | VARCHAR(32) NOT NULL DEFAULT FIXED_AGENT | 老计划本来固定机器，历史回填此值保持不变 |
| shop_binding_id | VARCHAR(26) NULL | 亲和计划引用绑定记录，普通/指定机器计划为空 |
| routing_snapshot_json | JSON NULL | 平台/店铺身份/hash、选定策略及配置、Profile稳定键等计划快照；不存密码/Cookie |

现有agent_id保留为该计划当前的目标机器缓存；显式迁移时同步更新受影响亲和计划。它不是SHOP_AFFINITY的唯一权威，执行生成时仍锁定绑定重新确认。历史未绑定计划保持原空值，由既有分配流程处理。

### task_execution：增加5个字段

| 字段 | 类型 | 用途 |
|---|---|---|
| routing_policy | VARCHAR(32) NOT NULL DEFAULT FIXED_AGENT | 创建这次执行实际使用的策略 |
| shop_binding_id | VARCHAR(26) NULL | 此次执行引用的绑定 |
| binding_revision | BIGINT NULL | 此次分配绑定代次，claim再次校验 |
| routing_snapshot_json | JSON NULL | 店铺身份/hash/Profile键等本次不可变快照 |
| browser_snapshot_json | JSON NULL | 本次浏览器配置，避免历史/重跑随计划变化 |

新亲和执行创建时就写agent_id，处于QUEUED；亲和分支不进入普通自动分配的PENDING_ASSIGNMENT。无可绑定Agent时创建失败，不创建半成品计划。现有状态集合保持不变。

计划/执行增加shop_binding_id查询索引，支持迁移时检查引用。历史browser_snapshot_json为空可沿用现有兼容读取方式；不伪造历史发生时的浏览器快照。新执行均显式写快照。

```mermaid
erDiagram
  SHOP_AGENT_BINDING }o--|| AGENT_DEVICE : targets
  TASK_PLAN }o--o| SHOP_AGENT_BINDING : references
  TASK_EXECUTION }o--o| SHOP_AGENT_BINDING : snapshots
  TASK_PLAN ||--o{ TASK_EXECUTION : creates
```

图中关系为应用逻辑关联，不创建数据库物理外键。

## 5. 首次绑定及后续执行事务

1. 在事务中确认最新PUBLISHED与expectedVersionId、参数Schema、上传文件引用/上传用户名，再提取店铺身份；先完成校验再创建绑定。
2. 查询shop_key_hash并锁定绑定行。存在则检查status/Agent未撤销；离线、忙碌、暂停领取都不转派，任务仍绑定原机器排队。
3. 不存在时：优先用合法显式agentId；否则从已绑定且未撤销Agent中，按QUEUED+RUNNING数量升序、Agent ID稳定排序选一台。不因ONLINE/忙碌筛选；无候选返回NO_AVAILABLE_AGENT。这是新亲和分支的明确规则，区别于当前代码的普通异步分配实现。
4. 插入绑定，唯一约束保证同店唯一。并发插入失败时回滚到savepoint或重试整个事务，重新读取胜者；不得直接把失败者选择写入计划。显式agentId与胜者冲突按409处理。
5. 同一事务写计划、执行、审计和平台日志，写路由/浏览器快照和binding_revision。幂等请求重放直接返回原执行，不再次选机/绑定；复用requestId但内容冲突按契约拒绝。
6. Scheduler创建SCHEDULED/CRON执行走同一resolver和锁顺序（绑定→计划→执行），固定原流程版本/参数，但按当前显式迁移后的绑定代次执行。发布新流程版本不会改变既有计划策略。
7. Agent claim对亲和任务必须校验agent_id、binding_id/revision及绑定ACTIVE；绑定缺失、目标撤销或代次不一致时拒绝并留下可诊断原因，不走旧的“计划Agent不存在则任意领取”兼容分支。

已绑定Agent撤销：绑定保留，显示需要迁移，不自动删除重选。创建/触发返回或记录SHOP_AGENT_UNAVAILABLE，周期任务进入等待人工处理而非每轮制造失败执行；next_fire_at失败推进/恢复后补发按FIRE_ONCE明确处理并测试，避免扫描忙循环。

## 6. 机器迁移

绑定迁移改变长期登录环境，单独管理：

1. 操作者填写目标Agent、理由、expectedRevision，在绑定行锁下将ACTIVE切为MIGRATING。新建同店计划/触发被阻止；允许取消既有任务。
2. 必须没有QUEUED/RUNNING等未终结亲和执行后才能迁移。首期不自动搬迁队列；先取消/等待排空。并发创建与迁移使用同一绑定锁，防止检查后又创建执行。
3. 原机离线、旧执行租约过期仍可能残留业务进程。不能只凭FAILED认为原浏览器已停止；需人工确认停机/终止/隔离后再启用新机器，避免两台同时操作同一店铺。
4. 目标机验证运行用户、Profile目录及登录。状态保持MIGRATING时通过人工浏览器或专门维护步骤完成，不放行业务任务；不复制Cookie到服务端或COS。
5. 确认完成后事务内更新agent_id、revision+1、ACTIVE及所有该binding的计划agent_id缓存，写审计。旧执行保持原agent_id和快照，未来执行使用新代次。
6. 支持取消迁移恢复原绑定；目标机已有浏览器登录情况仍需重新确认。首期可通过同一受控维护接口由运维操作，不要求新增顶层菜单。

绑定显示名修改不触发迁移。更换店铺身份属于单独的身份迁移，不复用机器迁移接口。

## 7. 持久Profile才是登录复用的落点

建议稳定键：profileKey = SHA256(JSON(["v1", shopKeyHash, browserType, accountKey或"default"]))。跨流程复用同店Profile的前提是浏览器类型、Windows用户及账号相同。accountKey必须为稳定非敏感账号标识，手机号不能直接写目录名；缺省default表示单账号场景。

Agent解析为受控目录，例如 %LOCALAPPDATA%/RpaAgent/browser-profiles/<profileKey>/，不拼接任意请求路径、不随executionId或流程版本变化。执行临时目录、venv和Profile分离。

- Agent下发profileMode=named、profileKey和本地profileDir，经RPA_BROWSER_SPEC_FILE交给子进程。
- SDK/流程统一读取平台配置，优先级高于本地默认路径；亲和任务不允许浏览器参数改成ephemeral或另一店铺目录。
- 当前SDK browser.open不读取平台spec，Rust只透传browser JSON，部分流程各自生成目录；必须逐个适配并发布新版本，不能仅新增数据库表就宣称复用成立。
- 同Profile用OS进程锁+实际浏览器占用检查，持锁覆盖浏览器生命周期。Agent首期串行仍应加锁，应对多实例/本地手工启动；跨店Profile隔离。
- 运行结束释放本次进程/锁，保留登录目录。Profile清理为显式独立动作；普通缓存清理不得删登录态。
- 已有流程本地目录优先按映射登记继续使用或人工迁移；不得自动清空或同时启动占用该目录的另一个浏览器。特定Sincerely版本是否支持自定义目录须真实验证，失败阻止该流程开启亲和能力。
- 登录后核对目标店铺/账号；仅有Cookie不等于已登录目标店铺。后台内“切换店铺”与切换user-data是不同动作，不混用。

## 8. API与Web改动

现有接口扩展：包inspect/版本查询/SVC流程列表返回routing配置；POST /api/v1/task-plans与POST /svc/processes/{id}/tasks共用resolver；计划/执行详情返回策略、店铺、目标Agent、bindingRevision及可读等待原因；claim携带本次路由与浏览器快照。

建议新增管理接口（精确payload在实施前冻结）：

| 接口 | 用途 |
|---|---|
| GET /api/v1/shop-agent-bindings | 按平台/店铺/Agent查看绑定，店铺检索先规范化后hash查或分页过滤，不对长名称建索引 |
| GET /api/v1/shop-agent-bindings/{id} | 详情、机器在线情况、当前代次、活动任务数 |
| POST /api/v1/shop-agent-bindings/{id}/migration-starts | 开始迁移，传targetAgentId/expectedRevision/reason/requestId |
| POST /api/v1/shop-agent-bindings/{id}/migration-completions | 确认目标环境，排空检查并提交迁移 |
| POST /api/v1/shop-agent-bindings/{id}/migration-cancellations | 取消迁移，恢复原绑定 |

所有写管理接口query username必填，X-Request-Id或requestId与唯一约束保证幂等，actor保存用户名快照，网关认证边界不变。迁移开始时持久写migration_id、migration_target_agent_id、migration_started_at；完成/取消请求传migrationId与expectedRevision，锁定绑定后核对，不能只靠客户端记住目标。迁移完成后保留migration_id识别重复请求，清空目标和开始时间，结果及理由写audit_event；重复完成不重复递增revision，新的迁移生成新ID。首期无需单独迁移任务表。

建议错误码：SHOP_IDENTITY_REQUIRED(422)、SHOP_ROUTING_CONFIG_INVALID(422)、SHOP_AGENT_CONFLICT(409)、SHOP_AGENT_UNAVAILABLE(409)、SHOP_BINDING_MIGRATING(409)、SHOP_BINDING_REVISION_CHANGED(409)、SHOP_BINDING_ACTIVE_EXECUTIONS(409)、SHOP_PROFILE_NOT_SUPPORTED(422)。仅离线不作为UNAVAILABLE错误，显示排队等待原机器。

Web不新增顶层菜单：创建弹窗显示“按负载/指定机器/店铺固定”，亲和模式店铺字段为required或x-task-visible；已有绑定显示只读机器与在线/暂停情况。机器人管理页增加“店铺绑定”页签及迁移操作，Modal按钮中文。权限先沿用网关已有管理边界。

## 9. 需要改动的工程位置

| 模块 | 主要文件/目录 | 内容 |
|---|---|---|
| 包契约 | apps/api/app/rpa_platform/package.py、apps/process-cli/及其测试 | 校验routing、JSON Pointer及所指Schema；inspect回传配置；CLI校验一致 |
| 数据库 | apps/api/app/rpa_platform/schema.py、apps/api/migrations/、apps/api/scripts/migrate.py | 新绑定表、计划/执行列、索引、迁移执行/重复执行/回滚；现有编号重复，实际编号开发时确认 |
| 路由服务 | 建议apps/api/app/rpa_platform/routing.py，repository.py/api.py | 统一选机、并发绑定、普通/亲和分支、幂等与审计 |
| Scheduler/claim | scheduler.py、repository.py | 各触发方式共用resolver，迁移阻断、代次校验、关闭任意机器兜底 |
| Web | TaskPlanModal.tsx、RpaMvpPage.tsx、中文错误映射 | 店铺参数、策略显示、绑定与迁移管理、等待提示 |
| Rust Agent | src-tauri/src/execution.rs、agent.rs、commands.rs | 受控持久目录、Profile锁、快照透传、缓存清理保护和运行用户边界 |
| SDK | apps/rpa-sdk/src/rpa_sdk/browser.py | 读取可信平台spec、Profile优先级、锁/占用与生命周期回归 |
| 试点流程 | processes/tmall_sale、jd-health-create-dpage、douyin-sale、kuaishou-sale | 保留shopName业务校验，统一Profile输入和互斥，更新wheel/lock并发布新版本 |
| 文档 | 00/01/02/03/04/05/07/08、当前MVP、CLI/流程说明 | 术语、API错误码、ER/字段说明、运行/迁移验收；旧设计明确标为旧基线 |

## 10. 实施与验收

1. 契约/表设计：确认店铺ID来源、平台编码、单店任务、Profile账号粒度、策略及迁移方式；正式设计同步后再开发。
2. 服务端/迁移：实现新表、共同resolver与快照；验证同店并发首次绑定唯一、无候选无半成品、版本/参数/文件失败不产生孤立绑定。
3. Agent/SDK/试点：同店两类流程连续执行，目标机器和Profile一致；重新启动Agent/发布流程新版本后仍复用；跨店不串Cookie。
4. Web/运维：策略展示与迁移、离线等待、错误码、审计链路完成。
5. 全套门禁：API、Python Agent、Rust Agent、SDK、CLI、Web测试/Web构建；真实MySQL并发与迁移重复/回滚、真实Windows同店多次登录复用单独验收。

必测：不同平台同名店不冲突；同平台同店跨流程不分散；新增Agent不搬店；同店显式机器冲突；原机离线/暂停/忙碌不转派；撤销机器需迁移；同Profile并发受控；CRON创建与迁移并发；旧worker/旧代次claim失败；历史执行不变；无店铺参数的旧版本保持原路径。

现有数据升级：仅增列/表；旧计划routing_policy=FIXED_AGENT、binding_id为空，不批量创建绑定/改写旧版本/搬迁user-data。先单平台单店灰度，再发布其他流程新版本。回退前停止亲和计划、排空执行、关闭新建入口；不能直接删表/字段后让旧claim接管亲和任务。
