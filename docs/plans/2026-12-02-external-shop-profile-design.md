# V3：复用外部店铺目录，以originType共享Profile和固定Agent

日期：2026-12-02（北京时间）。状态：方案稿，尚未实现。基于用户确认，以既有三方店铺接口作为唯一店铺资料来源；替代V1/V2的本地店铺主数据和内部shopId设计。现有MVP不因本方案而视为已支持。

## 1. 店铺接口及实际核对

来源：GET http://service-gateway.internal.jianke.com/thirdPlatform/config/listShops ，使用后端配置的Basic认证。本文不保存认证值，真实凭据不进入文档/源码/日志/流程包。

2026-12-02只读请求返回HTTP 200，外层字段success/code/externalCode/message/data/extraData；data为平台分组数组，每组platform/platformName/items，items中字段originType/shopName/channelCode。本次12个平台、107家店，107个originType全部非空且唯一，类型为字符串。该观察不证明将来不会重复/重用ID；以用户确认的店铺唯一身份契约为设计前提，接入仍需校验缺失和重复。

```json
{
  "data": [{
    "platform": "tmall", "platformName": "平台展示名",
    "items": [{"originType": "<唯一店铺标识>", "shopName": "<名称>", "channelCode": "<业务渠道编码>"}]
  }]
}
```

这是脱敏结构示意，非完整响应；外层业务成功标识也须校验，不能HTTP 200就当目录有效。

## 2. 身份与事实来源

- 取消新增rpa_shop表，Web不维护店铺新增/改名/删除。平台名称、店名和channelCode均从接口读取。
- originType按非空不透明字符串处理，去首尾空白，不转整数、不去前导零；限制长度并保留原始大小写。平台采用接口platform编码，调用时校验流程支持的平台，不凭店铺名反查后自动切店。
- 任务显式传originType；服务端从目录解析platform/shopName/channelCode。parameters内已有shopName供旧业务核对时，由服务端或适配层提供一致值；冲突拒绝，不让请求随意覆盖权威店铺身份。
- Agent绑定、Profile唯一键使用originType，不以processId、流程版本、店铺名、手机号或账号名参与。shopName改名保留绑定和Profile；同originType突然跨平台变化视为数据冲突，暂停并人工核对。
- 未来来源接口如变更originType，必须走显式身份迁移，不能当普通改名；来源应承诺标识不复用于另一店铺。
- 不建立第二套店铺主数据。运行表和执行快照允许保存展示名/平台快照，用于历史追踪；不可通过RPA界面修改这些快照来修改来源资料。

## 3. 数据结构收敛

**本期核心新增2张运行表；需要平台维护登录账号时，再增加1张配置表。**

| 表 | 关键字段 | 说明 |
|---|---|---|
| shop_agent_binding | id、origin_type、origin_type_hash、agent_id、status、revision、migration_id、migration_target_agent_id、migration_started_at、created_by/updated_by/created_at/updated_at | 固定机器；origin_type_hash唯一；一店一绑定，跨流程复用 |
| shop_browser_profile | id、origin_type、origin_type_hash、browser_type、generation、environment_revision、status、created_by/updated_by/created_at/updated_at | id即稳定profileId；origin_type_hash唯一；一店一个Profile，旧目录可登记复用 |
| shop_login_config（可选） | id、origin_type、origin_type_hash、login_method、login_account、credential_ref、login_phone、otp_channel_id、revision、created_by/updated_by/created_at/updated_at | 只维护RPA登录配置，不重复维护店铺名称/平台；首期一店默认一套登录配置 |

所有id为26位应用ULID，时间UTC DATETIME(6)，表及列中文COMMENT，utf8mb4/utf8mb4_unicode_ci，不新增物理外键。origin_type建议VARCHAR(128)，hash采用SHA-256 CHAR(64)唯一索引，遵循长字符串不直接建索引规范。登录账号/手机号不建无必要索引，账号是否共享多个店铺的关系表在确有需求时扩展，不提前建设完整账号中心。

密码通过受控凭据存储维护，shop_login_config仅保存credential_ref；如采用数据库密文存储，密钥须由Nacos/Secret引用并有轮换方案。Web只允许新填/替换，不回显原密码；参数、执行快照、日志、审计不得包含密码。独立RPA使用现有网关授权获取本店可用登录上下文，不能仅凭originType猜测访问凭据；具体凭据发放接口需在实施前冻结。

> 决策更新（2026-12-08）：实施方案收敛为页面统一录入，数据库保存Fernet密文，Nacos只保存加解密密钥；不再采用credential_ref/Nacos values。原始方案段落保留为设计演进记录，当前契约以 `docs/rpa-platform/26-shop-profile-implementation.md` DEV-07及Migration 016为准。

process增加routing_policy/routing_config_json和配置修订号；任务计划/执行保存originType、profileId、策略、绑定代次、Profile代次、浏览器配置及展示快照，不保存凭据本体。关系校验由Application Service在事务内完成。

不使用channelCode代替originType作为身份。OTP channelId与店铺channelCode是不同概念，字段与UI必须区分。

## 4. 外部目录适配和Web交互

API增加ShopDirectoryClient，负责请求、业务成功校验、字段校验、分组展开、唯一性检查和短期只读缓存。建议TTL 60秒，连接/读取超时及认证从Nacos YAML读取；不把整个外部接口URL/Basic值硬编码进每个流程。服务端代理统一提供GET /api/v1/shops?platform=tmall&keyword=...给Web；它是外部目录适配，不是本地店铺CRUD。

Web流程设置控制普通分配/指定Agent/店铺固定，店铺共享Profile联动固定Agent。创建任务按平台展示接口店铺下拉，选中值为originType，店名只展示；无匹配店铺提示到上游维护，不在RPA平台临时创建重名店铺。

SVC/普通任务请求新增可选顶层originType；已开启共享Profile/店铺亲和的流程必填。服务端读Web保存的策略，调用方不能通过请求降级。旧版本只使用shopName可保留原运行模式；不得静默按名称首次命中到店铺。适配后的流程统一由授权上下文获取originType及当前展示信息。

需要开启店铺共享模式的流程包声明支持managedProfile及支持的browserType/平台；rpa.yaml不重复存店铺列表、账号密码或接口认证。平台shop目录字段不是要求所有业务Schema都新增自定义type。

## 5. 固定Agent、Profile与账号

首次绑定按显式合法Agent或既有负载规则选机，事务内通过origin_type_hash唯一约束保证同店一个绑定。后续所有共享Profile执行复用绑定Agent，离线/忙碌不转派；撤销或换机走受控迁移。只有未开启该模式且不传originType的旧流程沿用普通分配。

Profile以profileId稳定映射到本地受控目录，不再hash店名/手机号/账号。本机独立RPA和平台任务共用公共SDK解析/锁协议；同一Agent运行用户、同一浏览器类型下复用实际目录。原账号改名、换手机号不创建新目录；换登录身份需要排空后在同Profile内维护登录，再核对店铺。

一店一个Profile表示同一时刻只有一个浏览器登录身份；若不同流程要求不同账号权限，先统一默认RPA账号或显式冲突处理，不能一边共用目录一边声称账号隔离。未来多账号并存需另行扩展，不默默拆Profile破坏复用目标。

旧目录迁移原则沿用V2：按originType核对真实店铺和账号，选一个有效目录登记profileId→实际绝对路径；其他目录停用/备份，所有消费者统一锁。不能合并Cookie文件、不能批量新建目录触发重新登录，普通缓存清理不得删登录态。

## 6. 来源故障、移除与历史执行

- 目录响应异常、重复originType、身份跨平台冲突：保留最后有效缓存但标记陈旧，不把异常空列表当店铺全部删除。
- 新建/迁移绑定、变更账号等管理动作必须在有效目录中校验身份。来源不可用且缓存过期返回SHOP_DIRECTORY_UNAVAILABLE，不退回店名随机选机。
- 对已创建计划的触发/claim，来源故障默认等待并显示原因，不自动换机；允许的短期缓存窗口需单独配置并在UI显示。恢复后按FIRE_ONCE等原调度语义处理，不能重复补建。
- 目录确认移除某originType后阻止新任务及下一次启动，保留绑定/Profile/账号配置和历史快照供人工处理；不自动删除本地目录、不把运行中的业务进程突然杀掉。当前接口未暴露店铺启停字段，不能臆造来源状态。
- 登录后核对originType对应店铺，名称变化时使用当次已校验目录显示名；网站可读取稳定ID时优先核对ID，读不到时精确名称核对。来源同步与网站改名有延迟时应中止待确认，不猜测匹配。

## 7. 实施改动和门禁

1. 后端新增目录client和代理接口；Nacos提供服务地址/认证引用/超时/缓存配置。接入测试用假响应，不在单测访问真实服务；live只读单独标记。
2. 新绑定/Profile表，按需加登录配置表；同步SQLAlchemy、迁移执行器、初始化脚本、ER/字段说明。迁移编号在实施时确认，不采用V1旧SQL。
3. API/SVC/计划/Scheduler/claim共用originType路由和快照；Web选择店铺及显示绑定；日志、审计可追溯originType/profileId，不保存凭据。
4. Rust/SDK/天猫/京东/快手/抖音按V2公共Profile协议适配；先试点复用已有目录，再发布新流程包/lock。独立RPA使用相同规范。
5. 验收：当前接口分组展开107店样本仅用作只读核对；测试覆盖重复/缺失ID、源不可用/恢复、名称变化不换Profile、同店跨流程不换Agent、同Profile互斥、目录移除不删除历史、凭据不可回显、迁移与定时触发并发。

正式开发前同步00/01/02/03/04/05/07/08及当前MVP受影响章节。本文只做接口验证与方案调整，尚未增加表、开发代理或分配功能，也未保存接口认证值。
