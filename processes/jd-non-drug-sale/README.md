# 京东非药类目上架（0.1.0）

## 本地直接运行

无需平台、RPA_BROWSER_SPEC_FILE、cdpEndpoint 或手动调试端口。SDK 启动浏览器，系统日志和业务日志统一输出控制台。

每个流程独立管理依赖。本流程使用本目录的 `pyproject.toml`、`uv.lock`、`.python-version` 和 `.venv`；不必激活环境，也不必在根目录安装 SDK。

首次准备（仅在 `resources/wheels` 没有 SDK wheel 时需要构建一次）：

```powershell
cd D:\workspace\mis\py-rpa\processes\jd-non-drug-sale
uv build --wheel --out-dir resources\wheels ..\..\apps\rpa-sdk
uv lock
uv sync --locked
```

之后每次运行：

```powershell
uv run --locked python src/main.py --input input.example.json --login-only
# 完成商家登录并关闭浏览器后：
uv run --locked python src/main.py --input input.example.json --output result.json
```

默认 mode=validate，只校验 Excel 与价格。表格的 `价格` 列是市场价，京东价需由 `京东价` 列或 `pricing.jdPriceMultiplier` 提供（示例为占位值 1，正式运行前必须改）。prepare/publish 会先启动浏览器并等待人工登录，登录成功后自动继续。`--login-only` 只登录不跑流程。

从仓库根目录运行也可以：

```powershell
.\processes\jd-non-drug-sale\run-local.ps1 -LoginOnly
.\processes\jd-non-drug-sale\run-local.ps1 -InputPath D:\rpa-work\jd-input.json
```

启动器使用绝对项目路径，强制选择此流程 `.venv`；即使终端激活了根环境，也不使用 `--active`。直接使用 uv 时如设置过 `UV_PROJECT_ENVIRONMENT`，请先清除该变量，避免覆盖默认目录。`uv run --project` 不切换当前目录，手写命令的入口和参数路径应相对当前工作目录。

独立部署：解压 package.zip 到任意目录，执行 `uv sync --locked --no-dev`，再使用同样的 `uv run --locked --no-dev python src/main.py ...`。SDK wheel 随包携带，源码入口只加载已安装的 SDK；首次同步需要联网下载其他依赖。

依赖更新：在流程目录使用 `uv add 包名` 或 `uv lock --upgrade-package 包名`，提交 pyproject.toml 和 uv.lock。requirements.lock 为平台兼容文件，由构建脚本导出完整运行依赖，不手工修改。

构建（流程目录下）：

```powershell
uv run --locked python build_package.py
# 仅当需要把仓库 SDK 源码重新构建成 wheel 时：
uv run --locked python build_package.py --rebuild-sdk
uv sync --locked
```

常规构建校验现有锁，不刷新依赖版本；显式重建 SDK 后更新 wheel、uv.lock 和 requirements.lock。ZIP 不包含 .venv、工作目录、Excel 或登录数据；不必为每次构建重新创建环境。配置细节见 DESIGN.md。

browser.profileDir 是固定店铺登录目录，不同店铺使用不同目录。type=chrome 时自动发现 Chrome；type=sincerely 不会自动查找，必须显式配置 executablePath（京东脚本同款为 `%LOCALAPPDATA%\Chromium\Application\chrome.exe`）。keepOpen=true 保留浏览器供检查；下次运行前关闭该窗口。keepOpen=false 执行结束关闭本次启动的浏览器。prepare/publish 启动后若检测到未登录会等待人工登录（默认最多 600 秒，可用 --wait-login-seconds 调整）。headless=true 不适用于人工登录。

mode=validate 只校验 Excel，不启动浏览器；prepare 需 limit=1 和 keepOpen=true，填写后保留表单；publish 才执行真实上架。示例默认 validate。移除 limit 可处理整表，首个失败后停止。validate 的成功不代表已上架。

--input 优先于 RPA_INPUT_FILE，--output 优先于 RPA_OUTPUT_FILE；参数文件里的相对 excelPath/workDir/profileDir/executablePath 相对该参数文件。默认工作目录为参数文件旁 jd-non-drug-work。登录配置和检查点均按店铺独占。

## Excel 与价格

一行一个单规格商品。商品 ID 同时作为默认货号与商家 SKU。

支持两种表：**完整表**（列名与仓库既有的 `../../data/jd1.xlsx` 一致）和**简表**（本目录 `data.xlsx`：ID / 商品名称 / 规格 / 价格）。完整表列如下：

| 列 | 必填 | 说明 |
| --- | --- | --- |
| 商品ID | 是 | 健客商品 ID，用于取图、货号和幂等键 |
| 通用名 / 品牌 | 否 | 品牌缺省取输入 brand；页面存在同名属性字段时才填写 |
| 商品规格 | 是 | 用于“规格信息”下拉匹配 |
| 类目一 / 类目二 / 类目三 | 是 | 京东类目逐级名称，一级含医药、药品、OTC、处方药、中药材即拒绝 |
| 类目四 | 否 | 有值时按四级选择 |
| 批准文号 | 否 | 页面存在该字段才填写 |
| 剂型 / 药品剂型 / 商品类别 / 国产\|进口 / 药品分类 | 否 | 页面存在同名属性字段时才填写 |
| 规格 | 是 | 销售规格值，写入销售属性 |
| 价格 | 是 | 基准价 |
| 库存 | 是 | 非负整数 |
| 商家sku | 否 | 缺省为商品 ID |
| 商品标题 / 标题 | 否 | 缺省不改页面标题；超过 60 字符直接拒绝 |
| 京东价 / 市场价 | 否 | 缺省由 `价格 × pricing.jdPriceMultiplier / marketPriceMultiplier` |
| 规格.1 / 价格.1 / 库存.1 / 商家sku.1 | 否 | 多规格，当前仅处理单规格，属后续扩展 |

简表（`data.xlsx`）没有类目、库存、商家 SKU、批准文号、品牌等列，按以下规则处理：

- `ID` → 商品 ID，同时作为货号与商家 SKU；`商品名称` → 商品标题；`规格` → “规格信息”下拉匹配值。
- 销售规格（`规格` 列仅在完整表中表示销售规格值）在简表中为空，跳过销售属性填写。
- 类目由入参 `categories` 提供（至少三级，整表共用），库存由入参 `stock` 提供；二者缺一即 `INPUT_INVALID`。
- `价格` 列即市场价（划线参考价）；京东价取 `京东价` 列，没有则 `价格 × pricing.jdPriceMultiplier`，两者都缺则 `PRICING_REQUIRED`。
- 示例中的 `categories` 与 `stock` 是占位值，正式运行前必须按实际店铺类目和库存修改。
- `data.xlsx` 存在完全重复的行（例如第 3 行与第 14 行），默认报 `INPUT_INVALID`；设置 `skipDuplicates=true` 可跳过重复行（跳过会打 WARNING 日志）。

原工作簿只读。京东价、市场价按 Decimal 四舍五入至分，须满足 `0 < 京东价 <= 市场价`。表格没有单独售价列时，京东价系数由 `pricing.jdPriceMultiplier` 提供。

## 类目选择

类目来源：完整表的 `类目一 / 类目二 / 类目三 / 类目四` 列，或简表的入参 `categories`（至少三级，整表共用）。类目层级来自表格/入参本身，流程不做类目映射或猜测。

选类策略为**搜索优先、逐级兜底**：

1. 若类目页出现搜索框（选择器 `categorySearch`），输入**末级类目名**（如 `私处护理`）；
2. 在搜索候选（`searchOptions`）里查找**完整路径完全相等**的项——即 `一级 > 二级 > 三级` 拼起来与入参完全一致才点击。匹配用的路径会先去掉空格、`>`、`/`，只比纯文字，避免同名不同路径选错类目；
3. 命中则点击候选，记日志 `category.searched`；
4. 以下任一情况回退到**逐级点选**（按原逻辑一级级点开列并点中目标项，并重载页面清除搜索框残留状态），记日志 `category.search_fallback`：
   - 页面没有搜索框；
   - 搜索后 15 秒内没有完全匹配的候选（`PAGE_TIMEOUT`）；
   - 候选点击失败（`PAGE_LAYOUT_CHANGED`）。

兜底路径与改造前一致，保证无搜索框或搜索不可用时仍可正常上架。点击确认进入商品编辑页的「下一步」按钮已兼容「下一步 / 确定 / 确认」文案。所有选择器（含 `categorySearch`、`searchOptions`、`next`）均可通过 `inputs.selectors` 覆盖，无需改代码。

`searchOptions` 当前为保守选择器（`dropdown` 下的 `li` 或 `role="option"`），需真实后台确认后视情况收紧。若实测出现 `category.search_fallback` 且本应走搜索，请把业务日志与搜索结果 DOM 片段反馈，以便修正选择器。

## 日志和重跑

logging.level 支持 DEBUG/INFO/WARNING/ERROR/CRITICAL，format 为 text 或 json。当前只输出 stdout，不生成 logs.ndjson。系统日志包含 Excel、图片下载、浏览器生命周期；业务日志包含商品 ID、名称、类目、Excel 行号、批次位置、步骤开始/完成/失败及耗时。

结果使用 logOutput=console、executionId、status、items；工作目录保留 images、失败截图、checkpoints.json。已有成功记录跳过；SUBMITTING/SUBMIT_UNKNOWN 需核对商家后台后再处理检查点，不自动重复点击提交。不要跨店铺共用工作目录。

异常退出可能保留流程 .run.lock，先确认旧进程结束再移除；浏览器目录采用 OS 文件锁，进程退出释放，但仍打开的浏览器会被占用检测拒绝。

## 测试和包校验

```powershell
uv run --locked python -m pytest tests -q
```

仓库根目录：`python scripts/rpa-process.py validate processes/jd-non-drug-sale/package.zip`。本地动态页面联调不代表真实上架；平台结构化日志采集和浏览器托管属于后续扩展。

## 待联调项

主图弹窗上传控件与缩略图计数、运费模板默认项、商品标题长度上限、多规格（Excel `规格.1/.2`）均待真实后台确认；所有选择器可通过 inputs.selectors 覆盖，无需改代码。
