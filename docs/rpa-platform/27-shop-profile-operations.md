# 店铺固定路由与共享Profile运行说明

状态：代码与隔离验证已开展，真实店铺灰度尚未执行。实施契约见26-shop-profile-implementation.md，逐项状态见../plans/2026-12-03-shop-profile-development-test-tasks.md。

## 发布准备

1. 在测试发布环境合并apps/api/config/nacos/shop-profile.example.yaml到现有Nacos YAML，真实目录认证与密码加密key只放配置。现有Nacos本次读取尚未包含这两段。保持原database/storage/scheduler；使用密钥引用凭据时确保条目存在。换Fernet key前重加密现有密文，不能直接覆盖旧key。
2. 在目标数据库备份并暂停写入后运行既有apps/api/scripts/migrate.py，包含015；重复迁移应成功。此前本轮只验证独立rpa_shop_test_*临时库，未替业务库执行升级。
3. 发布API、Web和支持managedProfile的Agent/SDK。新流程包使用rpa-sdk0.3.0，天猫/京东/快手/抖音manifest已升版；安装包/流程包发布按既有CLI流程，不把测试ZIP直接当生产发布完成。
4. 浏览器限制：天猫/快手/抖音当前Selenium驱动以Sincerely启动，managed supportedTypes只声明sincerely；京东支持chrome/sincerely。同店资源首次选定后不可在不同流程切换浏览器类型，冲突需维护处理。

抖音源码基线缺少原common.utils.profile实现，旧命名目录算法不可确认。本地非管理模式指定店铺时，必须设置DOUYIN_PROFILE_DIR指向已核验的现有目录，不猜测新路径；未指定店铺时继续原User Data默认模式。平台共享模式使用profileId注册目录，不依赖该环境变量。

## 操作

Web流程详情“任务分配策略”可选择保留旧行为、按负载、指定机器、店铺固定。开启店铺固定需包能力声明、平台编码和浏览器类型匹配。新建任务选择权威目录店铺（originType）；同店首绑后跨流程复用，机器忙碌/离线保持等待，后续发布新版本不改旧计划策略。

机器人管理页显示绑定/Profile、登录配置和迁移入口。密码只替换不回显，留空保留原密码；无Nacos密钥保存密码明确失败。已有待运行/运行任务时禁止修改登录配置，先排空。网站自动发送短信等无法由流程事前控制的情况不属于OTP锁保证范围；受管理流程主动发送均经过SDK acquire。

现有登录目录先在绑定机器同用户中核对实际店铺/账号，关闭浏览器，再通过rpa_sdk.profiles.register_existing(spec,absolute_existing_directory)显式登记。不要在管理任务里直接传profileDir，不合并或复制Cookie文件。使用登记目录前要先统一所有消费者到公共锁，避免旧脚本的不同.lock绕过互斥。

可使用apps/rpa-sdk/examples/register_shop_profile.py：传--center、--binding-id、--agent-id、--existing-directory和--output；管理接口只导出Profile身份，不含密码/路径，脚本核对目标Agent后写本地上下文。迁移目标机使用--migration-target取得下一代Profile身份，登记并登录验证后再确认迁移。网关认证使用现有受控凭据机制，不将密码放命令行。

独立RPA同机同用户读取经授权的Profile上下文；使用apps/rpa-sdk/examples/shared_shop_profile.py或profiles.start_selenium，必须在业务动作前核对实际登录店铺。实例中只导航，不自动执行真实商品或处方动作。读取profiles.describe不是取得锁，启动浏览器必须在session/start_selenium生命周期内。

## 迁移与恢复

开始迁移阻止新亲和任务；取消/等待QUEUED/RUNNING排空，人工确认旧环境停止，再在目标用户中核对登录条件。完成迁移将绑定revision及Profile环境/generation递增，旧执行快照不变。目标generation目录需先按新上下文准备并完成登录；不要把旧机任务FAILED当作旧浏览器已停止。

若迁移需中止，在完成前取消，绑定回原机器。已完成迁移再迁回是一次新操作，不能复用旧迁移ID。开始/完成/取消均有username、代次和审计。缓存损坏进入维护，普通任务不能静默清除共享Cookie；Windows目录过长需登记较短目录。

## 测试命令与范围

普通API测试使用RPA_CONFIG_SOURCE=env及独立file SQLite；真实迁移/并发测试显式设置RPA_CONFIG_SOURCE=nacos、RPA_RUN_SHOP_MYSQL_LIVE=1，运行apps/api/tests/integration/test_shop_profile_mysql.py，测试创建并删除独立schema。

真实HTTP/COS/子进程/本地页面浏览器测试另设置RPA_RUN_SHOP_SYSTEM_LIVE=1，运行test_shop_profile_system_live.py。它不是已安装Tauri宿主或真实店铺登录验收；测试COS使用唯一key，精确删除，不扫描清理原对象。

SDK真浏览器测试设置RPA_RUN_PROFILE_BROWSER_LIVE=1运行apps/rpa-sdk/tests/test_profile_browser_live.py，可用RPA_PROFILE_TEST_CHROME指定本机Chrome或Sincerely可执行文件。所有浏览器数据在测试临时目录，不读取已有Cookie。

## 回退

先关闭新建亲和入口并暂停相关计划，排空执行、关闭旧消费者；保留已登记Profile目录及备份。app.rpa_platform.shop_migration.downgrade仅在无资源/配置/亲和引用后允许回退015，检测到使用会阻止。不能直接删表让旧程序任意claim或复用随机目录。源码回退与数据库回退分开执行，真实业务库回退需先完成测试演练。


## 店铺账号管理入口补充（2026-12-07）

Web新增独立菜单“店铺账号管理”（`/shops`），集中维护店铺登录配置、固定Agent绑定和共享Profile；机器人页面只管理机器。店铺目录仍由上游接口提供，不新增本地店铺主数据。目录加载失败必须展示中文错误及重试入口，未配置与合法空列表分开展示；Nacos `shop_directory` 未配置时不会产生店铺选项。流程详情仍保留任务分配策略，其他API、数据库及执行身份契约不变。

目录配置模板见 `apps/api/config/nacos/shop-profile.example.yaml`。补齐 `shop_directory.enabled/url/username/password` 后重启或滚动更新API实例，使其重新读取Nacos；Web“刷新店铺及绑定”只重试现有API请求，不会让已启动的API实例热加载配置。店铺密码由页面录入加密存入数据库；Nacos `shop_credentials` 仅保存`encryption_key`，不配置店铺密码values。

2026-12-08：API不再接受credentialRef；Migration 016删除旧引用列，执行前必须确认引用计数为0。密码统一由页面录入到数据库，Nacos密钥用于加密；DEV配置应删除shop_credentials.values。


## 店铺登录配置交互优化（2026-12-07）

进入“店铺账号管理”，搜索店铺并点击“配置登录/编辑登录配置”；无需先绑定机器或创建任务。人工登录不填写密码；账号密码已有凭据点击“修改密码”才替换；短信方式按队列名/手机号/发送方选择通道，无需输入ID。已配置不代表网站已登录，真实有效性仍由运行验证。


## 登录方式精简与展示手机号（2026-12-07）

店铺登录选择人工登录或账号密码。账号密码下手机号可留空，仅查看第三方已绑定号码；平台不在此进行绑定或短信通道配置。历史短信配置打开后需明确重新选择方式才能保存。

## 天猫极致建品店铺登录

在流程详情启用「店铺固定」，平台选 `tmall`，浏览器选 `sincerely`。新建任务选择店铺并提交商品 Excel。流程优先复用该店的共享登录态，失效时从租约上下文读取店铺管理中保存的账号密码并提交千牛登录，进入工作台后核对店铺。遇到额外验证时可在可见浏览器处理。现有计划继续使用创建时绑定的版本，需要使用新版本的计划重新创建。

1.0.5 修正了 1.0.4 的 SDK wheel 哈希与 Agent 安装锁文件不一致的问题。发布 1.0.5 后重新创建失败任务，使其绑定新版本。


## 快手员工短信登录（2026-12-16）

店铺账号管理保留人工登录和账号密码两种选项，不提供短信通道选择。

快手上架 0.2.11 起，固定店铺的 PASSWORD 配置将 11 位登录账号用作员工手机号。缓存失效后流程填好手机号，由操作者在可见的快手页面发送、输入验证码并登录，默认等待 300 秒。流程不填写密码、不读取验证码、不发起 OTP 会话。SMS 配置仍通过 SDK 自动收码。
