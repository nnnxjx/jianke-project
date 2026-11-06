# 拼多多非药类目上架（1.2.0）

## 平台目录发布

在仓库根目录执行 `python apps/process-cli/rpa-process.py validate processes/pdd-non-drug-sale` 验证目录；平台已有流程升级时，在流程详情上传构建得到的 `package.zip` 发布 1.2.0。不要为已有编码再次执行 create。结果契约 `schemas/result.json` 必须保留在源码目录并随 Git 提交；`.gitignore` 仅用 `/result.json` 忽略根部运行结果，不能用 `result.json` 误忽略结果 Schema。CLI 会输出具体缺失文件路径。

## 独立采集器械、食品类目基础字段

只保留 Python 采集入口，不需要命令行参数或采集配置文件。直接执行：

```powershell
python D:\workspace\mis\py-rpa\processes\pdd-non-drug-sale\src\collect_fields.py
```

也可以在 IDE 直接运行该文件。脚本优先使用流程目录已有的 `.venv`；独立环境首次安装依赖使用 `uv sync --locked --project D:\workspace\mis\py-rpa\processes\pdd-non-drug-sale`。启动后自动打开分类页，登录未完成时最多等待 10 分钟；在浏览器完成登录后自动开始采集，无需关闭窗口重启。

默认设置集中在脚本顶部 `CONFIG`，与上架参数分开。默认复用 Sincerely 浏览器和 `D:\rpa-work\browser-profiles\pdd-shop-01` 登录目录；运行前先关闭使用该目录的旧浏览器。默认 `roots: []` 匹配所有名称包含“器械”或“食品”的一级分类，逐层遍历全部末级子分类；如需调整店铺、品牌或采集范围，直接编辑 `CONFIG`。脚本只读取详情页，不填写详情字段、不保存、不提交商品。

展开分类时沿当前页面继续点击下一级，不刷新分类页；切换兄弟类目时只点击变化的层级，进入详情前保留已选末级分类。从详情页采集完成后，才重新打开分类页恢复下一个目标路径。

默认输出 `field-collector-output/器械食品-空白基础字段.xlsx` 和同名 JSON 检查点。Excel 三张表分别为“空白基础字段”（必填/选填、类型、提示、限制、options 采集状态）、“下拉选项”（逐个选项文本/值/禁用状态）和“采集状态”（逐类目状态）。只有空白字段会列入；默认值已填字段和隐藏字段跳过。选项值无法从页面取得时保持空白，不用文本伪造值。时间为 UTC ISO 8601。

分类页自动使用食品商品 `906086` 的品牌、器械商品 `896138` 的注册证号和品牌，复用上架流程“匹配器械标品 → 选择品牌 → 选择营养食品类型 → 进入详情”的处理。参考信息从商品详情接口读取并在本次运行缓存，不下载参考商品图片；需要连通该内部接口。参考商品仅用于分类页前置验证，目标子分类仍逐个遍历。品牌或证书在某个类目下无匹配时，会记录该类目的失败原因。

如果“营养食品类型”已经有默认选中值，采集器保留当前值继续；只有字段为空时才查找并选择“普通膳食营养食品”。

分类页出现“保健品批准文号”时自动填写食品参考商品 `906086` 接口的 `approvalNumber`（兼容 `approverNumber`），回读确认后再进入详情；字段不存在时跳过，接口缺少批准文号时记录明确错误。

支持标签前带必填星号 `*` 的输入框。选择品牌、营养食品类型后，在等待详情入口期间持续检查并填写延迟出现的批准文号输入框。

如个别子分类需要其他品牌/证书，在脚本 `CONFIG["categoryDefaults"]` 里按完整类目路径覆盖前置值：

```python
CONFIG["categoryDefaults"] = {
    "一级分类 > 二级分类 > 末级分类": {
      "approvalNumber": "实际注册证号",
      "brand": "实际品牌名称",
      "nutritionType": "普通膳食营养食品"
    }
}
```

前置值缺失且详情入口不可用时记为 `BLOCKED`，不随意选择品牌/标品。字段列表和 options 取当前页面实际呈现；搜索下拉、级联选项和滚动未完成列表记为 `PARTIAL`。选项触发的条件字段不属于当前观测结果，未执行条件分支穷举。`SUCCEEDED` 仅表示当前可见表单和可枚举选项读取完成。退出码 0 表示目标遍历完成且记录全部成功，1 表示存在未完成或失败。

每类目完成后刷新 JSON 和 Excel，重跑跳过成功类目并重试其他类目；修改 `CONFIG` 中的 `roots`、`selectors`、`categoryDefaults` 或店铺登录目录后须使用新输出路径。`"limit": 1` 可调试一个末级类目，达到限制时 JSON 标记 `LIMIT_REACHED`。遇到店铺页面结构差异可在 `CONFIG["selectors"]` 覆盖 `categoryColumns`、`categoryItems`、`basicRoot`、`fieldRows`（CSS），例如 `"basicRoot": "#basic-info"`；基本信息区域或类目列未识别时会报告错误，不将其当成空结果成功。运行产生的 JSON 仅用于断点续跑，不是输入参数文件。

## 本地直接运行

无需平台、RPA_BROWSER_SPEC_FILE、cdpEndpoint 或手动调试端口。SDK 启动 Chrome，系统日志和业务日志统一输出控制台。

每个流程独立管理依赖。本流程使用本目录的 `pyproject.toml`、`uv.lock`、`.python-version` 和 `.venv`；不必激活环境，也不必在根目录安装 SDK。

```powershell
cd D:\workspace\mis\py-rpa\processes\pdd-non-drug-sale
uv sync --locked
uv run --locked python src/main.py --input input.example.json --login-only
# 完成商家登录并关闭浏览器后：
uv run --locked python src/main.py --input input.example.json --output result.json
```

本地运行默认 mode=publish；验证 Excel 时可显式设置 mode=validate，开发时也可选择 prepare；Excel 只需提供“价格”列，拼单价使用该价格，单买价自动加 5 元，商品参考价不填写。开发者调试单品可在本地 JSON 增加 `limit: 1`。平台任务参数只有 Excel；平台启动时设置 `RPA_EXECUTION_SOURCE=platform`，流程强制 mode=publish，任务页不提供校验模式，确保提交任务即执行真实上架。--login-only 不需要 Excel 或价格字段。

从仓库根目录运行也可以：

```powershell
.\processes\pdd-non-drug-sale\run-local.ps1 -LoginOnly
.\processes\pdd-non-drug-sale\run-local.ps1 -InputPath D:\rpa-work\pdd-input.json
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

browser.profileDir 是固定店铺登录目录，不同店铺使用不同目录。默认自动发现 Chrome，可用 executablePath 指定位置。keepOpen=true 保留浏览器供检查；下次运行前关闭该窗口。keepOpen=false 执行结束关闭本次启动的浏览器。首次登录、登录过期时使用 --login-only。headless=true 不适用于人工登录。

本地运行和平台任务都默认 mode=publish，执行真实上架；验证 Excel 时，在本地 JSON 显式设置 mode=validate；mode=prepare 需 limit=1 和 keepOpen=true，填写后保留表单。平台来源会强制 publish，忽略客户端传入的 mode。移除 limit 可处理整表，首个失败后停止。validate 的成功不代表已上架。

--input 优先于 RPA_INPUT_FILE，--output 优先于 RPA_OUTPUT_FILE；参数文件里的相对 excelPath/workDir/profileDir/executablePath 相对该参数文件。默认工作目录为参数文件旁 pdd-non-drug-work。登录配置和检查点均按店铺独占。

## Excel 与价格

一行独立单规格商品。Excel 只需要 ID 和价格两列；标题、规格、品牌、非药品属性由当前商品详情接口补齐，库存默认 10。工作表名称不存在时自动使用第一个非空工作表，重复 ID 按独立行处理。原工作簿只读。

Excel 必须提供“价格”列，程序按 Decimal 四舍五入至分：拼单价=价格，单买价=价格+5 元，商品参考价不读取、不填写、不拦截。缺少列时会提示文件路径、工作表和缺少的表头；单元格为空或非数字时会提示具体行和字段。`input.json` 不配置价格倍率。商品处理到当前行后才请求该商品详情接口，分类关键词使用接口返回的“品牌 brandName + 通用名 commonTitle”，不会预取整批详情。所有输入/点击动作默认随机等待 1 至 3 秒，可用 actionDelayMinSeconds/actionDelayMaxSeconds 调整。discount 可选，不传沿用页面值。分类进入商品编辑页后会等待页面 readyState、loading 控件消失和轮播图区域就绪，再额外等待 `pageSettleSeconds`（默认 3 秒）；图片按单张上传，`uploadSettleSeconds` 默认 3 秒，用于等待页面缩略图和上传计数稳定，单张最长等待 120 秒。

## 日志和重跑

logging.level 支持 DEBUG/INFO/WARNING/ERROR/CRITICAL，format 为 text 或 json。当前只输出 stdout，不生成 logs.ndjson。系统日志包含 Excel、图片下载、浏览器生命周期；业务日志包含商品 ID、名称、规格编码、Excel 行号、批次位置、步骤开始/完成/失败及耗时。

结果使用 logOutput=console、executionId、status、items；每个 item 都包含 `uploadStatus`（PENDING/SUCCEEDED/FAILED/SKIPPED/NOT_ATTEMPTED），失败时包含 `uploadErrorCode/uploadErrorMessage`，用于区分当前商品图片上传结果和整个批次结果。工作目录保留 images、失败截图、checkpoints.json。已有成功记录跳过；历史 SUBMITTING 检查点不再拦截重试，提交未确认统一记录为普通 FAILED/PAGE_TIMEOUT。不要跨店铺共用工作目录。

异常退出可能保留流程 .run.lock，先确认旧进程结束再移除；浏览器目录采用 OS 文件锁，进程退出释放，但仍打开的浏览器会被占用检测拒绝。

## 测试和包校验

```powershell
uv run --locked python -m pytest tests -q
uv run --locked python tests/browser_smoke.py
```

仓库根目录：`python apps/process-cli/rpa-process.py validate processes/pdd-non-drug-sale/package.zip`。本地动态页面联调不代表真实上架；平台结构化日志采集和浏览器托管属于后续扩展。


## 商品属性

详情页若出现“保质期”“生产日期”“产地”“食品生产许可证编号”，流程会执行对应属性填充：保质期取详情 `massDate`（天）；生产日期按 `effectivePeriodDate - massDate天` 计算后通过日期选择器选择；批准文号中含 G 时产地选“中国大陆”，含 J 时选“其他海外地区”；许可证编号填写详情 `approvalNumber`。属性字段不存在时跳过，不新增猜测属性。
## 平台任务 Excel 参数

`excelPath` 在 `rpa.yaml` 中声明为 `type: string` + `format: excel`。平台创建任务时可上传 `.xlsx/.xls`，执行服务会下载到本次执行工作目录，并把绝对路径写入 `RPA_INPUT_FILE` 对应的 JSON 参数对象；流程现有 `excelPath` 读取方式保持不变。也可切换为手动填写 Agent 机器本地路径。首次使用新上传控件时需发布该 manifest 版本；平台会兼容旧版仅声明 string 的 `excelPath`。


## 任务参数表单与平台执行模式（2026-11-04）

Web 创建的任务只需提供商品 Excel；过滤、调试数量和等待等参数使用流程默认值。平台执行固定正式发布。`mode=validate/prepare/publish` 是本地开发 JSON 的可选设置，不通过平台任务界面传递。


## 流程创建任务表单精简（2026-11-04）

Web 平台任务只需 Excel 并将执行固定为正式 publish 上架；mode/limit/filter/等待参数不在任务表单中。开发时仍可通过本地 JSON 可传 mode=validate/prepare/publish，缺省 publish；验证时显式指定 mode=validate，借助 limit 等参数小批量试跑。
