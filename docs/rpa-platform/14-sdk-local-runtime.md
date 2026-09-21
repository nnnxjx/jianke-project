# SDK 本地运行、日志和浏览器契约

## 当前交付（2026-09-20）

流程优先独立运行。`python src/main.py --input input.json [--output result.json]` 不依赖平台、Nacos 或 Agent。SDK 是独立版本化 wheel；源码开发可 editable 安装，流程 ZIP 内包含固定版本 wheel，通过 uv 和 requirements.lock 安装。平台 Agent 为每个流程版本使用独立 `.venv`，执行 `uv venv` + `uv pip sync`，不共用根环境。包下载、平台 COS、数据库规范不变。

## 控制台日志

`rpa_sdk.log.configure(process_code, level="INFO", format="text")` 初始化独立 logging.Logger/Handler，不修改根日志器、不重复注册 handler。`get_logger(component, category="SYSTEM"|"BUSINESS")` 返回业务调用接口；`context(**fields)` 用 ContextVar 绑定商品、行号、进度；`logger.step(name, message)` 自动记录开始、结束、异常和 monotonic 耗时，异常原样传播。线程池显式传播上下文；异步任务自然隔离。

所有日志输出 stdout 并刷新，当前只输出控制台，不生成 logs.ndjson。text 供人工阅读，json 每行一条供未来 Agent 解析。字段：schema_version、timestamp（UTC）、level、category、component、process_code、execution_id、attempt、seq、event、message、step、fields、可选 error。缺少平台执行 ID 时生成 local UUID；seq 在本次 configure 生命周期内、进程中唯一递增，锁覆盖序号分配和输出。错误摘要只记类型与文件/函数/行号，不写异常原始消息、源码行或局部变量。

系统日志记录 Excel 加载、浏览器启动关闭、图片接口和下载；业务日志记录逐商品、分类、品牌、图片、表单、提交结果和批次汇总。商品上下文为 productId/productName/skuCode/excelRow/itemIndex/itemTotal。错误码、商品编码属于业务标识可保留；password/token/cookie/authorization/secret/code/phone/sms 及其常见命名变体递归脱敏，credential 容器递归处理。文本中常见凭证赋值、Bearer 和手机号脱敏；消息不拼接任意 HTTP 原文、页面或凭证。字段限制深度、元素数和字符串长度，未知对象只记录类型，避免 repr 泄密。日志输出失败不掩盖业务异常。

## 浏览器本地启动

`with browser.open(config) as session: page = session.page`。仅支持当前本地 launch 模式；不读取 RPA_BROWSER_SPEC_FILE，不静默附着默认 9222 端口。输入 browser.type=chrome/sincerely、profileDir、executablePath（可选）、headless=false、keepOpen=true、startupTimeoutSeconds=30。Chrome 自动发现；Sincerely 需要实际可执行路径。端口由系统自动分配，SDK 显式启动浏览器、等待 CDP 就绪，再用 DrissionPage existing_only 连接。

profileDir 是独立店铺目录，默认位于流程 workDir/browser-profile，跨执行保留。OS 文件锁覆盖生命周期，同时检测实际使用目录的浏览器进程。目录占用明确报 BROWSER_PROFILE_BUSY。keepOpen=true 保留浏览器，下一次运行须先关闭该窗口；keepOpen=false 退出时仅关闭 SDK 本次启动的浏览器。启动失败/中断清理本次启动进程并释放锁，不删除登录目录。首次登录使用 --login-only，打开商家页面并返回，浏览器保持打开供用户登录，登录完成关闭窗口再启动任务。

## 流程迁移及结果

PDD Runtime 保留检查点、锁、结果原子写入，日志委托 SDK。结果 v1.1.0 使用 logOutput="console"、executionId，删除指向不存在文件的 logPath。--input 优先于 RPA_INPUT_FILE，--output 优先于 RPA_OUTPUT_FILE；输入中的相对路径相对参数文件解析。工作目录和本地执行 ID 自动生成/选择。validate 不启动浏览器，不执行网络请求；prepare 填单后须 keepOpen=true。售价仍需显式业务规则。

## 后续扩展

Agent 托管浏览器、结构化日志解析/补报、COS 附件上传、日志数据库与 Web 查询为后续扩展；当前 Agent 仍按 legacy.stdout 收集输出。当前没有修改 Web/API/数据库表。平台浏览器配置契约继续供既有流程使用，本地 SDK 不消费该配置。

## 验证

公开接口测试覆盖日志级别、幂等初始化、上下文恢复/并发、脱敏、异常、坏输出流；浏览器测试覆盖配置、目录锁、生命周期、keepOpen、启动失败；真实独立 Chromium 验证固定 profile 持久化及占用检测；PDD CLI 验证无环境变量启动、结果契约、仅登录、只校验不打开浏览器，保留原发布防重测试。运行 API/Agent/SDK/流程测试、Web 测试和构建，校验 wheel 与 ZIP 独立安装。
