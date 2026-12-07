# 京东健康极致建品 设计说明

> 本文档描述 `jd-health-create-dpage` 流程的设计与实现要点，行为对齐 `src/jd_health_create_dpage`，并按 `processes/` 流程包规范重写为自包含包。

## 1. 目标

在京东健康商家后台，按 Excel 批量创建「极致发品」：

1. 药品标品库查询 → 行内「建品」
2. 建品页填写价格/库存 → 提交建品
3. 回商品列表 → 切「已下架」→ 查询商品并轮询新行（约每 1.75s 检查，最多 30s，等待期间按需刷新两次）→ 点击「修改商品」
4. 编辑页填写 搜索关键词 + 货号
5. 销售属性规格 → SKU 详情 → 发货时效/运费模板 → 保存（提交并上架）

### 标品库查询字段定位与校验

查询字段仅在 `.fit-pro-table-search-query-filter form.fit-pro-form-query-filter` 内按固定 ID 定位：品牌 `brandName`、药品通用名 `genericName`、批准文号 `authorizedNo`、规格 `specification`、生产厂家 `manufacturer`，并核对同一表单内的 `label[for]` 文案。排除隐藏、禁用和只读输入框；候选必须唯一，否则停止填写，不退回文字或位置猜测。字段身份不依赖视口位置、中心点命中或遮挡检测。

先取得目标句柄，再对同一元素滚动、清空输入和完整字符串回读；受控组件吞输入时使用原生 setter 与事件兜底。采集阶段明确清空品牌、通用名和规格，仅保留批准文号；建品阶段填写四个字段，空值也清空。提交前在同一查询表单统一回读四字段，任一缺失、歧义或值不符均停止本条（`STD_FORM_MISS` / `STD_FORM_MISMATCH`）。回车兜底同样走专用定位和提交前校验。

批准文号重复时采用两级匹配：先用纯批准文号选行；只有候选行的批准文号出现 `(处方)` / `(非处方)`，才调用商品主数据接口 `GET /details/api/app/mainData/{productId}` 读取 `product.isRX` / `product.isOTC` / `product.prescriptionTypeContent`，用带后缀的批准文号二次匹配。主数据响应按商品 ID 缓存并兼容 `mainData` 包裹；候选没有处方括号时不请求该接口，仍保持歧义失败。只有建品阶段二次匹配成功时，才把同一带后缀批准文号记录到当前行上下文，供后续“选择标品”弹框查询和候选匹配使用；其它商品和阶段仍用纯批准文号。搜索关键词仍从 `GET /products/{productId}` 获取 `productTag`，两个接口不得混用。

## 2. 输入与参数

参数走 JSON（`--input` 或 `RPA_INPUT_FILE`），结构见 `rpa.yaml` 的 `parameters`：

| 参数 | 说明 |
|---|---|
| `excelPath` | 商品 Excel（`format: excel`，必填） |
| `sheetName` | 工作表，缺省第一个 |
| `mode` | `validate`（仅校验）/`publish`（完整流程，默认） |

平台运行时，桌面 Agent 的 `RPA_BROWSER_SPEC_FILE` 是浏览器类型、可执行路径、profile 和 headless 设置的权威来源；流程入口读取后按指定类型启动，不因本机同时安装 Sincerely 而覆盖计划中的 Chrome。未指定浏览器类型的本地运行维持 Sincerely 优先的自动探测。
| `submitAction` | `list`=提交并上架（默认）/`draft`=保存草稿 |
| `limit` | 最多处理条数，0=全部 |
| `waitLoginSeconds` | 登录等待 |
| `timeoutSeconds` | 单步超时（1–300） |
| `normalizeBaseUrl` | 规格归一化服务地址，缺省 `PRICE_PULSE_BASE_URL` |
| `precheckEnabled` | 是否做禁售+控价前置检查 |
| `shopName` | 京东店铺名（留空自动读取） |
| `browser` / `logging` | 浏览器与日志配置 |

平台来源（`RPA_EXECUTION_SOURCE=platform`）由 `execution_inputs()` 强制 `mode=publish`，业务动作不可被参数降级。

## 3. 规格归一化

`modules/normalize.py`（原 `spec_normalize.py`）调用 PRICE_PULSE 归一化服务，对标准规格文本做归一化并预热采集文本，保证建品页填入与标品库一致的规格口径。

## 3.1 药品处方限量

标品设置弹框中的件数输入框旁会展示「药品处方限量，最多创建N盒装商品」。`RX_LIMIT_JS` 从该提示解析限量，不使用 number 控件的通用 `max` 属性。

最终上架规格按表格件数过滤：件数不超过处方限量的规格正常设置、填 SKU 并上架；超过限量的规格跳过，不按限量降级。第一条规格用于触发 SKU 图片渲染的临时件数不受处方限量约束，收尾时会被删除，不进入最终规格。

部分规格超限时商品正常上架，结果记录实际上架规格、未上架规格和原因。全部规格超限时抛 `RX_LIMIT_BLOCKED`，Excel 写「处方限量未通过」，整条流程失败但继续处理后续商品。

## 4. 前置检查（自包含）

原 `common.service.{banned_channel, price_precheck}` 的 HTTP 检查逻辑已**内联**到 `modules/precheck.py`：

- 删除 Selenium 版 `read_shop_name`/`make_preflight`，新增 DrissionPage 读店铺名 `read_jd_shop_name` 与 `build_preflight`；
- `BannedChannelClient` / `BannedChannelPreflight` / `check_one_product` 等原样保留；
- 新增 `pd_isna` 轻量替代，避免非 Excel 行场景强依赖 pandas。

由此流程包**不再 import common**，解压后 `uv sync` 即可独立运行。

## 5. 结果采集

`outputs.enabled: true`，结果落 `RPA_OUTPUT_FILE`（`Runtime.complete` 原子写）。结构见 `schemas/result.json`：

- 顶层 `status` ∈ {SUCCEEDED, FAILED}，有任一条 FAILED/BLOCKED 即整体 FAILED；
- `items[]`：`productId` / `row` / `status` ∈ {SUCCEEDED, SKIPPED, VALIDATED, BLOCKED, FAILED} / `errorCode` / `message` / `normalizedSpec` / `screenshot` / `durationMs` / `specsCreated` / `specsSkipped`。
- `specsCreated` 是实际上架规格；`specsSkipped[].reason` 说明未上架原因。

同时逐行回写 Excel「结果」列，便于批量跑完在表格里统一查看。退出码：整体失败或异常均非零。

## 6. 失败语义

保存/提交并上架后，在现有 12 秒确认窗口内优先读取可见的 `.tips-list--error` 报错反馈面板。逐条采集 `.warning-title` 字段及 `.platform-tips-content` 完整文本，不使用短文本长度限制，也不要求滚动区域内每条提示位于视口中。面板已出现但详情尚未加载时继续等待，不以“报错信息”等通用标题提前结束；有完整详情即返回 `PUBLISH_FAILED`，将字段和原因写入 Excel「结果」列、结构化结果 `message` 及现有失败日志。不自动修改搜索关键词。面板无详情且未确认成功时，超时返回“报错反馈面板已出现，但未读取到具体原因”。原有成功页/成功提示和通用错误检测继续保留。

| 场景 | errorCode | 写入「结果」列 |
|---|---|---|
| 禁售命中 | `BANNED_BLOCKED` | `禁售未通过: …` |
| 控价低于最低价 | `PRICE_BLOCKED` | `控价未通过: …` |
| 所有规格超过处方限量 | `RX_LIMIT_BLOCKED` | `处方限量未通过: …` |
| 其它异常 | `PROCESS_FAILED`/具体 CODE | `失败(CODE): …` |


## 店铺共享Profile接入（2026-12-03）

受管理模式以Agent下发的originType/profileId为身份，使用rpa_sdk.profiles公共目录与锁；不以流程名/账号/手机号重新生成目录。Selenium通过start_selenium持锁至quit，DrissionPage由browser.open持锁。平台临时登录配置只在本次运行内合并，不写日志/结果；旧本地模式保留。共享缓存损坏进入维护，不自动清Cookie。真实店铺登录及旧目录登记需独立验收。
