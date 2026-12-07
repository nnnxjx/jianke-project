# V2：店铺共享浏览器Profile与Agent固定分配

> 本文的本地rpa_shop表及内部shopId方案已由[V3：复用外部店铺目录](2026-12-02-external-shop-profile-design.md)替代。店铺资料使用listShops，身份使用originType；此后以V3为当前推荐方案。本文Profile共用、进程锁、旧目录登记及跨流程适配原则继续适用。

日期：2026-12-02（北京时间）。状态：设计讨论稿，尚未实现；更新V1方案，不改写现行MVP。目标是同一三方平台店铺在不同业务流程、同机独立RPA之间复用一个受管理Profile，为后续店铺/账号管理预留接入点。

## 1. 核心决策

- 店铺、账号、Profile是三种资源：店铺是业务对象；账号是登录身份；Profile是本机浏览器数据。三者不按流程创建。
- 平台登记稳定shopId和profileId（均为应用生成ULID）。外部平台shopId作为店铺外部标识，不与内部ID混淆。店铺改名、换手机号、换登录账号或发布流程版本均不自动生成新Profile。
- 同一店铺首期一个受管理Profile，绑定一种浏览器类型和一个Agent运行用户。不同流程须接受这个浏览器配置；不能同时用Chrome和Sincerely打开同一目录，不自动创建第二个Profile兜底。
- Web流程设置控制routingPolicy；rpa.yaml只声明平台/店铺参数映射及managedProfile能力、支持的浏览器，不作为运行策略唯一事实源。创建计划时保存策略快照；Web策略变化不自动改旧计划。
- 使用受管理Profile的任务必须落在店铺绑定的Agent；无论任务来自哪个流程，不允许因负载均衡而在别处新建同名目录。未开启店铺共享Profile的旧任务保持原路径，不能宣称共享登录态。

推荐关系：三方平台店铺→Agent绑定；三方平台店铺→唯一Profile；未来店铺↔账号通过独立关系表管理。Profile身份不含processId、流程版本、executionId、手机号或账号名。

## 2. 最小数据结构：本期3张表，账号管理后续再加

| 表 | 核心字段 | 约束/职责 |
|---|---|---|
| rpa_shop | id、platform_code、external_shop_id（可空）、identity_hash、name、status、created_by/updated_by/created_at/updated_at | 稳定店铺登记；identity_hash CHAR(64)唯一；优先外部平台ID，名称兼容接入需显式登记，后续补ID保留内部id |
| shop_agent_binding | id、shop_id、agent_id、revision、status、迁移目标与操作ID、审计时间/操作者 | shop_id唯一；跨流程复用；沿用V1的并发创建、离线等待、迁移排空和claim代次校验 |
| shop_browser_profile | id、shop_id、browser_type、generation、status、environment_revision、created_by/updated_by/created_at/updated_at | shop_id唯一；id即profileId；浏览器类型固定；generation用于显式重建，environment_revision标识目标机器的受控运行用户环境 |

不在数据库或COS保存Cookie和浏览器目录内容；服务端不让用户提交任意本机路径。可登记Agent上报的环境标识，但不以原始Windows用户名拼目录，环境重装/用户变化时要求重新确认本地映射。Profile登录是否有效以浏览器实际检测为准，不把READY或最近成功时间当登录有效承诺。

后续账号管理建议增加rpa_account（登录方式及受控凭据引用）和shop_account（店铺授权的账号及默认登录选择）。首期不要建未使用的账号占位表，也不直接在Profile表存密码。账号为多店授权时，各店仍有独立Profile，避免一个浏览器切店改变另一个流程上下文。

所有新表使用utf8mb4/utf8mb4_unicode_ci、UTC DATETIME(6)、26位应用ULID、中文COMMENT、无物理外键。外部ID/名称可能长于64，查询和唯一约束用CHAR(64)哈希列；规范化版本明确。已有task_plan/task_execution增加shop_id、profile_id、路由/绑定代次/浏览器快照，执行包含profile generation；process增加routing_policy/routing_config_json。精确DDL及迁移编号在实施前冻结，V1 schema-proposal.sql不再代表推荐结构。

## 3. Web与流程包的职责

Web流程编辑增加“普通分配/指定机器/店铺固定分配”和“使用店铺共享Profile”。共享Profile必须与店铺固定路由联动，不能出现共享Profile但随机选机的组合。平台保管选定策略及修订号，API/SVC统一读取；任务不自行降级或覆盖策略。

新增店铺管理入口可先放机器人管理的页签：登记平台、稳定外部店铺ID/名称、浏览器类型；展示Agent绑定、Profile初始化/待登录/可用提示；支持原目录登记、登录维护、机器迁移和Profile重建。账号管理UI后续补齐；首期仍由流程现有参数提供登录方式，必须与店铺约定账号一致。

rpa.yaml建议声明（草案，未实现）：

```yaml
shopContext:
  platformCode: tmall
  shopIdPointer: /shopId
  shopNamePointer: /shopName
browser:
  managedProfileSupported: true
  supportedTypes: [sincerely]
```

这里shopId是平台内部店铺ID；外部shopId输入用单独映射字段或通过店铺登记解析，禁止同名字段兼指两种ID。Web创建任务选已登记店铺，服务端校验平台一致；旧shopName可保留供页面核对，不参与Profile目录生成。未适配managedProfile的已发布版本不能仅改Web开关就使用共享Profile，需要新流程版本声明支持。

已有计划固定版本；策略修改默认只影响新计划。要迁移旧计划，先排空/暂停，显式更新策略与店铺/Profile引用并审计，不能创建时先普通分配、执行时突然改机器。

## 4. Agent与SDK：一个路径解析器、一套锁

Agent的受控目录默认示例：%LOCALAPPDATA%/RpaAgent/browser-profiles/<profileId>/g<generation>/。平台/服务实例有独立本地注册域；切换服务地址不能沿用另一个服务的profileId映射。实际路径由本机注册表（本地配置登记，非Windows Registry专指）解析，可以指向经确认的已有目录，不要求立即搬动目录。

Agent解析claim中的profileId/generation/browserType，核对本机身份、运行用户环境和绑定代次，写入RPA_BROWSER_SPEC_FILE。SDK读取spec；管理模式下profileDir/browserType优先级高于流程参数与默认目录。流程不再散落计算目录，但可以保留各自的Selenium/DrissionPage页面逻辑。

共享库建议增加profiles.py，提供Profile规格校验、路径规范化、目录映射、文件互斥和实际浏览器占用检查，供browser.open及Selenium启动适配器共同使用。所有消费者锁同一绝对实际目录的同一锁文件，覆盖创建、启动、运行、关闭全过程；重复进程/旧浏览器仍占用时明确PROFILE_BUSY，不切换新目录。文件锁要处理软链/路径大小写，不能对同一目录生成两套锁。

Rust负责调度和可信上下文，Python SDK负责浏览器生命周期时锁由SDK持有；不要Rust先独占同一文件、Python再锁导致自锁。若由Rust托管浏览器，则Rust持锁并将现有浏览器句柄交给消费者，属于后续模式，首期不混用。

浏览器keepOpen后目录仍被浏览器占用，其他RPA必须等待/明确报忙，不能因为Python释放文件锁就强行启动。重建/备份/迁移前同样检查占用；关闭仅影响本次启动的浏览器。业务流程不得在普通运行中静默delete_all_cookies修复共享Profile；损坏需进入维护步骤确认后恢复，避免清除其他流程的登录态。

## 5. 独立RPA如何复用

独立RPA仍需明确平台shopId/profileId，通过已有网关身份边界取得店铺上下文；服务端只返回当前授权店铺的profileId、绑定Agent、浏览器类型和代次，不返回Cookie或任意机器路径。新增受控shop-context解析接口，不能凭一个知道的profileId就跨店使用或读取登录目录。

独立RPA在绑定Agent的同一Windows运行用户下调用公共SDK，SDK读取同一本地Profile登记并加锁；不用为了访问Profile伪造任务/执行租约，也不重新开放任意本机HTTP管理端点。首期可通过Agent设置页导出无凭据的本机Profile上下文文件给独立脚本，SDK核对其服务/店铺/环境标识；管理授权与后续本地运维规范在实施前冻结。

运行在另一台机器或不同Windows用户时不会获得同一登录态；应提示到绑定环境执行，或通过正式迁移操作变更绑定。第三方RPA若不使用公共SDK，也必须遵守同一目录/锁/目标店铺校验协议；不遵守协议的外部程序不在共享锁保证范围内。提供规范和Selenium/DrissionPage样例即可，不承诺所有工具自动兼容。

建议未来接口形态（尚未实现）：

```python
# spec由平台Agent提供，或由授权的同机独立RPA取得；不由流程计算目录。
with profiles.session(spec) as profile:
    driver = start_selenium(user_data_dir=profile.path)
    try:
        ensure_logged_into_expected_shop(driver, shop_id=profile.shop_id)
        run_business(driver)
    finally:
        driver.quit()
```

## 6. 对现有代码的具体调整

| 位置 | 当前行为 | 调整 |
|---|---|---|
| tmall_sale/src/modules/login.py:108 | shopName+账号/手机号SHA256生成tmall_sale_目录 | 管理模式只接收profileId/spec；profile_name保留仅作为本地旧模式；更换账号不改Profile身份 |
| tmall_sale/src/main.py | 调undriver_detection并带上述目录名 | 统一SDK解析实际绝对目录，启动前持公共锁；driver保持支持绝对路径 |
| jd-health-create-dpage/src/modules/accounts.py | 手机号+店铺MD5生成jd_目录及自有.lock | 解析公共Profile上下文；原目录算法仅旧模式；迁移后统一锁，不允许显式profileDir绕过管理模式互斥 |
| jd-health-create-dpage/src/main.py | 读取平台spec，显式profileDir优先并跳过外层锁 | 验证managed字段、Agent/店铺身份，统一持锁；已有spec入口可复用 |
| kuaishou-sale/src/kuaishou_sale/shops.py与src/main.py | 手机号+店铺生成ks_目录、自有锁 | 同上；保留手机号/角色用于登录，不参与Profile路径身份 |
| kuaishou-sale/src/kuaishou_sale/session.py | 缓存异常可能直接清Cookie | 共享模式取消自动清理，进入维护/显式确认流程；保留登录态检测与目标店铺核验 |
| douyin-sale/src/main.py | shop_profile_dir(shopName)，依赖当前仓库缺失的helper | 管理模式改公共解析器并补入口/打包测试；旧目录来源单独盘点后登记，不猜测算法 |
| SDK browser.py | 仅本地config、默认目录和自己的.rpa-profile.lock | 接入可信spec与profiles.py，保持原本地调用兼容；Selenium/DrissionPage共用路径和锁 |
| Rust execution.rs | 透传browser JSON为spec | 解析Profile登记/环境、绑定代次、路径初始化；不能把工作目录清理当Profile清理 |
| Web/API/CLI | 临时browser配置、各流程参数 | Web控制路由；店铺登记与选择；验证流程能力；计划/执行绑定稳定shopId/profileId及快照 |

目录统一不要求把业务网站登录/切店逻辑全搬SDK；SDK负责资源，流程负责网站动作和登录后店铺确认。账号登录方式、OTP通道选择仍归登录适配层，不把手机号锁和Profile锁合并。

## 7. 账号管理接入规则

同店共用一个Profile意味着同一时刻只有一个浏览器登录身份；不同流程若必须使用不同权限账号，不能既声称同Profile又保证账号隔离。首期为每店选定一个RPA默认账号，流程校验要求与当前账号一致，否则阻止运行并提示配置冲突。

更换默认账号需独占进入维护模式，等待业务任务排空，在该Profile内退出旧账号并重新登录、验证店铺和权限，完成后再恢复任务；目录id保持不变。账号管理阶段再记录授权关系与凭据引用。若未来确有同时保留多账号会话需求，应显式扩展成“店铺+登录身份”多个Profile，与本次“一店一个Profile”语义分版本演进。

## 8. 旧目录迁移及验收顺序

1. 盘点目标机器各流程现有目录、实际店铺/账号/浏览器和运行用户；不全盘扫描上传Cookie，不删除目录。
2. 选择每店一个已验证的有效目录作为保留目录，登记profileId→实际绝对路径。其他目录先备份/停用；不同目录内容不合并、不直接复制浏览器Cookie数据库。
3. 暂停相关任务并关闭旧浏览器；更新所有会访问该Profile的流程/SDK/独立脚本，一次切换到公共映射和锁。不能一部分程序用旧.lock、一部分用新锁就并发启动。
4. 新Profile可用规范新目录；老目录先登记继续用。未来搬目录仅在同用户/同浏览器、无占用、验证兼容后执行；换机器默认重新登录。
5. 试点：流程A登录→关闭浏览器但保留目录→流程B复用→同机独立脚本复用→重启Agent仍复用；三者必须返回同profileId和同实际路径。重新登录可能仍由网站过期/风控要求，不以每次都免登录为保证。
6. 同店并发、跨店隔离、错误账号/店铺、目录占用、机器离线/迁移、缓存清理、损坏维护、流程新版本和账号改名等场景回归；API/Agent/SDK/Web/CLI测试与构建、真实Windows及业务浏览器分别验收。

先实现店铺最小登记+绑定+Profile公共协议，再适配四个流程，最后接账号管理。不要先批量更换目录算法；那会丢失已有登录态的访问入口并触发集体重新登录。
