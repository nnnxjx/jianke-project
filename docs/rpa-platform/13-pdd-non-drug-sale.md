# 拼多多非药类目上架流程

## 当前实现契约

包 `pdd-non-drug-sale` 使用 Python 3.12、DrissionPage 4.1.1.4；SERIAL，同一 Agent 单实例。每行 Excel 为独立单规格商品，规格拼入商品标题，不合并多 SKU。原工作簿只读。

输入：`excelPath`、可选 `sheetName`、`productIds`、`limit`、`brand`、`pricing`、`discount`、`workDir`、`mode`（validate/prepare/publish）、`timeoutSeconds`、`selectors`。`pricing` 必须指定缺失售价的 groupMultiplier/singleMultiplier/referenceMultiplier，按 Excel 价格计算并四舍五入两位；Excel 显式拼单价/单买价/商品参考价优先。单买价须大于拼单价，参考价须大于单买价。缺失规则时停止，不自动猜测商业价格。折扣不传时保留页面值。

字段：id/产品ID → 商品接口 ID；商品名称 → 标题及分类搜索（通用名优先）；规格 → 标题后缀；组合标题超过 60 字符时保留完整商品名称，可选列“商品标题”可显式指定；库存 → 非负整数；商家商品编号/规格编码 → SKU 编码；品牌优先取 Excel，再取输入 brand，再取接口 product.brandName。仅接受非药品行，药品分类结果阻断。

分类：搜索框输入名称，当前页面附带脚本以 400ms debounce 自动搜索；兼容联想浮层和有确认按钮的弹窗，首个分类选择后按需确认。等待弹窗消失、至少三级分类选中及内容稳定、无 loading；选择精确匹配品牌，待发布按钮可用后进入商品表单。选择器集中在页面对象，可通过 selectors 覆盖未出现在静态快照中的弹窗节点。

图片：按每行 ID 请求 mainData 接口，兼容根对象/mainData 包装；复用旧版 isAppDisplay/imageUsage 过滤规则，最多十张轮播图。相对 URL 补健客图片域名；下载超时、HTTP 错误、非法图片、尺寸或比例不符时明确失败。上传完成以页面已上传计数确认。

表单：设置标题、精确品牌、单行 SKU 库存、拼单价、单买价、规格编码、商品编码、参考价和可选满件折扣。各输入回读确认。prepare 填完停止，publish 才提交；成功须出现发布成功路径或明确成功文案。提交前持久化 SUBMITTING，成功后保存 SUCCEEDED；中断后遗留 SUBMITTING 标记为结果待核对，重跑不再次点击提交。检查点目录须按店铺独占，保留跨执行记录；文件锁避免同目录并发。

日志含 execution_id/attempt/seq/timestamp/level/event/message/step/fields，记录行号、商品 ID、阶段、耗时、成功或失败。敏感字段递归脱敏，不记录 HTTP 原始响应、凭证或整页 HTML。失败截图保存在工作目录。结果含 status/items/errorCode，逐商品报告状态和错误。每行完成原子落盘，中断保留已有结果。

业务错误码：INPUT_INVALID、PRICING_REQUIRED、NON_DRUG_REQUIRED、PRODUCT_DATA_INVALID、IMAGE_INVALID、PAGE_TIMEOUT、PAGE_LAYOUT_CHANGED、SUBMIT_UNKNOWN、WORKDIR_BUSY、PROCESS_FAILED。均为流程结果码，不新增 HTTP API 错误。

## 验证边界

离线测试覆盖 Excel 映射、Decimal 价格、接口格式、图片过滤、日志脱敏、检查点、提交未知状态、页面步骤顺序及快照选择器。真实 Excel 和读取接口用于只读联调。保存页面不包含搜索弹窗和选品牌后的动态 DOM；真实发布需使用已登录浏览器及完整售价规则，以发布成功页为最终验收证据。


## SDK 本地运行更新（2026-09-20）

以 [14-sdk-local-runtime.md](14-sdk-local-runtime.md) 为本地运行、控制台日志与浏览器启动的现行契约。PDD 1.1.0 使用 SDK 本地直启，无需 RPA_BROWSER_SPEC_FILE。控制台日志包含系统/业务分类与商品上下文；结果改为 logOutput=console 和 executionId。旧文中的日志文件及强制 CDP 配置仅描述 1.0.0。平台托管、日志补报为后续扩展；本次 Web、HTTP API 与数据库表结构不变。
