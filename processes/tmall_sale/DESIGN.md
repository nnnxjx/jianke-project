# 天猫极致建品（tmall-sale）设计说明

## 目标
使用 Selenium + undetected-chromedriver 在天猫/淘宝商家后台进行极致建品（商品上架），上架前做禁售渠道 + 控价前置检查。

## 与拼多多流程一致的约定
- 独立 `processes/tmall_sale` 包，依赖内联在 `src/common/` 与 `pyproject.toml`，不依赖仓库根 `src/`。
- 凭据全部从环境变量读取（`BANNED_CHANNEL_USERNAME`/`BANNED_CHANNEL_PASSWORD`、`PRICE_PRECHECK_AUTH`），源码不含明文。
- 入口 `src/main.py`，支持 `--input`/`--excelPath`/`--workDir`/`--output`/`--login-only`。
- 未指定 Excel 时，EXE 依次检查自身目录、上一级和当前工作目录下的 `data/tmall.xlsx`。源码也会检查仓库根目录。普通运行找不到有效 Excel 时，在启动浏览器前给出 `--excelPath` 提示。仅登录无需 Excel。
- 逐条更新结果，写回原始 Excel，同时在 workDir 保存 `<excel名>-result.xlsx` 副本。
- 打包使用 `build_package.py`，仅含源码与契约。

## 环境变量
- `BANNED_CHANNEL_BASE_URL`（可选，默认内网地址）
- `BANNED_CHANNEL_USERNAME` / `BANNED_CHANNEL_PASSWORD`：禁售渠道服务 HTTP Basic 凭据（必填）
- `PRICE_PRECHECK_AUTH`：控价服务 `user:password`（必填）

## 千牛工作台登录

平台新建天猫任务时必须填写千牛工作台显示的店铺名称 `shopName` 和账号绑定的中国大陆手机号 `loginPhone`。店铺名称必须包含非空白字符。手机号使用 11 位本地号码，可加 `+86` 前缀。流程将两种写法统一为 11 位号码，用于浏览器缓存、短信通道匹配和验证页填表。账号和密码可成对填写，本地运行可沿用原有参数和环境变量。

登录态有效时直接复用。失效时从千牛“密码登录”页提交账号和密码，两项成对填写。千牛工作台跳转到 `https://loginmyseller.taobao.com/` 后，页面可将密码表单嵌入由 `https://havanalogin.taobao.com` 提供的 iframe。流程检查框架的实际 HTTPS 来源后才定位并填写表单。未填写凭据时等待人工登录。浏览器目录按店铺和账号隔离，无账号时沿用原手机号或默认目录。

只有密码提交后出现短信验证表单才调用 OTP。验证页需要输入手机号时使用 `loginPhone`。优先使用任务或 Agent 指定的通道，未指定时按手机号以及通道的“千牛”“天猫”或“淘宝”匹配规则查找唯一通道。找不到通道或匹配多个通道时等待人工验证。

验证页可点击发送时，先创建会话再发送一次短信。若验证页明确显示短信已发送，则直接取码。会话暂未取到验证码时，从同一通道的队列读取本轮开始后的可用、未过期消息，消费成功后才使用验证码。通道或手机号被占用时结束本次获取。绑定提示、额外安全验证或缺少短信配置时等待人工操作。页面显示账号密码错误时结束任务。

- 普通执行与 `--login-only` 共用同一登录入口。后者确认工作台已登录后退出，无需商品 Excel。登录和店铺校验在读取商品、调用禁售服务及上架之前完成。
- 指定 `shopName` 时，工作台实际店铺必须匹配，否则报 `SHOP_MISMATCH`。
- 本地运行可从 `TMALL_LOGIN_PHONE` 补齐手机号。可在 Agent 上通过 `TMALL_OTP_CHANNEL_ID` 提供短信通道，并通过 `TMALL_OTP_BASE_URL`、`RPA_CENTER_URL` 或 `RPA_PLATFORM_API` 配置 OTP 地址。取码最多等 120 秒，失败或转人工时关闭未结束的会话。密码、手机号、短信原文和验证码均不写入日志或结果。
- 页面仅提供扫码、遇到额外安全验证或页面上需要确认协议时，由操作者在同一可见浏览器中完成。`waitLoginSeconds` 默认 300 秒，可配置为 30–3600 秒。登录超时、短信取码失败和店铺不符均通过现有结果 JSON 的 `errorCode` 上报。

## 商品发布入口

打开天猫商品发布页后，已有类目搜索框时直接开始条码搜索。页面显示「搜索发品」「以图发品」入口选择时，只点击「搜索发品」卡片内的「开启」，等待类目搜索框出现后继续。入口切换与搜索框加载共用 60 秒等待；切换后搜索框仍未出现时单独给出诊断。条码搜索、商品身份校验和上架步骤沿用原流程。

## 与拼多多流程的差异
- 浏览器自动化使用 Selenium / undetected-chromedriver（拼多多用 DrissionPage）。
- 未接入 `rpa-sdk`（平台日志 SDK），结果同时写本地 Excel 和 `result.json`（结构对齐 JD 系列，原子写，平台采集）。
- `src/modules/runtime.py` 随流程源码交付，仅依赖 Python 标准库。结果路径按 `--output`、`RPA_OUTPUT_FILE`、工作目录下的 `result.json` 顺序选择。执行 ID 优先使用 `RPA_EXECUTION_ID`，本地运行生成 `local-` ID。明确的流程错误或 `FAILED` / `SUBMIT_UNKNOWN` 商品会使任务失败，业务规则拦截 `BLOCKED` 仍作为商品结果记录。禁售前置检查异常直接结束任务并记录 `PRECHECK_UNAVAILABLE`。


## 店铺共享Profile接入（2026-12-03）

受管理模式以Agent下发的originType/profileId为身份，使用rpa_sdk.profiles公共目录与锁；不以流程名/账号/手机号重新生成目录。Selenium通过start_selenium持锁至quit，DrissionPage由browser.open持锁。平台临时登录配置只在本次运行内合并，不写日志/结果；旧本地模式保留。共享缓存损坏进入维护，不自动清Cookie。真实店铺登录及旧目录登记需独立验收。
