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

## 与拼多多流程的差异
- 浏览器自动化使用 Selenium / undetected-chromedriver（拼多多用 DrissionPage）。
- 未接入 `rpa-sdk`（平台日志 SDK），结果同时写本地 Excel 和 `result.json`（结构对齐 JD 系列，原子写，平台采集）。
- `src/modules/runtime.py` 随流程源码交付，仅依赖 Python 标准库。结果路径按 `--output`、`RPA_OUTPUT_FILE`、工作目录下的 `result.json` 顺序选择。执行 ID 优先使用 `RPA_EXECUTION_ID`，本地运行生成 `local-` ID。明确的流程错误或 `FAILED` / `SUBMIT_UNKNOWN` 商品会使任务失败，业务规则拦截 `BLOCKED` 仍作为商品结果记录。禁售前置检查异常直接结束任务并记录 `PRECHECK_UNAVAILABLE`。
