# 天猫极致建品（tmall-sale）

独立打包的 RPA 流程：使用 Selenium + undetected-chromedriver 在天猫商家后台进行极致建品（商品上架），
上架前做禁售渠道 + 控价前置检查。

## 目录结构
- `src/main.py`：流程主入口
- `src/common/`：内联的通用依赖（`utils`、`service`），凭据内置默认值，可用环境变量覆盖
- `drivers/chromedriver134.exe`：绑定 Chrome 134 的驱动

## 运行
本地（已安装 uv）：
```powershell
.\run-local.ps1 -InputPath .\input.example.json
```
或通过发布 CLI：`rpa-process package processes/tmall_sale`

## 环境变量（均为可选，未设置时回退到内置默认值，便于开箱即用）
- `BANNED_CHANNEL_BASE_URL`：默认内网地址 `http://service-gateway.internal.jianke.com`
- `BANNED_CHANNEL_USERNAME` / `BANNED_CHANNEL_PASSWORD`：禁售渠道/网关 HTTP Basic 凭据，默认 `mall_app` / `JKapp.123`
- `PRICE_PRECHECK_AUTH`：控价服务 `user:password`，默认 `ofc_app:f9b2b1dcd9c928de`

## 任务参数
- `excelPath`（必填）：商品 Excel 路径
- `workDir`（可选）：工作目录，结果 Excel（`<excel名>-result.xlsx`）与结果 JSON（`result.json`）均写入此处

## 结果 JSON
平台执行时 Agent 注入 `RPA_OUTPUT_FILE`，流程把结构化结果写到该路径；本地可用 `--output` 指定：

```powershell
python src/main.py --input input.example.json --output result.json
```

结果结构与 `schemas/result.json` 对齐：`status` / `items[]` / `errorCode` / `logOutput` / `executionId`；每条商品一条 `item`（`productId` / `row` / `status` / `errorCode` / `message` / `durationMs`），每处理完一条即增量落盘。
