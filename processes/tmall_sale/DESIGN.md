# 天猫极致建品（tmall-sale）设计说明

## 目标
使用 Selenium + undetected-chromedriver 在天猫/淘宝商家后台进行极致建品（商品上架），上架前做禁售渠道 + 控价前置检查。

## 与拼多多流程一致的约定
- 独立 `processes/tmall_sale` 包，依赖内联在 `src/common/` 与 `pyproject.toml`，不依赖仓库根 `src/`。
- 凭据全部从环境变量读取（`BANNED_CHANNEL_USERNAME`/`BANNED_CHANNEL_PASSWORD`、`PRICE_PRECHECK_AUTH`），源码不含明文。
- 入口 `src/main.py`，支持 `--input`/`--excelPath`/`--workDir`/`--output`/`--login-only`。
- 结果写入 `<excel名>-result.xlsx`（位于 workDir），不覆盖输入。
- 打包使用 `build_package.py`，仅含源码与契约。

## 环境变量
- `BANNED_CHANNEL_BASE_URL`（可选，默认内网地址）
- `BANNED_CHANNEL_USERNAME` / `BANNED_CHANNEL_PASSWORD`：禁售渠道服务 HTTP Basic 凭据（必填）
- `PRICE_PRECHECK_AUTH`：控价服务 `user:password`（必填）

## 与拼多多流程的差异
- 浏览器自动化使用 Selenium / undetected-chromedriver（拼多多用 DrissionPage）。
- 未接入 `rpa-sdk`（平台日志 SDK），结果同时写本地 Excel 和 `result.json`（结构对齐 JD 系列，原子写，平台采集）。
