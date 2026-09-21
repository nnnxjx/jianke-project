# 拼多多非药类目上架（1.1.0）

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

默认 mode=validate 且 pricing 为空，执行商品校验前需填写真实售价规则；--login-only 不需要 Excel 或价格规则。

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

mode=validate 只校验 Excel，不启动浏览器；prepare 需 limit=1 和 keepOpen=true，填写后保留表单；publish 才执行真实上架。示例默认 validate。移除 limit 可处理整表，首个失败后停止。validate 的成功不代表已上架。

--input 优先于 RPA_INPUT_FILE，--output 优先于 RPA_OUTPUT_FILE；参数文件里的相对 excelPath/workDir/profileDir/executablePath 相对该参数文件。默认工作目录为参数文件旁 pdd-non-drug-work。登录配置和检查点均按店铺独占。

## Excel 与价格

一行独立单规格商品。id/产品ID、商品名称、库存、规格、商家商品编号；品牌依次取 Excel 品牌、输入 brand、接口 brandName。原工作簿只读。商品标题优先使用同名可选列，否则名称加规格；超过 60 字符时保留完整名称，不截断名称。

pricing.groupMultiplier/singleMultiplier/referenceMultiplier 分别乘 Excel “价格”，Decimal 四舍五入至分；或 Excel 提供拼单价、单买价、商品参考价。须满足拼单价 < 单买价 < 参考价。discount 可选，不传沿用页面值。售价规则尚需业务确认，示例不设置默认加价。

## 日志和重跑

logging.level 支持 DEBUG/INFO/WARNING/ERROR/CRITICAL，format 为 text 或 json。当前只输出 stdout，不生成 logs.ndjson。系统日志包含 Excel、图片下载、浏览器生命周期；业务日志包含商品 ID、名称、规格编码、Excel 行号、批次位置、步骤开始/完成/失败及耗时。

结果使用 logOutput=console、executionId、status、items；工作目录保留 images、失败截图、checkpoints.json。已有成功记录跳过；SUBMITTING/SUBMIT_UNKNOWN 需核对商家后台后再处理检查点，不自动重复点击提交。不要跨店铺共用工作目录。

异常退出可能保留流程 .run.lock，先确认旧进程结束再移除；浏览器目录采用 OS 文件锁，进程退出释放，但仍打开的浏览器会被占用检测拒绝。

## 测试和包校验

```powershell
uv run --locked python -m pytest tests -q
uv run --locked python tests/browser_smoke.py
```

仓库根目录：`python scripts/rpa-process.py validate processes/pdd-non-drug-sale/package.zip`。本地动态页面联调不代表真实上架；平台结构化日志采集和浏览器托管属于后续扩展。
