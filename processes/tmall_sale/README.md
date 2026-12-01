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
发布前可用 `rpa-process validate processes/tmall_sale` 校验流程包。

## 环境变量（均为可选，未设置时回退到内置默认值，便于开箱即用）
- `BANNED_CHANNEL_BASE_URL`：默认内网地址 `http://service-gateway.internal.jianke.com`
- `BANNED_CHANNEL_USERNAME` / `BANNED_CHANNEL_PASSWORD`：禁售渠道/网关 HTTP Basic 凭据，默认 `mall_app` / `JKapp.123`
- `PRICE_PRECHECK_AUTH`：控价服务 `user:password`，默认 `ofc_app:f9b2b1dcd9c928de`

## 任务参数
- `excelPath`（必填）：商品 Excel 路径
- `workDir`（可选）：工作目录，结果 Excel（`<excel名>-result.xlsx`）与结果 JSON（`result.json`）均写入此处
- `shopName` 是平台必填项，填写千牛工作台显示的店铺名称。流程登录后会核对实际店铺。
- `loginPhone` 是平台必填项，填写账号绑定的 11 位中国大陆手机号，可带 `+86` 前缀。流程使用去掉前缀后的号码匹配短信通道和填写验证页。
- `loginAccount` 和 `loginPassword` 可成对填写千牛账号和密码。流程从任务输入 JSON 读取。
- `otpChannelId` 可手动指定短信通道，Agent 也可用 `TMALL_OTP_CHANNEL_ID` 指定。两处均未指定时，流程按手机号和通道规则中的“千牛”“天猫”或“淘宝”自动匹配。本地运行可通过 `TMALL_LOGIN_PHONE` 提供手机号。
- `waitLoginSeconds` 控制页面登录等待时间，默认 300 秒，允许 30–3600 秒。

## 千牛登录

流程先打开千牛工作台并尝试复用登录态。提供店铺或登录账号时按店铺和账号选择浏览器缓存目录；未填写账号的任务可复用原手机号或默认目录。

登录态失效时提交“密码登录”表单。仅在页面要求短信验证时使用 OTP。自动验证使用平台已配置的短信通道和 Agent 的 `TMALL_OTP_BASE_URL`（也可用 `RPA_CENTER_URL` 或 `RPA_PLATFORM_API`）。会话暂未取到验证码时，会检查同一通道队列中的本轮短信。配置不足、无法唯一确定短信通道，或页面需要扫码、确认协议及额外验证时，在可见浏览器完成操作。

发布新流程版本后，新建任务可以填写账号密码。现有平台会按普通任务参数保存和返回密码。

可用 `./run-local.ps1 -InputPath ./input.example.json -LoginOnly` 单独验证登录。该模式无需 Excel，确认已进入工作台后退出。

## 结果 JSON
平台执行时 Agent 注入 `RPA_OUTPUT_FILE`，流程把结构化结果写到该路径；本地可用 `--output` 指定：

```powershell
python src/main.py --input input.example.json --output result.json
```

结果结构与 `schemas/result.json` 对齐：`status` / `items[]` / `errorCode` / `logOutput` / `executionId`；每条商品一条 `item`（`productId` / `row` / `status` / `errorCode` / `message` / `durationMs`），每处理完一条即增量落盘。
