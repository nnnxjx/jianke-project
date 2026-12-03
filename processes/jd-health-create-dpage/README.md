# 京东健康极致建品（jd-health-create-dpage）

使用 DrissionPage 在**京东健康商家后台**自动创建极致发品：药品标品库查询建品 → 规格/SKU/物流填写 → 提交并上架，含规格归一化与禁售+控价前置检查。

本流程是 `src/jd_health_create_dpage` 按 `processes/` 标准包结构重写后的**自包含**版本：不再依赖仓库 `common` 包，禁售/控价 HTTP 检查已内联到 `src/modules/precheck.py`。

## 目录结构

```
jd-health-create-dpage/
├── rpa.yaml                # 流程清单（入口/参数/结果 Schema）
├── pyproject.toml          # 依赖 + 内嵌 rpa-sdk wheel
├── requirements.lock       # uv export 生成
├── uv.lock
├── build_package.py        # 打包为平台流程 ZIP（含 SDK wheel）
├── build_exe.ps1            # Windows EXE 构建脚本
├── jd-health-create-dpage.spec # PyInstaller 目录式 EXE 配置
├── run-exe.bat              # EXE 交付目录中的启动器
├── run-local.ps1            # 本地一键运行
├── input.example.json      # 通用参数样例
├── schemas/result.json     # 结果 Schema（开启采集）
├── examples/               # 成功/失败结果样例
├── src/
│   ├── main.py             # 入口：--input/--output/--login-only 契约
│   ├── modules/
│   │   ├── catalog.py      # Excel 读写 / 规格解析 / FlowError
│   │   ├── selectors.py    # 京东后台选择器与 JS 片段
│   │   ├── normalize.py    # 规格归一化（HTTP 服务）
│   │   ├── precheck.py     # 禁售+控价前置检查（自包含，原 common.service 内联）
│   │   └── runtime.py      # 结果落盘 Runtime（原子写 RPA_OUTPUT_FILE）
│   └── workflows/
│       └── jd.py           # 京东后台页面对象 HealthPage
└── tests/
```

## 本地运行

```powershell
# 1) 准备虚拟环境（首次）
cd processes/jd-health-create-dpage
uv sync --locked --no-dev        # 或 uv venv + uv pip install -r requirements.lock

# 2) 运行
python src/main.py --input input.example.json --output work/result.json
# 仅打开登录窗口
python src/main.py --login-only
# 仅校验（不启浏览器）
python src/main.py --input input.example.json --mode validate
```

## Windows EXE 交付

在 Windows 开发机安装 Python 3.12 和 `uv`，于流程目录运行：

```powershell
.\build_exe.ps1
```

构建结果位于 `dist/jd-health-create-dpage/`。将整个目录压缩交给使用者，不能只发送 EXE；目录内还包含运行时依赖、`input.json` 和 `run.bat`。使用者将商品工作簿放入该目录并按需编辑 `input.json` 中的 `excelPath`、`workDir`，然后双击 `run.bat`。首次启动前需确认机器已安装 Chrome 或 sincerely Chromium，并可以访问流程需要的内部服务。

此 EXE 是本机启动版，不替代 `build_package.py` 生成的平台流程 ZIP。EXE 默认使用旁边的 `work/` 保存运行结果与浏览器 profile，交付目录需要可写。

## Excel 列口径

- 必填：`商品ID`、`商品规格`、`通用名`、`价格`、`库存`、`商家sku`、`批准文号`、`适应症`、`用法用量`、`包装清单`、`禁忌`、`贮藏`、`性状`、`不良反应`、`药物相互作用`、`规格`（与建品页填写对应）。
- 规格/价格/库存/商家sku 为第一组，第二组起为 `规格.1`/`价格.1`/…，最大组号由列名后缀自动探测。
- 运行后回写「结果」列：`上传成功` / `禁售未通过: …` / `控价未通过: …` / `处方限量未通过: …` / `失败(CODE): …`。

## 药品处方限量

标品设置弹框会展示「药品处方限量，最多创建N盒装商品」。最终上架规格只保留表格中件数不超过该限量的规格：

- 部分规格超限：合规规格正常上架，结果列记录「实际上架规格」和「未上架规格/原因」。
- 全部规格超限：该商品失败，结果列写 `处方限量未通过: …`，继续处理下一行。
- 用于触发 SKU 图片渲染的临时件数不受限量限制，收尾时删除，不属于最终上架规格。

## 前置检查

- 禁售检查：`precheck.py` 内联的 `BannedChannelPreflight`，命中禁售列表则 `BANNED_BLOCKED` 并断链，绝不继续上架。
- 控价检查：`check_one_product`，低于最低价则 `PRICE_BLOCKED`。
- 通过 `precheckEnabled=false` 可整体关闭；`shopName` 可直给，否则从已登录页面自动读取。

## 多店铺与登录

平台参数 `shopName` + `phone` 决定本次跑哪个店、用哪个账号。缓存按「手机号 + 店铺」命中：

```
%LOCALAPPDATA%\RpaJd\profiles\jd_<手机号>_<店铺名 md5 前 8 位>\
└─ Default\Network\Cookies
```

例：`jd_13800138000_353c24a2`（目录全 ASCII，中文店名只留在 `profiles.json` 索引和日志里）。

启动时按状态分流：

| 状态 | 判定 | 动作 |
|---|---|---|
| `VALID_SAME` | 能读到店名且等于 shopName | 直接跑，不登录 |
| `VALID_OTHER` | 已登录但是别的店 | `SHOP_MISMATCH` 退出，不猜 |
| `EXPIRED_RELOGIN` | 被重定向到 passport 登录页 | 先提交一次账号密码，按页面要求完成验证 |
| `BROKEN_RECOVERED` | 读不到店名 | 清 cookie 后打开登录页，先提交账号密码 |

创建任务时，可成对填写 `loginAccount` 和 `loginPassword`，也可成对配置 Agent 环境变量
`JD_LOGIN_ACCOUNT` 和 `JD_LOGIN_PASSWORD`。缺少成对配置且现有会话失效时，流程等待人工登录。
平台会把任务参数存入快照。如需避免密码进入快照，请用 Agent 环境变量配置账号密码。

只在提交密码后出现明确的短信验证提示或京东主动切换到短信表单时取码。流程在当前页完成验证，
保留密码提交后的页面状态；需要点击发码时先申请平台 OTP 会话。京东已发出的短信可从同通道
查询本轮未过期、未消费的消息。遇到滑块由操作员在浏览器完成，未完成会返回 `LOGIN_CAPTCHA_REQUIRED`。
密码错误直接报告，普通的「短信登录」入口不会触发自动取码。登录后会核对目标店铺。

`shopName` 与 `phone` 都不传时，已配置的登录账号使用独立缓存目录；未配置账号时继续沿用浏览器默认数据目录。

收信手机号优先取平台参数 `phone`，其次本地 `shops.json`（模板见 `shops.example.json`）：

```json
{
  "shops": { "方舟健客大药房京东旗舰店": { "phone": "13800000000" } },
  "default": { "phone": "13800000000" }
}
```

| 环境变量 | 说明 |
|---|---|
| `JD_LOGIN_ACCOUNT` / `JD_LOGIN_PASSWORD` | 任务未设置账号密码时成对使用 |
| `JD_SHOPS_FILE` | 店铺配置路径，默认流程目录下 `shops.json` |
| `RPA_JD_PROFILE_ROOT` | 缓存根目录，默认 `%LOCALAPPDATA%\RpaJd\profiles` |
| `JD_OTP_BASE_URL` | 平台 OTP 地址，默认 `http://rpa-platform-api.dev.jianke.com`；也认 `RPA_CENTER_URL` |
| `JD_OTP_CHANNEL_ID` | 显式指定短信通道；不填则按手机号自动查找关键字含「京东」的通道 |
| `JD_SMS_CODE` | 直接给定验证码，仅本地联调 |
| `JD_SMS_CODE_TIMEOUT` | 等码超时秒数，默认 120 |
| `JD_LOGIN_CAPTCHA_WAIT` | 滑块/人机校验人工等待秒数，默认 120 |

同一个缓存目录同时只能有一个浏览器：进程先抢文件锁，抢不到报 `PROFILE_BUSY`。

## 环境变量（凭据）配置

禁售 + 控价前置检查凭据**内置默认值，开箱即用**，无需逐台机器配置：

- `BANNED_CHANNEL_USERNAME` / `BANNED_CHANNEL_PASSWORD`：默认 `mall_app` / `JKapp.123`
- `PRICE_PRECHECK_AUTH`：默认 `ofc_app:f9b2b1dcd9c928de`（格式 `user:password`，代码内部 Base64）
- `BANNED_CHANNEL_BASE_URL`（可选）：默认 `http://service-gateway.internal.jianke.com`
- `BANNED_CHANNEL_TIMEOUT`（可选）：默认 `10`

环境变量可覆盖默认值；未覆盖时直接使用内置默认值，前置检查照常执行（不再因缺失而跳过）。

> `fetch_product_tag`（取商品搜索关键词）复用同一对 `BANNED_CHANNEL_USERNAME/PASSWORD`，无需单独配置。

> 注：此包早期遵循 `rpa-yaml.md` 第 95 行"密钥不落地"约定（源码不内置任何默认值），现已改为内置默认值以省去逐台配置；如需生产隔离，仍可通过平台 Secret / Nacos 注入同名环境变量覆盖默认值。

**本地联调**：默认值已可直接运行；如需覆盖，在 PowerShell 中导出后再启动（变量仅当前会话有效）：

```powershell
$env:BANNED_CHANNEL_USERNAME = "mall_app"
$env:BANNED_CHANNEL_PASSWORD = "JKapp.123"
$env:PRICE_PRECHECK_AUTH = "ofc_app:f9b2b1dcd9c928de"
uv run python src/main.py --input input.example.json --mode validate
```

## 注意事项

- 平台运行优先遵循 Agent 下发的浏览器类型和可执行文件；没有平台规格时，本地运行优先用 sincerely 的 Chromium（`LOCALAPPDATA/Chromium/Application/chrome.exe`），否则回退 Google Chrome。指定类型未安装时明确报错，不静默切换；profile 目录自动配套。
