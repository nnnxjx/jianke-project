# 三方禁售药上架前置校验设计

## 1. 背景与目标

为 `tmall_sale`、`pdd_sale`、`douyin_sale`、`jd_drug_sale`（包含 `jd*_drug_sale` 变体）和 `kuaishou_sale` 增加统一的上架前置条件：在任何平台页面填写、提交或点击“上架”之前，按当前平台和店铺查询三方店铺配置，取得 `originType`，再查询该渠道的禁售商品编号列表。商品编号命中列表时，直接写入结果 **“禁售药，禁止上架”**，跳过该行后续 UI 流程。

目标：

- 禁售商品在所有支持的平台均无法进入上架动作。
- 同一运行实例内配置和禁售列表可复用，避免每个商品重复请求。
- 查询异常、配置缺失、商品编号无法解析时默认阻断，不允许通过网络故障绕过校验。
- 结果写回现有 Excel 的“结果”列，兼容断点续跑和已有成功/失败状态。
- 店铺名称不从 Excel、环境变量或人工输入推断，而是在平台完成登录后从当前页面读取。

非目标：不改变平台页面字段填写逻辑、不修改禁售服务数据、不在本地维护禁售商品主数据。

## 2. 现状与接入点

当前各平台均以 Excel 行为最小处理单元：

| 平台 | 运行类/文件 | 行循环 | 单品入口 | 商品编号来源（候选） |
| --- | --- | --- | --- | --- |
| 天猫 | `TmallShelve` / `src/tmall_sale/main.py` | `start()` | `single_handle(df)` | `商品编码`，必要时回退商品详情 `product.productCode` |
| 拼多多 | `BasePDDSaleFlow` / `src/pdd_sale/base_flow.py` | `start()` | `process_single_product(index, df)` | `产品ID` |
| 抖音 | `DyShelvesSelenium` / `src/douyin_sale/main.py` | `start()` | `process_single_product(spu, product_id, ...)` | `产品ID` |
| 京东 | `JDDrug` / `src/jd_drug_sale/main.py` | `start()` | `single_process(df)` | `商品ID` |
| 快手 | `KuaishouSaleSelenium` / `src/kuaishou_sale/main_selenium.py` | `start()` | `shelve(row, ...)` | `商品ID` |

各入口目前只依据“结果”列跳过已处理行。前置校验应放在该跳过判断之后、任何单品入口和平台搜索/分类动作之前；这样不会打开商品编辑页面，也不会产生草稿或提交副作用。

店铺名称获取采用固定生命周期：

```text
等待用户完成平台登录
        |
读取当前平台页面 shopName（平台适配器）
        |
shopName 读取成功 -> 创建禁售校验器 -> 执行 start() 循环
shopName 读取失败 -> 标记“禁售校验失败，禁止上架”，不进入 start() 上架循环
```

这里的“执行 `start()` 之前”指登录等待结束后、商品 Excel 循环开始前；不在 Excel 行循环中重复读取店铺名称。每个运行实例只读取一次，并将规范化后的名称注入 checker。

## 3. 服务接口

接口文档：`D:\ProgramData\WXWork\1688852699760416\Cache\File\2026-08\禁售渠道服务接口文档 （对外）(1).md`。

基础地址通过配置注入，默认测试地址为 `http://service-gateway.tst.jianke.com`：

| 顺序 | 方法 | 路径 | 参数 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | GET | `/thirdPlatform/config/listByPlatformAndShopName` | `platform`, `shopName` | `ThirdShopConfig[]`，取 `originType` |
| 2 | GET | `/thirdPlatform/bannedChannel/listBannedProductsByOrigin` | `originType` | `Long[]` 禁售商品编号列表 |
| （可选诊断） | GET | `/thirdPlatform/bannedChannel/isBannedProductByOrigin` | `originType`, `productCode` | 单品布尔判断；主流程不逐条调用 |

请求约定：复用项目现有 `requests` + `HTTPBasicAuth("mall_app", "JKapp.123")` 约定；超时、重试次数、认证信息和基础地址均可由环境变量覆盖。响应必须是 JSON，HTTP 非 2xx、JSON 结构不符合预期或 `data` 类型错误均视为失败。

## 4. 组件设计

### 4.1 共享客户端

新增 `src/common/service/banned_channel_service.py`，只负责 HTTP、响应解析和缓存，不依赖 Selenium 或 pandas。

建议接口：

```python
class BannedChannelClient:
    def __init__(self, base_url=None, session=None, timeout=10, cache=None): ...
    def get_shop_configs(self, platform: str, shop_name: str) -> list[ThirdShopConfig]: ...
    def get_banned_products(self, origin_type: int) -> frozenset[int]: ...
    def preflight(self, platform: str, shop_name: str, product_code: int) -> PreflightResult: ...
```

新增平台适配器协议（建议放在 `banned_channel_preflight.py`）：

```python
class ShopNameProvider(Protocol):
    def get_shop_name_after_login(self) -> str: ...
```

五个平台分别实现 `get_shop_name_after_login()`。该方法只能读取当前已登录页面的可见 DOM 或页面状态，不触发重新登录、不从 Excel 读取、不调用禁售接口。你提供各渠道登录后 HTML 后，再为适配器补充稳定选择器和等待条件。

已确认的店铺名称读取方式如下，优先复用处方流程中已经验证过的实现：

| 平台 | 登录完成后的页面准备 | 店铺名定位 | 取值规则 |
| --- | --- | --- | --- |
| 天猫 | 进入工作台首页 `https://myseller.taobao.com/home.htm/QnworkbenchHome/`，等待工作台 URL 和页面就绪 | 复用 `tmall_prescription.main.TmallPrescriptionFlow._read_page_shop_name()`：`.drone-b2c-pc-shell-header__user-name-txt`、`[class*='ShopInfo_name__']`、`[class*='shop-name']`、`[class*='shopName']`、`[class*='seller-name']`、`[class*='sellerName']`；必要时读取 `.drone-b2c-pc-shell-header__user-faceimg[title]` | 遍历候选节点，取第一个非空可见文本；页面未取到则阻断 |
| 抖音 | 复用 `douyin_prescription` 的登录后页面就绪等待；不从账号配置覆盖页面值 | `.headerShopName, [class*='headerShopName'], .header-shop-name, [class*='header-shop-name']` | 等待第一个非空文本；若节点同时包含店铺类型和营业状态，只取第一行店铺名；超时或空值则阻断 |
| 拼多多 | 登录后保持 `https://mms.pinduoduo.com/home` 页面 | `.mms-header__user-info .user-name-name .user-name-text` | 只取 `.user-name-name` 下的第一个 `user-name-text`（示例值“方舟健客大药房旗舰店”）；不得取同级 `.user-name-id` 的账号文本 |
| 京东 | 登录后保持 `https://shop.jd.com/jdm/home/` 页面 | `.shop-menu-accountV1__right-account-top-name` | 优先读取 `title`，为空时读取文本；示例值“方舟健客大药房旗舰店” |
| 快手 | 登录完成后先跳转 `https://syt.kwaixiaodian.com/zones/home`，等待首页主体就绪 | `#DropDownContainer .showCondition` | 读取可见文本；示例值“健客方舟大药房旗舰店”；跳转或读取失败则阻断 |

天猫和抖音的选择器、等待逻辑以现有处方模块为准，建议提取为共享的只读 DOM 辅助方法，避免销售和处方流程各自维护一套规则。拼多多、京东、快手的选择器来自本设计对应的登录后 HTML，后续实现时仍需用真实页面验证可见性、iframe 和异步渲染情况。

`preflight` 的执行规则：

1. 校验 `platform`、`shop_name` 非空；按规范化后的 `(platform, shopName)` 查询店铺配置。
2. 过滤返回中 `shopName` 与请求值精确匹配的配置。无配置、多个配置且 `originType` 冲突时返回 `CONFIG_ERROR`。
3. 校验 `originType` 为整数；按 `originType` 查询禁售列表并转为 `frozenset[int]`。
4. `product_code in banned_set` 返回 `BANNED`，否则返回 `ALLOWED`。
5. 任何请求/解析异常返回 `CHECK_ERROR`，不抛出到平台 UI 层；调用方统一阻断并记录错误。

缓存范围为单个运行实例：配置缓存 key 为 `(platform, shop_name)`，禁售列表缓存 key 为 `origin_type`。默认不跨进程持久化，避免旧列表长期生效；如后续需要 TTL，增加显式 `BANNED_CHANNEL_CACHE_TTL`，默认一个运行周期。

### 4.2 前置校验器

新增 `src/common/service/banned_channel_preflight.py`，提供平台无关的行适配：

- `resolve_platform(runner_platform)`：将内部值映射为服务要求的字符串：`1/tmall -> tmall`、`3/pdd -> pdd`、`4/douyin -> douyin`、`2/jd -> jd`、`kuaishou -> kuaishou`。
- `resolve_shop_name(shop_name_provider)`：调用登录后的平台适配器读取店铺名，执行空白清洗和 Unicode 空格归一化；空值或页面读取超时返回错误。
- `resolve_product_code(row, product_payload=None)`：按平台列名取值并规范化为十进制整数，禁止浮点、空值和非数字字符串。
- `apply_result(row, result)`：将结果转换为现有“结果”列文本，命中时固定为 `禁售药，禁止上架`，异常时为 `禁售校验失败，禁止上架：<原因>`。

店铺名必须来自登录后当前平台页面。构造函数参数、账号配置、环境变量 `THIRD_SHOP_NAME` 和 Excel 列不再作为正式来源，只能在单元测试中作为 provider mock。无法从页面确定店铺名时阻断并标记校验失败。拼多多必须区分店铺名与账号 ID，京东必须读取店铺名节点而不是登录账号，快手必须先完成 `syt.kwaixiaodian.com/zones/home` 跳转。

### 4.3 各平台改造

每个平台增加一个登录后准备阶段（名称可按现有代码风格命名为 `prepare_shop_context()`）：

1. 保留当前等待用户登录的逻辑。
2. 调用平台适配器 `get_shop_name_after_login()`，等待页面稳定并读取 `shopName`。
3. 校验名称非空，创建 checker 并保存到实例上下文。
4. 只有准备阶段成功后才调用现有 `start()` 商品循环；失败则记录 `禁售校验失败，禁止上架：无法读取店铺名称` 并结束本次运行。

在商品循环中保留现有“结果非空则 continue”，随后执行：

```python
decision = checker.check(row)
if decision.is_blocked:
    dfs.at[index, "结果"] = decision.message
    persist_excel()
    continue
if decision.is_error:
    dfs.at[index, "结果"] = decision.message
    persist_excel()
    continue
single_product_flow(row)
```

具体插入点（天猫/抖音复用处方逻辑，拼多多/京东/快手按上表实现）：

- 天猫：`TmallShelve.start()` 调用 `single_handle` 前。
- 拼多多：`BasePDDSaleFlow.start()` 调用 `process_single_product` 前。
- 抖音：`DyShelvesSelenium.start()` 调用 `process_single_product` 前；保持批量写盘策略，禁售/校验失败计入待写批次。
- 京东：`JDDrug.start()` 调用 `single_process` 前；浏览器已关闭检查优先级高于校验。
- 快手：`KuaishouSaleSelenium.start()` 调用 `shelve` 前；按现有逐行写盘逻辑立即持久化。

建议的生命周期改造方式是保留现有 `start()` 作为“登录后商品处理”主体，在外层入口增加：

```python
runner.wait_for_login()
runner.prepare_shop_context()  # 读取页面 shopName；失败即返回
runner.start()
```

如果现有 `start()` 已经包含登录等待，则将 `prepare_shop_context()` 放在该等待成功之后、读取 Excel 和商品循环之前；对外仍保持原有启动命令不变。

为防止未来新增调用路径绕过 `start()`，单品入口可再保留一个轻量断言：若 checker 未通过则直接返回 False；该断言不重复发请求，只读取当前行决策上下文。

## 5. 状态、日志与失败策略

结果列状态：

- `禁售药，禁止上架`：服务返回列表命中，终态，后续运行继续跳过。
- `禁售校验失败，禁止上架：配置缺失/请求超时/响应非法/商品编号非法`：技术失败终态，禁止自动上架；人工修复配置或服务后清空该单元格再重试。
- 未命中时不写前置状态，继续原有成功/失败结果。

日志必须包含平台、脱敏店铺标识、商品编号、`originType`（已取得时）、决策和耗时；不得打印认证信息或完整响应。建议增加计数器：配置查询次数、禁售列表查询次数、命中数、校验失败数、放行数。

## 6. 时序

```mermaid
sequenceDiagram
    participant Runner as 平台Runner
    participant Gate as BannedChannelPreflight
    participant Config as 三方配置接口
    participant List as 禁售列表接口
    participant UI as 平台上架UI
    Runner->>Gate: platform, shopName, productCode
    Gate->>Config: listByPlatformAndShopName
    Config-->>Gate: ThirdShopConfig[]
    Gate->>List: listBannedProductsByOrigin(originType)
    List-->>Gate: Long[]
    alt productCode 命中
        Gate-->>Runner: BANNED / 禁售药，禁止上架
        Runner-->>Runner: 写结果并持久化，continue
    else 未命中
        Gate-->>Runner: ALLOWED
        Runner->>UI: 原有单品上架流程
    end
```

## 7. 测试方案

### 单元测试

- 平台值映射、店铺名清洗、商品编号规范化。
- 配置为空、多个冲突 `originType`、合法单配置。
- 禁售列表为空、重复值、字符串数字和非法值。
- HTTP 超时、非 2xx、非法 JSON、缺失 `data` 均返回 `CHECK_ERROR`。
- 配置和禁售列表缓存命中，第二个商品不重复请求。
- 命中结果文本严格等于 `禁售药，禁止上架`。
- 五个平台 provider 均能在登录完成后从 HTML mock 中解析 `shopName`，空 DOM、多个候选冲突和超时均阻断。

### 平台接入测试

对五个平台分别 mock checker 和单品入口，验证：

1. 命中时单品入口调用次数为 0，Excel 结果被写入并可在第二次运行跳过。
2. 未命中时单品入口调用一次且原有成功/失败状态不变。
3. 校验异常时不进入搜索、分类、草稿或提交动作。
4. 抖音批量写盘和其他平台逐行写盘策略均能持久化阻断结果。

### 验收场景

- 同一店铺两个商品只调用一次配置接口和一次禁售列表接口。
- 两个店铺或两个 `originType` 不共享错误缓存。
- 五个平台各准备一个命中商品，登录后先成功读取 `shopName`，最终均显示“禁售药，禁止上架”，浏览器网络日志中无上架提交请求。
- 服务恢复后，清空技术失败状态即可重试；已标记禁售的行不会自动重试。

## 8. 发布与回滚

分阶段发布：先在测试基础地址和单店铺开启，观察命中/失败计数；再逐平台放量。基础地址、超时和认证通过环境变量配置，禁止写死生产地址。

回滚只移除共享 checker 的调用和新增模块，不回滚 Excel 已写入的业务结果；“禁售药，禁止上架”保留为审计记录。若必须重试，人工确认商品状态后清空对应结果单元格。

## 9. 待确认项

1. 用真实页面确认五个平台节点是否位于 iframe、是否需要点击账号菜单后才渲染，以及异步渲染完成条件；当前已具备各平台候选选择器。
2. 测试/生产服务基础地址和认证是否沿用现有 `mall_app` BasicAuth。
3. `originType` 冲突配置是否允许按更新时间取最新，还是必须人工消歧。
4. “结果”列的正式字段名是否统一为当前 Excel 中的 `结果`（代码因历史编码显示为乱码）。
