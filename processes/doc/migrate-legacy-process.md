# 从 `../../src` 旧流程迁移到平台流程包

本指南说明如何将仓库中的旧脚本整理成可校验、可上传的独立流程包。CLI 不会自动搬迁代码或猜测依赖；迁移者需要明确入口、运行文件、锁定依赖、业务参数、凭据来源、运行约束和成功/失败语义。`rpa.yaml` 字段详见 [格式说明](rpa-yaml.md)。

## 基本步骤

1. 盘点流程入口、所有内部 import、配置/数据/模板文件、浏览器驱动、环境变量、账号凭据、网络服务、人工登录步骤和副作用。
2. 在 `processes/<流程编码>/` 建立独立包；将入口放到 `src/main.py`，只复制运行所需模块和资源，不把仓库根目录整个打入制品。
3. 将参数文件路径和可变业务参数改为读取 `RPA_INPUT_FILE` JSON；由 Agent 下载的 Excel 参数会在子进程输入中成为本地绝对路径。保留旧本地路径输入兼容时，仍按普通 `string` 参数接收。
4. 为此流程生成独立 `requirements.lock`，覆盖入口及复制模块全部第三方依赖；不得依赖仓库根环境或 Agent/API 内部代码。
5. 新增包根部 `rpa.yaml`，声明元数据、Python 版本、入口/lock、执行和浏览器要求、JSON Schema 参数；需要业务结果时再开启 `outputs.enabled`。
6. 校正进程退出码：正常完成返回 `0`，业务未完成/异常返回非 `0`。脚本捕获异常后不能只打印错误并返回 `0`，否则平台会记录成功。
7. 在目标 Agent 环境完成无副作用 smoke test 和一次受控业务验收，再运行 CLI `validate` 并上传。

## `../../src/jd_drug_sale` 迁移盘点示例

当前旧入口是 `../../src/jd_drug_sale/main.py`。它默认读取工作目录下 `data/jd.xlsx`，导入 `jd_drug_sale.jd_selectors` 以及 `common.utils`、`common.service` 中的仓库内模块，并依赖 pandas、Selenium、requests、BeautifulSoup 等第三方库。代码还会访问禁售/价格预检服务，并读取 `BANNED_CHANNEL_USERNAME`、`BANNED_CHANNEL_PASSWORD` 环境变量。只复制 `src/jd_drug_sale/` 会缺少 `src/common/`；直接把整个旧仓库作为包则会把无关流程、构建文件和数据一起纳入。

建议先整理成以下独立包结构，再逐项补全 lock 与字段：

```text
processes/jd-drug-sale/
  rpa.yaml
  requirements.lock
  src/
    main.py                 # 迁移后的平台入口/适配层
    jd_drug_sale/            # 保留现有业务模块
    common/                  # 只放该流程真正依赖的仓库内模块
  resources/                 # 仅放流程运行必需且允许随制品分发的资源
```

初版 `rpa.yaml` 可以从下例开始。编码、版本、负责人、站点权限和服务地址应由流程负责人确认；示例没有把密码写入包：

```yaml
schemaVersion: 1
code: jd-drug-sale
version: 1.0.0
name: 京东药品上架
description: 从商品工作簿读取数据并在京东商家后台执行上架
owner: rpa-team
runtime:
  python: "3.12.4"
  entrypoint: src/main.py
  lockfile: requirements.lock
execution:
  mode: SERIAL
  timeoutSeconds: 14400
  gracefulShutdownSeconds: 30
  parallelLimitPerAgent: 1
browsers:
  allowed: [chrome]
parameters:
  type: object
  required: [excelPath]
  properties:
    excelPath:
      type: string
      format: excel
      title: 商品 Excel
      description: 待处理商品工作簿
      minLength: 1
outputs:
  enabled: false
```

若仍需禁售/控价服务，将地址作为受控配置，用户名和密码通过经审核的平台凭据注入机制提供；不要将当前开发机 `../../.env`、Excel 数据、Cookie 或默认密码复制进包。先确认 Agent 网络可访问相关服务，以及迁移后的预检结果和旧流程一致。当前 manifest 示例没有替代平台密钥管理设计。

## `jd_drug_sale` 必须完成的代码适配

- 把 `JDDrug.__init__` 中 `os.path.join(os.getcwd(), "data", "jd.xlsx")` 改为从 `RPA_INPUT_FILE` 读取 `excelPath`。平台执行时 Agent 会把 `rpa-file://...` 引用下载到本次执行目录，并只在子进程输入 JSON 中替换为绝对路径；业务代码按本地 Excel 路径读取即可。
- 审核 `../../src/common` 传递依赖：仅复制并维护该流程用到的工具、服务和配置模块。若 `common` 内含多流程共用逻辑，明确版本归属并在流程包内固定可运行代码。
- 盘点 `JD_PRECHECKS_ENABLED`、禁售名单、控价服务地址及服务账号。正式上架不能被 Web 入参降级为 validate/dry-run；平台执行模式由 Agent 设置的 `RPA_EXECUTION_SOURCE=platform` 判断，测试/校验模式只能使用独立的可信开发配置。
- 确认浏览器由平台 Agent 提供的能力启动和管理；移除依赖未打包的 `../../drivers`、仓库当前工作目录或本机特殊浏览器配置的隐式假设。该流程导入的 `undriver_detection()` / `Driver` 行为需要专门做兼容性验证。
- 将 `try/except` 失败路径映射成非零退出码。当前入口捕获异常后仅 `print(e)`，且 `start()` 在未登录或预检失败路径会直接返回；需显式区分完成、业务拒绝、环境问题和部分处理，防止未完成任务以退出码 0 报成功。
- 评估逐行写回原 Excel 的副作用和重试边界。平台上传输入文件是不可变制品，应把处理结果写到执行目录中的副本/新文件或结构化结果，而不是覆盖平台下载的输入；已上架行必须在重试时安全跳过或以业务幂等规则防重。
- 保持日志在 stdout/stderr，逐步把关键阶段接入 `rpa_sdk.log`；不得输出密码、Cookie、Token 或整份敏感行数据。

## 验证和上传

先验证包，再在匹配版本的 Agent 上完成运行验收。`validate` 不会证明 Python 运行环境、站点登录、浏览器驱动或业务副作用正常：

```powershell
python apps/process-cli/rpa-process.py validate .\processes\jd-drug-sale
python apps/process-cli/rpa-process.py create `
  --api "https://rpa.example.com" `
  --package .\processes\jd-drug-sale `
  --username "alice"
```

上传成功会创建流程并发布首版本。后续更新应从平台流程详情发布新版本，不要把 `create` 当成追加版本命令。开始建任务前，先检查参数 Schema、执行 Agent/浏览器、预检服务可达性、数据权限和上架幂等边界，并用少量受控商品灰度。
