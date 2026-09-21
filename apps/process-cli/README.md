# rpa-process CLI

## 安装

```bash
cd apps/process-cli
python -m pip install -e .
```

## 使用

```bash
rpa-process validate ./process.zip
rpa-process create --api https://rpa.example.com --package ./process.zip --username alice
```

`rpa.yaml` 中的 `code`、`version`、`name`、`description` 和 `owner` 是流程包事实来源。CLI 会先校验入口、lock 文件和 `schemas/result.json`，创建命令把包内元数据提交给 `/api/v1/processes/with-version`；不提供重复填写元数据的参数，避免同一个 ZIP 在 Web 和命令行创建出不同记录。服务端会再次校验包并计算 SHA-256。
