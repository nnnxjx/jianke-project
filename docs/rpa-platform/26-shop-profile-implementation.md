# 店铺固定路由与共享Profile实施契约

2026-12-03开始实施。依据已确认的V3方案和逐项开发测试清单。本文件记录新增契约及实际状态；每个模块通过相应测试后才登记完成。现有已发布流程和任务不自动改写。

## 店铺身份与目录（DEV-01/02）

- 事实来源为Nacos `shop_directory` 配置指定的listShops，响应必须 `success: true` 且data为平台分组数组；每组platform/platformName/items，店铺含originType/shopName/channelCode。
- originType始终作为非空字符串，首尾去空白，保留前导零和大小写，最长128字符；全目录唯一。platform非空，最长32；shopName非空，最长256；channelCode可空字符串，最长128。不接受数字自动转字符串、不猜测名称匹配。重复/缺失/非法字段整个响应无效，不覆盖缓存。
- `GET /api/v1/shops?platform=tmall&keyword=...` 返回 `{items:[{originType,shopName,channelCode,platform,platformName}], fetchedAt, expiresAt}`；平台精确匹配，keyword匹配originType/名称（不区分大小写）；响应数组按platform/originType稳定排序。该接口只读，不创建本地店铺主数据。
- 配置未启用/缺URL/凭据返回503 SHOP_DIRECTORY_NOT_CONFIGURED；上游网络/业务/格式错误或已过期缓存刷新失败返回503 SHOP_DIRECTORY_UNAVAILABLE。HTTP错误正文和原异常不回显；不跟随重定向，避免向其他主机转发Basic认证。
- 成功缓存默认60秒，基于monotonic过期，并发刷新加锁；未过期使用缓存。失败不将缓存替换为空、不向调用方返回过期目录；之后可以重试恢复。成功且合法的空目录是合法结果，不自动删除已登记的运行资源。

```yaml
shop_directory:
  enabled: true
  url: http://service-gateway.internal.jianke.com/thirdPlatform/config/listShops
  username: <由Nacos提供>
  password: <由Nacos提供>
  timeout_seconds: 10
  cache_ttl_seconds: 60
```

普通测试显式env模式，提供对应RPA_SHOP_DIRECTORY_*环境变量；生产、开发、live从Nacos YAML读取。不将真实认证加入仓库。注入的测试HTTP客户端只能模拟上游网络边界；本系统代理通过真实FastAPI请求验证。

## 后续模块已确定的边界

- Web流程级配置路由策略，接口修改带username query和配置revision CAS；店铺固定+共享Profile联动，参数originType放任务顶层，由目录解析店名/平台。流程包只声明支持共享Profile和浏览器平台能力，旧包不静默启用。
- 新增shop_agent_binding和shop_browser_profile（origin_type_hash唯一），最小登录配置单独表。密码采用受控凭据引用或加密配置，原值不回显、不进入执行参数/快照/日志。凭据模式及授权发放接口在DEV-07开始前写入详细契约并测试。
- 首次按已绑定、未撤销Agent的QUEUED+RUNNING负载和ID排序，唯一约束解决并发。后续同店跨流程复用绑定Agent，离线/忙碌不转派。计划创建固定版本/策略；执行固定绑定代次和Profile/浏览器快照。
- Profile身份不含流程、版本、手机号或账号；一店一个Profile，规范目录位于Agent本机用户受控目录，可登记已有目录；Selenium和DrissionPage/独立RPA共用一个解析器及目录锁。目录占用报忙，不创建临时替代目录。
- 换机必须受控迁移并排空，旧机确认停止、新机登录核验后才提交；历史执行不改写。账号维护保留profileId，默认单一RPA登录身份。
- 公开测试边界：FastAPI HTTP/调度触发/claim、公开SDK Profile/浏览器入口、Web交互、流程公开入口/独立包、迁移执行入口；不以私有方法调用顺序替代行为测试。该边界与用户已批准的任务清单一致。

## DEV-03 数据契约

Migration 015增加三张表：shop_agent_binding（origin_type、SHA256唯一hash、Agent、ACTIVE/MIGRATING及revision、迁移ID/目标/开始时间、操作者/时间）；shop_browser_profile（origin_type/hash唯一、browser_type、generation、environment_revision、status、操作者/时间）；shop_login_config（origin_type/hash唯一、login_method、login_account、login_phone、otp_channel_id、revision、操作者/时间及password_ciphertext）。密码在页面录入后使用Nacos shop_credentials.encryption_key进行Fernet加密并保存数据库；不提供Nacos values/credentialRef旁路。

process增加routing_policy默认LEGACY（旧Web指定机器/SVC待分配语义兼容）、routing_config_json及routing_revision默认1。新Web配置可选LOAD_BALANCED/FIXED_AGENT/SHOP_AFFINITY。task_plan增加origin_type/profile_id、routing_policy默认LEGACY、shop_binding_id、binding_revision、routing_snapshot_json；task_execution同样增加这些字段并增加profile_generation和browser_snapshot_json。历史字段nullable，不补造历史快照。

origin_type VARCHAR(128)不直接建索引；hash CHAR(64)唯一。26位ID由应用生成真实ULID（后续新增资源使用该函数，不批量改写旧ID）；DATETIME(6) UTC、中文COMMENT、utf8mb4_unicode_ci、无物理外键。迁移对单列检查保证断点/重复执行幂等；独立015回退必须暂停/排空新功能且确认引用为空，再删除本次新增列/表。正式回退脚本只对015对象操作，不能drop已有业务表。

2026-12-07 手工发布包：`apps/api/migrations/releases/20261207_shop_profile/` 提供与015一致的增量SQL、只读核对SQL和执行说明。增量脚本以information_schema检查列/索引后执行DDL，允许重跑或从中断处补齐；同时兼容早期015已经建表但尚无password_ciphertext的情况。已存在对象只按名称跳过，不自动纠正其类型或索引定义，部署后须核对结构。此包只包含店铺/Profile模块，不替代历史012～014迁移或初始化SQL，不写入原业务库。

```mermaid
erDiagram
  SHOP_AGENT_BINDING }o--|| AGENT_DEVICE : targets
  SHOP_AGENT_BINDING ||--o| SHOP_BROWSER_PROFILE : same_origin_type_hash
  SHOP_AGENT_BINDING ||--o| SHOP_LOGIN_CONFIG : same_origin_type_hash
  TASK_PLAN }o--o| SHOP_AGENT_BINDING : references
  TASK_EXECUTION }o--o| SHOP_BROWSER_PROFILE : snapshots
```

## 实施状态

DEV-01：身份、策略、Profile和公开测试边界已按本会话确认；目录契约冻结。其余模块仍需逐项实现与测试。本文不是全量上线完成声明。

## DEV-04 公共Profile规格

平台spec含 `managedProfile:true, profileId, originType, browserType, generation, environmentRevision, serviceScope`。profileId为26位ULID，代次正整数；serviceScope为中心服务HTTP(S) URL去尾斜杠标识，按SHA256隔离目录。SDK profiles.session(spec, root=None) 使用本机受控根目录，生成 `<root>/<scopeHash>/browser-profiles/<profileId>/g<generation>-e<environmentRevision>`；root默认LOCALAPPDATA/RpaAgent/profile-scopes，独立测试可显式临时根。

SDK读取RPA_BROWSER_SPEC_FILE；受管理模式拒绝流程覆盖browserType/profileDir。profiles.register_existing(spec,path,root=None)为显式维护入口，确认目录真实存在、未被浏览器/公共锁占用，原子写本机映射；不复制/合并目录。文件锁与browser.open共用同一`.rpa-profile.lock`并覆盖浏览器生命周期。spec校验服务域、原身份和浏览器/代次，映射不能因流程/手机号改变。SDK可返回绝对目录给Selenium，浏览器关闭后再释放；管理模式keepOpen=false缺省，主动保留时后续消费者仍检查真实进程占用。新注册的同一实际路径不得归属不同店铺或代次。

## DEV-05 路由HTTP契约

GET/PATCH `/api/v1/processes/{id}/routing`（PATCH query username，body policy/config/expectedRevision）读取/配置LEGACY、LOAD_BALANCED、FIXED_AGENT、SHOP_AFFINITY。SHOP_AFFINITY config必填platform和browserType（chrome/sincerely），共享Profile固定该浏览器。expectedRevision CAS防覆盖。启用时要求最新PUBLISHED manifest.browser.managedProfileSupported=true且supportedTypes含该类型，shopContext.platformCode匹配；创建任务时再次校验固定版本能力。

SHOP_AFFINITY创建请求必填originType，可选agentId。先校验版本/参数/输入文件再事务内锁流程、绑定、Agent：无绑定按未撤销已绑定Agent的QUEUED+RUNNING负载和ID排序；显式Agent可设首绑；已有绑定显式机器不一致返回SHOP_AGENT_CONFLICT。绑定唯一冲突用savepoint回退重读胜者。Profile与绑定同事务创建，失败不留半成品。新资源ID使用时间48位+随机80位的26字符ULID。

普通无策略旧流程保留LEGACY旧路径。新配置LOAD_BALANCED/FIXED_AGENT按对应策略，SHOP_AFFINITY计划固定策略/店铺/Profile/浏览器快照，后续process策略变化不改旧计划。无可选机器返回NO_AVAILABLE_AGENT，不制造未绑定亲和任务。claim校验绑定ACTIVE、未撤销目标、代次/profile代次一致；缺资源拒绝任意Agent兼容兜底。GET /api/v1/shop-agent-bindings只返回运行绑定和Profile资源，不返回登录配置或任意目录。

新增错误：ROUTING_REVISION_CHANGED、SHOP_AGENT_CONFLICT、SHOP_BINDING_MIGRATING、SHOP_BINDING_REVISION_CHANGED、SHOP_AGENT_UNAVAILABLE（409）；SHOP_IDENTITY_REQUIRED、SHOP_IDENTITY_INVALID、SHOP_PLATFORM_MISMATCH、SHOP_PROFILE_NOT_SUPPORTED、ROUTING_CONFIG_INVALID（422）；SHOP_NOT_FOUND（404）。目录错误沿用503。操作审计事件PROCESS_ROUTING_UPDATED、SHOP_AGENT_BOUND、SHOP_PROFILE_CREATED；原流程created_by/username规则不变。

## DEV-07 登录配置与凭据

2026-12-07 Web入口调整：新增独立“店铺账号管理”菜单 `/shops`，从机器人页面移出店铺登录配置、绑定与共享Profile管理。店铺选择器读取上游目录，与是否已创建绑定无关；展示加载态、按名称/标识搜索、成功空目录提示及中文错误/重试入口。SHOP_DIRECTORY_NOT_CONFIGURED提示补齐Nacos shop_directory，SHOP_DIRECTORY_UNAVAILABLE提示目录暂不可用；不得静默吞错或以绑定列表代替完整店铺目录。刷新重新请求目录及绑定，迟到响应不覆盖更新或卸载后的页面。无数据库及API契约改动。

GET/PUT /api/v1/shops/{originType}/login-config，PUT query username、expectedRevision CAS；字段loginMethod、loginAccount、loginPhone、otpChannelId及可选password。密码只能由店铺账号管理页录入，经Nacos `shop_credentials.encryption_key`（Fernet）加密后存入数据库 `password_ciphertext`；普通GET只返回hasPassword，不回显密文或明文。Nacos不配置values，接口不接受credentialRef。未配置密钥时拒绝密码写入。

2026-12-08 收敛凭据来源：统一由页面写入数据库密文，删除Nacos values/credentialRef读取路径及`shop_login_config.credential_ref`列。Migration 015保持历史不可变；Migration 016仅在credential_ref无非空数据时删除旧列，否则停止并要求先迁移凭据。dev在迁移前核验credential_ref非空记录为0、登录配置记录为0；Migration 016已应用，旧列已删除。Nacos values已移除并回读确认，Fernet encryption_key保留。

Migration 016手工包位于`apps/api/migrations/releases/20261208_shop_login_password_only/`。API启动前由部署迁移工具先检查旧引用记录；发现非空时停止，不丢弃外部密码引用。管理员须先在页面为对应店铺录入数据库密码密文，再重试迁移。

POST /api/v1/executions/{id}/shop-login-context以agentId/leaseToken/leaseGeneration核验当前RUNNING有效租约，且实际快照绑定该originType；仅此运行通道可获取账号密码及OTP配置。管理GET、任务参数、审计和普通日志不含密码。Agent写入本次临时login JSON并传RPA_SHOP_LOGIN_FILE，流程读取后不自行记录；使用后删除，崩溃清理由受控执行目录维护承担，不上传COS。未配置登录上下文时沿用已有流程输入；配置存在时与共享Profile身份一致，不允许Web参数替换成另一店铺。

## DEV-09 迁移与Profile维护

POST /api/v1/shop-agent-bindings/{id}/migrations 开始迁移（targetAgentId、expectedRevision、requestId）；POST .../{id}/migration-completions提交（migrationId、expectedRevision、oldEnvironmentStopped=true、targetLoginVerified=true），POST .../{id}/migration-cancellations取消。query username必填，锁定绑定；QUEUED/RUNNING排空前不得提交。迁移中阻止新任务/触发；成功更新绑定Agent及revision，Profile generation与environmentRevision递增（目标用户重新登录），同步既有亲和计划及其browser/routing快照；历史执行不变。重复同requestId开始复用migrationId，重复完成不重复递增。操作记录目标、操作者与确认信息，不把租约过期等价于旧机确认停止。


## 当前验证记录（2026-12-03）

目录HTTP代理、015迁移、公共Profile SDK/Rust上下文、固定路由、Web入口、登录配置租约读取、受控迁移及四流程适配已形成代码和自动化用例。Nacos数据库连接及独立临时库验证通过，COS独立key put/get/delete通过；上游只读目录本次为108家/12平台。两类测试流程在真实HTTP+独立MariaDB+真实COS+Python子进程+Chrome本地页面完成相同Profile复用及日志/终态回读。

这些结果不替代真实商家登录、已安装Tauri宿主两个真实Agent、Web实际浏览器对接API、旧生产目录登记及灰度；任务清单保留待验收。现有Nacos仅有database/storage/scheduler，尚无shop_directory、shop_credentials，配置模板见apps/api/config/nacos/shop-profile.example.yaml；本次未写Nacos或在原业务库执行迁移。代码启用之前须在测试发布环境补齐配置及运行015。

普通旧模式仍保留原取码入口，受管理的四流程统一调用SDK send_and_wait_code→acquire；不扫队列兜底。Windows Profile实际路径超过200字符明确拒绝；真机测试发现深层存储超MAX_PATH会导致浏览器启动但数据不落盘。Chrome和当前Sincerely本机可执行程序已用独立临时目录/本地页面验证存储保留和跨店隔离。

新增SHOP_DIRECTORY_IDENTITY_CHANGED表示已有任务显示名与权威目录变化，等待人工核对/重建计划，不在旧快照上静默改变店铺。新增REQUEST_ID_CONFLICT表示同请求ID被用于不同店铺/参数/调用用户名/指定机器或预览版本。


DEV-07补充：shop_login_config增加password_ciphertext（TEXT，中文COMMENT），仅用于Nacos Fernet key加密的登录密码；普通GET不回显。配置模板已提供，不自动替环境生成或覆盖长期密钥。店铺绑定GET增加agentName/agentStatus/receiveEnabled供等待原因展示。SCHEDULED/CRON因目录或迁移暂不可运行时保持待触发，不阻塞其他店铺计划；originType与现有parameters.shopName冲突在建绑定前拒绝。

Profile维护导出：GET /api/v1/shop-agent-bindings/{id}/profile-context?migrationTarget=false返回无密码/路径的managedProfile规格及目标agentId。migrationTarget=true只在MIGRATING时可用，返回预计下一代generation/environmentRevision供目标机维护登录。独立SDK维护脚本将配置的中心URL补为serviceScope，并要求当前机agentId等于响应目标，再登记已有目录；这不是新增任务租约或不受控本机命令接口。


## 店铺登录配置交互优化（2026-12-07）

登录配置入口改为全部店铺表格的行操作，支持搜索/平台筛选及未绑定店铺；按方式动态表单、已设密码显式修改、短信通道可搜索选择、读取失败禁保存与重试、保存成功刷新。摘要由GET /api/v1/shop-login-configs批量提供（originType/loginMethod/revision/hasPassword），机器迁移和Profile协议不变。

2026-12-08店铺目录筛选补充：新增全部/已配置/未配置筛选，默认已配置店铺优先且稳定保留同组上游顺序；摘要加载或错误时禁用状态筛选，未知状态不可被当作未配置。只改变Web呈现，无API/数据库修改。


## 登录方式精简与展示手机号（2026-12-07）

Web去除短信验证码登录及通道选择。PASSWORD增加选填展示手机号，保存/回显/清空复用loginPhone；运行PASSWORD上下文屏蔽手机号和OTP通道。历史SMS需用户明确改选后保存，不静默迁移。机器绑定与第三方绑定无变更。

## 店铺任务领取异常隔离

领取时以成功返回的店铺目录为准。店铺消失、平台或名称变化、绑定或 Profile 快照失效、绑定设备不可用时，当前执行转 FAILED 并写入 PLATFORM 事件 execution.shop_validation_failed。仅 SHOP_BINDING_MIGRATING 保留排队，Profile 未就绪及其他校验 ValueError 均失败，目录异常时暂停查询 5 秒。继续扫描同一 Agent 的后续任务，其他入口保持原校验契约。
