# `rpa.yaml` 格式说明

`rpa.yaml` 是流程包根目录中的 YAML manifest，描述流程身份、运行入口、依赖锁、执行约束、浏览器要求、任务参数和可选结果契约。CLI 和服务端从此文件读取首建元数据；Web 表单或 CLI 参数不得覆盖包内的 `code/version/name/description/owner`。

## 最小可发布示例

```yaml
schemaVersion: 1
code: jd-drug-sale
version: 1.0.0
name: 京东药品上架
description: 从 Excel 读取商品并在京东商家后台执行上架
owner: rpa-team

runtime:
  python: "3.12.4"
  entrypoint: src/main.py
  lockfile: requirements.lock

execution:
  mode: SERIAL
  timeoutSeconds: 3600
  gracefulShutdownSeconds: 15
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
      description: 上传商品工作簿，或填写 Agent 机器上的本地路径
      minLength: 1

outputs:
  enabled: false
```

`outputs` 整段可以省略；省略时等价于 `enabled: false`。若不需要任务表单参数，也应显式写出空对象 Schema：

```yaml
parameters:
  type: object
  properties: {}
```

## 字段说明

| 字段 | 含义 | 当前要求/行为 |
|---|---|---|
| `schemaVersion` | manifest 格式版本 | 当前样例使用整数 `1`；保留此字段以标识格式 |
| `code` | 流程稳定编码 | CLI 必须存在且非空；创建后用于识别流程，不随普通版本变更 |
| `version` | 流程版本号 | CLI 必须存在且非空；发布新制品时递增，已发布版本不可原地替换 |
| `name` | 中文/展示名称 | 可选；缺省时使用 `code` |
| `description` | 流程说明 | 可选；缺省为空字符串 |
| `owner` | 负责人/团队快照 | 可选；缺省为空字符串 |
| `runtime.python` | 目标 Python 版本 | 声明流程运行时；应与依赖锁和 Agent 可用运行时一致 |
| `runtime.entrypoint` | Python 入口相对路径 | CLI 必须能在包内找到该文件 |
| `runtime.lockfile` | 依赖锁文件相对路径 | CLI 必须能在包内找到该文件；独立列出流程运行依赖 |
| `execution.mode` | 执行并发模式 | 桌面浏览器自动化通常使用 `SERIAL` |
| `execution.timeoutSeconds` | 单次执行超时秒数 | 按流程合理上限配置 |
| `execution.gracefulShutdownSeconds` | 取消时优雅退出等待时间 | 给脚本清理浏览器/临时文件的时间 |
| `execution.parallelLimitPerAgent` | 单 Agent 并行上限 | 使用可见桌面浏览器的流程通常为 `1` |
| `browsers.allowed` | 允许使用的浏览器/配置 | 应与目标 Agent 安装能力匹配；按实际需要列出 |
| `parameters` | JSON Schema 参数定义 | Web 表单按 `required` 和 `x-task-visible: true` 展示；属性需使用标准 JSON Schema 类型 |
| `outputs.enabled` | 是否收集结构化结果 | 缺省为 `false`；必须是 YAML 布尔值 |
| `outputs.resultSchema` | 结果 Schema 包内相对路径 | 只有 `enabled: true` 时要求；缺省路径为 `schemas/result.json` |

## 参数 Schema 约定

使用 JSON Schema 标准类型：`string`、`integer`、`number`、`boolean`、`object`、`array`。`properties` 下的命名属性必须声明 `type`，或使用 `$ref`、`oneOf`、`anyOf`、`allOf` 等组合 Schema。不要使用自定义 `type: excel`；Excel 输入写成字符串加格式标记：

```yaml
parameters:
  type: object
  required: [excelPath]
  properties:
    excelPath:
      type: string
      format: excel
      title: 商品 Excel
      description: 上传 .xlsx/.xls 文件，或填写执行 Agent 上的路径
      minLength: 1
    dryRun:
      type: boolean
      default: false
      x-task-visible: true
```

普通可选属性不会出现在任务创建表单；需要用户填写的可选属性加 `x-task-visible: true`。密码、Cookie、Token 等不得写入 manifest 默认值、源码或 lock 文件；`x-secret: true` 可作为字段标记，但实际密钥注入方式须遵循平台当前配置，不要把该标记当作 Secret Manager 接口。

## 当前 CLI 校验边界

在流程目录执行：

```powershell
python apps/process-cli/rpa-process.py validate .\processes\my-process
```

当前 CLI 检查包中存在根部 `rpa.yaml`、`code` 和 `version` 非空、入口及 lock 文件存在、参数 Schema 可通过 JSON Schema 元校验，并在 `outputs.enabled: true` 时检查结果 Schema 文件是有效 JSON 对象。`outputs.enabled` 若存在必须是 YAML `true/false`。`validate` 不会执行入口、安装依赖、检查目标浏览器或登录业务站点；`runtime`、`execution`、`browsers` 的完整类型/业务语义也不应仅凭 CLI validate 通过来判断。

流程包 ZIP 的根必须直接包含 `rpa.yaml`，不能多包一层项目目录。目录上传会由 CLI 临时打 ZIP；入口、lock、Schema 等路径均相对于 `rpa.yaml` 所在目录。

结果文件及 Schema 的完整用法见 [流程输出规范 v1](result-schema.md)。
