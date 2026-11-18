# rpa-process CLI

是的，平台流程包校验和上传使用本仓库的 `rpa-process` CLI。CLI 位于 `apps/process-cli/`；上传时提交流程目录或 ZIP，由 CLI 校验 manifest、入口、lock 文件并调用平台创建流程及发布首版本的接口。它不负责把旧业务代码自动改造成平台流程：代码、参数和依赖仍需按迁移说明整理。

流程 manifest 字段见 [rpa.yaml 格式说明](docs/rpa-yaml.md)，从仓库 `src/` 旧流程迁移见 [旧流程迁移指南](docs/migrate-legacy-process.md)。流程开发者先阅读 [流程输出规范 v1](docs/result-schema.md)，并复制 [结果 Schema 模板](templates/result-contract/schemas/result.json)及成功/失败样例。默认按退出码判定执行状态、始终采集日志，只有启用结果采集的流程才需要 Schema 和样例。

## 安装

```bash
cd apps/process-cli
python -m pip install -e .
```

## 使用

未安装 CLI 时，在仓库根目录直接运行平台项目内的入口：

```powershell
python apps/process-cli/rpa-process.py validate ./path/to/process-directory
python apps/process-cli/rpa-process.py create --api http://127.0.0.1:8000 --package ./path/to/process-directory --username alice
```

也可以先进入 `apps/process-cli`，执行 `python rpa-process.py ...`。入口按脚本自身位置找到 `src/`，不依赖当前工作目录。根目录 `scripts/` 为旧版本工具目录，发布脚本已迁出。

安装后命令保持不变：

```bash
rpa-process validate ./path/to/process-directory
rpa-process create --api https://rpa.example.com --package ./path/to/process-directory --username alice
```

其中 `--api` 是平台 API 根地址，`--package` 是 `rpa.yaml` 所在目录或 ZIP，`--username` 是本次发布操作者。首次使用通常先 `validate`，通过后再 `create`：

```powershell
python apps/process-cli/rpa-process.py validate .\processes\my-process
python apps/process-cli/rpa-process.py create --api "https://rpa.example.com" --package .\processes\my-process --username "alice"
```

`create` 也提供 `publish` 别名，但二者都是“创建流程并发布首版本”，不是向已有流程追加版本。CLI 的 `validate` 只做包/manifest 校验，不会运行流程或验证平台连接；上传需要 API 可访问且服务端接受该操作者。

`rpa.yaml` 中的 `code`、`version`、`name`、`description` 和 `owner` 是流程包事实来源。CLI 始终校验入口、lock 文件；仅 `outputs.enabled: true` 时要求并校验结果 Schema，创建命令把包内元数据提交给 `/api/v1/processes/with-version`；不提供重复填写元数据的参数，避免同一个 ZIP 在 Web 和命令行创建出不同记录。服务端会再次校验包并计算 SHA-256。

## 目录自动打包

结果采集开关示例：

```yaml
# 默认模式：只记录状态、退出码和日志，也可直接省略 outputs
outputs:
  enabled: false
```

```yaml
# 需要结构化业务结果的流程才开启
outputs:
  enabled: true
  resultSchema: schemas/result.json
```

关闭时不需要 Schema/结果文件，validate 输出 resultEnabled=false；运行结果快照为空。开启时脚本写 RPA_OUTPUT_FILE；退出码 0 但缺文件或结果非法会失败。非零退出仍失败，若开启且输出合法则保留结果。仅有旧 resultSchema 字段不会隐式开启；已发布包不自动修改，需要结果的旧流程须显式配置后发布新版本。

`create/publish --package` 和 `validate` 都可传流程目录或 ZIP。目录以 `rpa.yaml` 所在层为根，文件名、入口和 lock 路径使用 manifest 中的值。结果采集默认关闭，无需结果 Schema 或输出文件；仅 `outputs.enabled: true` 时必须包含结果 Schema（默认 `schemas/result.json`）。

校验失败会逐项显示缺失角色和路径，例如 `结果 Schema: schemas/result.json`。`schemas/result.json` 是需要提交的契约文件；运行产物的忽略规则应写为 `/result.json`，避免连带忽略 Schema。

```powershell
# 直接传目录，命令内部自动生成并上传临时 ZIP
python apps/process-cli/rpa-process.py create `
  --api "http://127.0.0.1:8000" `
  --package "D:\RPA\my-process" `
  --username "alice"

# 保留已有 ZIP 用法
python apps/process-cli/rpa-process.py create --api http://127.0.0.1:8000 --package ./process.zip --username alice
```

临时 ZIP 不包含项目外层目录，上传后即删除，失败时同样清理；源码目录不生成或覆盖 `package.zip`。相同文件内容采用稳定排序和 ZIP 元数据，`validate` 输出的 SHA-256 与随后上传一致。

自动排除：`.git/.hg/.svn`、`.venv/venv`、`__pycache__`、`.pytest_cache/.mypy_cache/.ruff_cache/.tox/.nox`、`node_modules`、`build/dist`、`.idea/.vscode`，以及 `.pyc/.pyo`、`.env/.env.*`、`.DS_Store/Thumbs.db` 和项目根目录已有的 `*.zip`。业务资源子目录中的 ZIP 保留，其他普通文件按原相对路径纳入包。自动打包不是文件脱敏或业务文件选择规则。

被纳入包的符号链接和 Windows 目录联接会报错。目录打包沿用服务端上限：2,000 个文件、ZIP 200 MiB。`publish` 仍是 `create` 的别名：创建流程及首版本，并非给已有流程追加版本。


## 中文用户名传输修复（2026-11-03）

`--username "陶森"` 支持中文及其他 Unicode 名称；非 ASCII 用户名使用 X-Username-UTF8（UTF-8 百分号编码）传输，API 解码保存原名。纯 ASCII 名继续兼容旧 X-Username。更新后请重启 API 再执行原命令；用户名必填，空字符串/纯空白会在发请求前提示“用户名不能为空”。PowerShell 多行续行使用行尾反引号。
