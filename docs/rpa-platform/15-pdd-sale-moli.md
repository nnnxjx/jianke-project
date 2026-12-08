# 拼多多药品 Moli 独立流程

## 当前实现约定（2026-11-18）

新增 `apps/pdd-sale-moli/`，流程编码 `pdd-sale-moli`，当前版本 `0.2.0`。以
`processes/pdd-legacy-sale/` 的独立业务代码为快照，保留商品查询、禁售、控价、
分类、规格、提交及 Excel 结果回写。原 `src/pdd_sale/` 和旧流程包保持原样。

浏览器内核为 [Moli](https://github.com/lexmount/moli)，通过 Selenium 的
WebDriver Classic 直接连接 `moli serve`，不使用 ChromeDriver、Chromium、
undetected-chromedriver 或 webdriver-manager。服务只监听本机随机端口，开启
`--layout --image --font`；流程负责启动、就绪检查和结束清理。

Moli 为无界面浏览器。登录使用 Agent 运行环境的 `MOLI_COOKIE_FILE`（Moli 支持的
Cookie 文件）或 `MOLI_PROFILE_DIR` 持久化目录；首次登录可通过 Moli DevTools
操作，由用户完成实际验证。程序不复制旧浏览器登录目录。登录等待须确认离开
登录页且进入商家后台，避免把公共 `__next` 根节点当作已登录。
预览图通过文件 input 的 WebDriver `send_keys` 上传，完全移除桌面文件对话框和
剪贴板操作。Moli 二进制用 `MOLI_BINARY` 指定，或使用 PATH / 官方 Windows 默认
安装位置；安装与浏览器冒烟命令随包提供。

## 契约及平台边界

Python 3.11.9；SERIAL；四小时超时；`outputs.enabled: false`，按退出码和日志
判定执行。`excelPath` 使用标准 `string + format: excel`，必填且任务表单可见；
`workDir`、`waitLoginSeconds` 保持旧包语义。浏览器和登录配置仅取运行环境，
不作为 Web 任务参数，也不引入 validate 降级业务模式。

本流程由子进程自行管理 Moli，manifest 不声明 Agent 托管浏览器。现有 Web/API
选择托管 Sincerely 的任务配置会额外启动该浏览器；本包独立运行或通过普通任务
API 以 `browser: {}` 创建任务可避免该依赖。网关默认浏览器策略、Agent 浏览器
发现和统一登录 UI 的 Moli 支持属于后续扩展，本次不改变其 MVP 行为。

没有新增后端 API、错误响应、数据库字段或 Web 菜单；数据库和 API 契约保持现状。
流程错误通过非零退出和 PROCESS 日志上报。真实拼多多登录、当前页面兼容性及完整
商品上架须以实际店铺验收为准；本地自动验证覆盖 Moli 启停、XPath/JS、输入、
文件上传及业务单测，不把静态页面成功等同于真实上架成功。

2026-12-08：测试包改用固定wheel内的`rpa-sdk 0.3.0`读取受租约保护的当前店铺账号。流程在开始业务处理前将页面识别的merchant名称与当前店铺配置比对，不一致时停止；SDK一次性读取并删除临时登录文件，账号密码只在本进程内存可读，不写输入/输出参数或日志。单测覆盖Moli流程读取店铺身份、账号和密码以及错店阻断；打包固定SDK wheel并通过CLI验证。此改动不声明Moli共享Profile兼容性，也不自动登录或提交额外业务操作；真实商家/Agent端到端验收仍单独执行。

## 验证及交付

运行流程单测、旧包基线、API/Agent/Web 单测及 Web 构建。使用实际 Moli 二进制
与本机 HTTP 页面进行协议冒烟，不调用真实上架服务。CLI 校验目录与 ZIP。
提供原始文件 SHA-256 清单、差异与可在副本验证的回滚脚本；回滚仅移除新增包，
保留旧流程和其他工作区文件。
