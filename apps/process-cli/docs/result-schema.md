# 流程输出规范 v1

适用对象：流程开发者、评审者和接入测试人员。执行状态默认依据进程退出码；日志始终采集。只有显式开启业务结果采集的流程版本才需要 Schema 和结果文件。本规范提供接入要求、推荐模板及发布前检查方式；已有流程按 manifest 开关行为。

## 1. 三种文件，三个职责

| 文件 | 谁维护/生成 | 用途 |
|---|---|---|
| `rpa.yaml` | 流程开发者维护 | 声明入口、依赖和结果 Schema 在包内的相对路径 |
| `schemas/result.json` | 选择开启结果采集的流程开发者维护，提交 Git 并随包发布 | 定义结果字段、类型、必填项和允许值；它不是某次执行结果 |
| `RPA_OUTPUT_FILE` 指定的文件 | 脚本在每次执行时生成 | 保存本次执行的最终 JSON 对象，Agent 读取后保存为 outputSnapshot |

标准目录如下。ZIP 内直接从 `rpa.yaml` 开始，不带外层项目目录名。

Schema/examples 目录仅在开启结果采集时需要。缺省 outputs 等同于 enabled:false，仅保留 resultSchema 字段不会自动启用。已发布版本不批量改写，需要结果记录的旧流程须显式配置 true 后发布新版本。

```text
my-process/
  rpa.yaml
  requirements.lock
  src/main.py
  schemas/result.json
  examples/result.success.json
  examples/result.failed.json
```

只采集日志的流程可不配置 `outputs`，也可显式关闭。需要结果记录的流程显式声明：

```yaml
outputs:
  enabled: true
  resultSchema: schemas/result.json
```

`outputs.enabled` 必须是 YAML 布尔 `true` 或 `false`；缺省为 `false`。仅当它为 `true` 时，CLI/API 要求结果 Schema 文件（默认 `schemas/result.json`）。`enabled:false` 时忽略遗留 `resultSchema` 字段及 Schema 文件是否存在。路径相对流程包根目录。若忽略运行产物，在 `.gitignore` 写 `/result.json`，不要用匹配所有子目录的 `result.json`。

## 2. 当前接入硬性要求

1. 默认关闭结果采集：缺省/false 时不需要 Schema、不要求输出文件；日志和退出码仍记录。需要保存结构化业务结果时才显式配置 true。
2. 开启时提供有效 JSON 对象形式的结果 Schema，推荐 JSON Schema Draft 2020-12，顶层声明 `"type":"object"`。具体业务字段由流程定义；稳定关键字段列入 `required`。
3. 实际输出是 UTF-8、严格合法的 JSON 对象：不写 Python repr、NaN/Infinity、注释、单引号对象或多段 JSON。字段名与 Schema 一致，数值与布尔值不以字符串代替。
4. 开启采集的脚本通过 `RPA_OUTPUT_FILE` 选择输出路径；本地可由 `--output` 覆盖。正常退出前写完整结果，推荐临时文件 + `os.replace()` 原子替换。关闭采集时无需写文件，平台忽略残留输出。
5. 所有流程成功退出码为 `0`；业务失败或未完成使用非 `0`。仅开启结果时，可捕获的失败也写结果以便诊断；关闭时只写日志。强杀/系统故障不能保证结果产出。
6. 同一流程版本的字段语义不可变。增加必填字段、变更类型、删除字段、调整成功定义需要发布新流程版本，不覆盖既有发布物。
7. 仅开启结果采集时，发布前保存成功及失败样例并按 Schema 校验；关闭结果采集的流程不要求这些文件。

这些是开发/评审要求，不代表当前平台已经自动检查了本节全部规则。自动检查能力见第 6 节。

## 3. 新流程推荐的统一结果结构

需要结果记录的新流程可复制 `templates/result-contract/schemas/result.json`，并显式配置 `outputs.enabled: true`；成功和失败样例位于同目录的 `examples/`。关闭结果采集的流程不要求复制这些文件。

| 字段 | 类型 | 推荐必填 | 开发者需要填写什么 |
|---|---|---|---|
| `status` | string | 是 | `SUCCEEDED` 或 `FAILED`；必须与业务判定、退出码一致 |
| `errorCode` | string | 是 | 成功时为空字符串；失败时为稳定业务错误码，如 `PRODUCT_NOT_FOUND` |
| `message` | string | 是 | 简短结果摘要；详细过程写 stdout/stderr |
| `data` | object | 是 | 业务结果，例如计数、业务 ID、逐项结果；没有业务数据时写 `{}` |

示例：

```json
{
  "status": "SUCCEEDED",
  "errorCode": "",
  "message": "处理完成",
  "data": {"processed": 3, "failed": 0}
}
```

`data` 中的 `processed/failed` 仅是示例，不是所有流程都必须返回的字段。模板内把它们定义为非负整数且可选；业务确实依赖时才加入 `data.required`。

批量流程可在 `data.items` 声明数组和逐项结构，明确业务主键、状态及失败原因。至少一次部分失败怎样影响顶层状态，必须在该流程 README 中明确：默认只要存在未完成的必需项，顶层为 `FAILED` 并非零退出；平台当前没有 `PARTIAL_SUCCESS` 状态，不自行添加此状态。

`executionId`、`logOutput`、`uploadStatus`、商品 ID 等属于具体流程可选字段，不是所有流程都要照搬的字段。既有 PDD 结果顶层是 `status/items/errorCode/logOutput/executionId`，其 errorCode 成功值为 null；此兼容契约无需为了复制推荐模板而整体改成 `data`。

## 4. Schema 怎么写

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "示例流程输出",
  "type": "object",
  "required": ["processed"],
  "properties": {
    "processed": {
      "type": "integer",
      "minimum": 0,
      "description": "本次实际处理完成的记录数"
    }
  },
  "additionalProperties": false
}
```

| 关键字 | 开发者含义 |
|---|---|
| `$schema` | 该 Schema 使用的标准版本，不是业务 schemaVersion |
| `type` | 字段类型：object/array/string/integer/number/boolean/null |
| `properties` | JSON 对象的字段定义 |
| `required` | 当前对象必需出现的字段名；子对象需要自己的 required |
| `description` | 字段中文含义、单位或业务判定依据 |
| `enum` | 字段允许值集合，不使用中文界面文案代替稳定机器值 |
| `items` | 数组每个元素遵守的 Schema |
| `minimum/minLength` | 数值/字符串下限 |
| `additionalProperties` | 是否允许未声明字段；false 时样例和脚本新增字段都需同步更新 Schema |

推荐只用包内自包含定义，不通过 HTTP `$ref` 引用远端 Schema。Schema 文件描述完整业务约束；平台尚未支持的关键字也应通过下面的开发自测校验，不依赖当前执行器兜底。

## 5. 结果写入与自测

目前 `rpa_sdk` 提供日志/浏览器/OTP，尚未提供已实现的 `context.complete()/context.fail()` 公共接口。流程自行写结果，或复用自身已有 Runtime。可采用下列可运行写法：

```python
import json
import os
from pathlib import Path

def write_result(result):
    target = Path(os.environ["RPA_OUTPUT_FILE"])
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )
    os.replace(temporary, target)

# 最小成功示例：失败分支改 status/errorCode/message，并以非零退出。
write_result({"status": "SUCCEEDED", "errorCode": "", "message": "完成", "data": {}})
raise SystemExit(0)
```

复制模板（PowerShell，仓库根目录；修改目标路径）：

```powershell
New-Item -ItemType Directory -Force "D:\RPA\my-process\schemas", "D:\RPA\my-process\examples"
Copy-Item apps/process-cli/templates/result-contract/schemas/result.json "D:\RPA\my-process\schemas\result.json"
Copy-Item apps/process-cli/templates/result-contract/examples/*.json "D:\RPA\my-process\examples\"
```

安装开发自测工具，在自己的流程目录执行。该命令只验证本地文件，不运行 RPA、不访问平台、不上架商品：

```powershell
python -m pip install "jsonschema>=4.18,<5"
@'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

schema = json.loads(Path("schemas/result.json").read_text(encoding="utf-8"))
Draft202012Validator.check_schema(schema)
validator = Draft202012Validator(schema)
for name in ("result.success.json", "result.failed.json"):
    value = json.loads((Path("examples") / name).read_text(encoding="utf-8"))
    validator.validate(value)
    print(name + ": PASS")
'@ | python -
```

然后从仓库根目录执行包校验：

```powershell
python apps/process-cli/rpa-process.py validate "D:\RPA\my-process"
```

validate 始终校验入口、lock 和 manifest；仅在 enabled:true 时检查 Schema JSON。不会执行脚本或自动读取 examples 做完整校验；关闭采集的流程省略结果自测，开启的流程应执行上面的自测。

## 6. 当前实际执行规则与限制

| 环节 | 当前行为 |
|---|---|
| CLI/API 上传 | 缺省/false 不要求 Schema；true 时必须找到指定文件且 JSON 为对象；尚未检查完整 Draft 元 Schema |
| Agent 结果采集 | false 不读取文件、结果为 null；true 才读文件并要求 JSON 对象、按现有 Schema 校验 |
| Agent 已支持检查 | object/array/string/integer/number/boolean 单一类型、对象 required、对象 properties 递归 |
| Agent 尚未全面实现 | enum/const、null/联合类型数组、数组 items、minimum、additionalProperties、$ref、if/then 等，通过开发者完整自测检查 |
| 退出码为 0 | 默认 SUCCEEDED；仅启用采集且无文件时 FAILED / OUTPUT_FILE_MISSING |
| 启用采集、退出码为 0 且 JSON 非法或 Schema 检查失败 | FAILED / RESULT_SCHEMA_INVALID |
| 进程非零退出 | FAILED / PROCESS_EXIT_NONZERO；启用时仍保留合法结果，缺失/无效结果不覆盖进程失败原因 |
| 根部业务 status | 当前不会自动将 `status=FAILED` 转成执行失败；因此不能输出 FAILED 却以 0 退出 |

结果 Schema 约束格式，不证明浏览器业务已成功；流程捕获业务异常后必须非零退出，不能只写 ERROR 日志却返回 0。取消优先记 CANCELLED，租约失效按 LOST 处理；控制异常不按退出码误算成功。API 按执行版本开关过滤 outputSnapshot，关闭时即使收到客户端 output 也不入库。

## 7. 发布前开发者清单

- 默认可只记录状态、退出码和日志；仅 enabled:true 才要求 Schema 随源码提交。
- 字段 description、类型、单位、必填与可选项写清；成功/失败样例通过完整本地校验。
- 所有流程退出码与实际业务状态一致；开启结果时写入 RPA_OUTPUT_FILE，JSON 与样例一致。
- 批量流程明确成功、失败、跳过规则；不把日志或二进制文件塞入结果，大文件走附件。
- 更新结果结构时同时更新 Schema、脚本、样例、测试、README，并发布新版本。
- 不将 PDD 特有商品字段或本地磁盘路径当作平台通用强制字段。
