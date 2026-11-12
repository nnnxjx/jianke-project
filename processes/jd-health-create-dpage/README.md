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
├── build_package.py        # 打包为 ZIP（含 SDK wheel）
├── run-local.ps1           # 本地一键运行
├── input.example.json      # 参数样例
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

## Excel 列口径

- 必填：`商品ID`、`商品规格`、`通用名`、`价格`、`库存`、`商家sku`、`批准文号`、`适应症`、`用法用量`、`包装清单`、`禁忌`、`贮藏`、`性状`、`不良反应`、`药物相互作用`、`规格`（与建品页填写对应）。
- 规格/价格/库存/商家sku 为第一组，第二组起为 `规格.1`/`价格.1`/…，最大组号由列名后缀自动探测。
- 运行后回写「结果」列：`上传成功` / `禁售未通过: …` / `控价未通过: …` / `失败(CODE): …`。

## 前置检查

- 禁售检查：`precheck.py` 内联的 `BannedChannelPreflight`，命中禁售列表则 `BANNED_BLOCKED` 并断链，绝不继续上架。
- 控价检查：`check_one_product`，低于最低价则 `PRICE_BLOCKED`。
- 通过 `precheckEnabled=false` 可整体关闭；`shopName` 可直给，否则从已登录页面自动读取。

## 环境变量（凭据）配置

禁售 + 控价前置检查所需的凭据**只从环境变量读取，源码 / lock / manifest 中均无任何默认值**（符合 `rpa-yaml.md` 第 95 行"密钥不落地"约定）。未配置时对应检查自动跳过并打 WARN（不阻断建品），但会失去禁售/控价防护，正式环境必须配齐。

| 环境变量 | 用途 | 取值 |
|---|---|---|
| `BANNED_CHANNEL_USERNAME` | 禁售渠道检查 HTTP Basic 用户名 | 如 `mall_app` |
| `BANNED_CHANNEL_PASSWORD` | 禁售渠道检查 HTTP Basic 密码 | 对应密码 |
| `PRICE_PRECHECK_AUTH` | 控价检查 Basic 凭据 | 格式 `user:password`（代码内部 Base64） |
| `BANNED_CHANNEL_BASE_URL`（可选） | 覆盖禁售网关地址 | 默认 `http://service-gateway.internal.jianke.com` |
| `BANNED_CHANNEL_TIMEOUT`（可选） | 禁售接口超时秒数 | 默认 `10` |

> `fetch_product_tag`（取商品搜索关键词）复用同一对 `BANNED_CHANNEL_USERNAME/PASSWORD`，无需单独配置。

**正式发布（平台）**：通过平台的 Secret / Nacos 配置中心登记上述变量，平台在拉起执行 Agent 时注入为进程环境变量。`rpa.yaml`（schemaVersion 1）无 `environment` 字段，密钥不应写进 manifest 默认值。

**本地联调**：运行前在 PowerShell 中导出，再启动流程（变量仅当前会话有效）：

```powershell
$env:BANNED_CHANNEL_USERNAME = "mall_app"
$env:BANNED_CHANNEL_PASSWORD = "JKapp.123"
$env:PRICE_PRECHECK_AUTH = "mall_app:JKapp.123"
uv run python src/main.py --input input.example.json --mode validate
```

## 注意事项

- 浏览器优先用 sincerely 的 Chromium（`LOCALAPPDATA/Chromium/Application/chrome.exe`），否则回退 Google Chrome；profile 目录自动配套。
