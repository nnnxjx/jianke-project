# 京东健康极致建品 设计说明

> 本文档描述 `jd-health-create-dpage` 流程的设计与实现要点，行为对齐 `src/jd_health_create_dpage`，并按 `processes/` 流程包规范重写为自包含包。

## 1. 目标

在京东健康商家后台，按 Excel 批量创建「极致发品」：

1. 药品标品库查询 → 行内「建品」
2. 建品页填写价格/库存 → 提交建品
3. 回商品列表 → 切「已下架」→ 等 10s + 刷新两次 → 第一行「修改商品」
4. 编辑页填写 搜索关键词 + 货号
5. 销售属性规格 → SKU 详情 → 发货时效/运费模板 → 保存（提交并上架）

## 2. 输入与参数

参数走 JSON（`--input` 或 `RPA_INPUT_FILE`），结构见 `rpa.yaml` 的 `parameters`：

| 参数 | 说明 |
|---|---|
| `excelPath` | 商品 Excel（`format: excel`，必填） |
| `sheetName` | 工作表，缺省第一个 |
| `mode` | `validate`（仅校验）/`publish`（完整流程，默认） |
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

## 4. 前置检查（自包含）

原 `common.service.{banned_channel, price_precheck}` 的 HTTP 检查逻辑已**内联**到 `modules/precheck.py`：

- 删除 Selenium 版 `read_shop_name`/`make_preflight`，新增 DrissionPage 读店铺名 `read_jd_shop_name` 与 `build_preflight`；
- `BannedChannelClient` / `BannedChannelPreflight` / `check_one_product` 等原样保留；
- 新增 `pd_isna` 轻量替代，避免非 Excel 行场景强依赖 pandas。

由此流程包**不再 import common**，解压后 `uv sync` 即可独立运行。

## 5. 结果采集

`outputs.enabled: true`，结果落 `RPA_OUTPUT_FILE`（`Runtime.complete` 原子写）。结构见 `schemas/result.json`：

- 顶层 `status` ∈ {SUCCEEDED, FAILED}，有任一条 FAILED/BLOCKED 即整体 FAILED；
- `items[]`：`productId` / `row` / `status` ∈ {SUCCEEDED, SKIPPED, VALIDATED, BLOCKED, FAILED} / `errorCode` / `message` / `normalizedSpec` / `screenshot` / `durationMs`。

同时逐行回写 Excel「结果」列，便于批量跑完在表格里统一查看。退出码：整体失败或异常均非零。

## 6. 失败语义

| 场景 | errorCode | 写入「结果」列 |
|---|---|---|
| 禁售命中 | `BANNED_BLOCKED` | `禁售未通过: …` |
| 控价低于最低价 | `PRICE_BLOCKED` | `控价未通过: …` |
| 其它异常 | `PROCESS_FAILED`/具体 CODE | `失败(CODE): …` |
