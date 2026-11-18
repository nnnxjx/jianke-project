# 京东医院店上架（0.1.0）

京东「启石医院」门店上架 **药品便民预约核销卡（到店服务 / 电子卡）** 商品的 RPA 流程。
框架：`rpa_sdk` + `DrissionPage`；浏览器：`sincerely`（Sincerely Chromium，需显式 `executablePath`）。

## 本地直接运行

无需平台、RPA_BROWSER_SPEC_FILE、cdpEndpoint 或手动调试端口。SDK 启动浏览器，系统日志和业务日志统一输出控制台。

每个流程独立管理依赖：使用本目录的 `pyproject.toml`、`uv.lock`、`.python-version` 和 `.venv`；不激活根环境，不在根目录安装 SDK。

首次准备（仅在 `resources/wheels` 没有 SDK wheel 时需要构建一次）：

```powershell
cd e:\py-rpa\processes\jd-hospital-listing
uv build --wheel --out-dir resources\wheels ..\..\apps\rpa-sdk
uv lock
uv sync --locked
```

之后每次运行（validate 不启动浏览器；prepare/publish 先启动浏览器等待人工登录）：

```powershell
uv run --locked python src/main.py --input input.example.json --login-only
# 完成商家登录并关闭浏览器后：
uv run --locked python src/main.py --input input.example.json --output result.json
```

从仓库根目录运行也可以：

```powershell
.\processes\jd-hospital-listing\run-local.ps1 -LoginOnly
.\processes\jd-hospital-listing\run-local.ps1 -InputPath D:\rpa-work\jd-input.json
```

`browser.profileDir` 是固定店铺登录目录，不同店铺使用不同目录。`type=chrome` 时自动发现 Chrome；`type=sincerely` 不会自动查找，必须显式配置 `executablePath`（京东脚本同款为 `%LOCALAPPDATA%\Chromium\Application\chrome.exe`）。`keepOpen=true` 保留浏览器供检查；`prepare` 需 `limit=1` 且 `keepOpen=true` 以保留表单；`publish` 才执行真实上架。

## 模式

| 模式 | 行为 |
| --- | --- |
| validate | 仅校验 Excel 与字段，不启动浏览器 |
| prepare | 填写并保留表单（需 limit=1、keepOpen=true）供人工核对 |
| publish | 真实上架；`submitAction`：draft 保存草稿（默认）/ noList 提交暂不上架 / list 提交并上架 |

## Excel 与列

一行一个商品。必填列：`商品ID`/`id`、`商品名称`/`药品名称`、`价格`、`库存`；可选：`成本价`（单卡面值，缺省时用 `价格` 兜底）、`品牌`、`规格`、`商家SKU`（缺省=商品ID）。须有 `结果` 列用于写回。

**图片直接走接口**：按 `商品ID` 调 `GET {productApiBase}{商品ID}`，取 `mainData.product.productImageUrl` 作主图、`mainData.product.productImageList` 作详情图。Excel 的 `白底图`（本地路径）、`JFS`（链接）、`详情图`（分号分隔）仅作可选覆盖。

标题由流程固定拼装：`【付款后联系客服】<药品名称> <规格> 挂号诊疗拿药预约服务`，不可改动红字部分。

## 主图与 JFS（步骤 4-6）

- 默认（未配置 `jfsToolUrl`）：直接用接口主图 URL 作为主图链接上传。
- 配置 `jfsToolUrl` 后：下载接口主图 → 套「京东主图模板」（Pillow，坐标为占位）→ 生成 JFS（`generate_jfs` 为 TODO，待联调）。
- Excel 给了 `JFS` 时直接复用，跳过以上步骤。

## 日志和结果

`logging.level` 支持 DEBUG/INFO/WARNING/ERROR/CRITICAL，`format` 为 text 或 json。`JD_DEBUG=1` 恢复 SDK 全量日志。结果写回 Excel「结果」列与 `result.json`，失败截图存于工作目录 `screenshots/`。

## 测试和包校验

```powershell
uv run --locked python -m pytest tests -q
uv run --locked python build_package.py
```

仓库根目录：`python scripts/rpa-process.py validate processes/jd-hospital-listing/package.zip`。

## 待联调项（TODO）

- `workflows/jd.py`：所有 SELECTORS、`select_category` 列点选、详情图上传控件与顺序约束。
- `modules/image_tool.py`：`generate_jfs`（JFS 生成交互）与 `compose_template` 模板坐标；接口取图已实现。
- 「类别=电子卡」「主图类目=药品卡固定图片」「门店组=启石医院」「服务类型=不选择门店」等下拉文案以现有 SOP 为准，真实后台可能微调。
