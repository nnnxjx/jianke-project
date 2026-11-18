# 可选结果采集任务（2026-11-03）

按已确认的 CLI/HTTP/真实子进程/Web 边界逐项 RED→GREEN，先更新本设计再改实现。

|任务|内容|状态|
|---|---|---|
|R1|CLI/API 上传默认无需 Schema，true 才校验，false 不解析残留 Schema，非法开关返回稳定错误|完成；CLI 27 passed/2 skipped；API 包策略 13 场景|
|R2|执行服务依据退出码成功/失败，显式开启才读结果，非零退出也保留合法结果，控制异常优先|完成；Agent 60 passed，覆盖启用/关闭/缺失/无效/非零/取消/租约失效|
|R3|API claim 透传 resultEnabled，完成入库按版本开关过滤结果，重复完成幂等|完成；HTTP 上传→claim→完成快照测试、重复完成测试通过|
|R4|Web 无结果显示明确文案，文档/示例和需要结果的流程显式开启|完成；Web 14 passed，PDD manifest 显式启用结果|
|R5|CLI/API/Agent/Web 全量测试与构建、真实依赖验证|完成；API 95 passed/3 skipped；真实 Nacos MySQL/COS 开启/关闭两种模式 2 passed；Web 构建成功|

## 固定语义

- 不配置 outputs、空 outputs、或 enabled 缺失均关闭；`outputs.enabled` 只接受 YAML boolean true/false，字符串/数字/null 不作为 boolean。`outputs` 必须为对象。
- false 时无需 Schema 文件，忽略包中已有 Schema；API `resultSchema=null`，Agent 不读取 output.json，TaskExecution.outputSnapshot 为 null。
- true 时默认 Schema 路径 schemas/result.json（可用 resultSchema 配置）；文件必须存在且为 JSON 对象。仍使用当前轻量结果校验范围，本次不冒充完整 JSON Schema 验证。
- true 时进程 0 + 无文件→FAILED/OUTPUT_FILE_MISSING；非法JSON、非对象、不符合Schema→FAILED/RESULT_SCHEMA_INVALID，输出不保存。
- 非零进程退出始终 FAILED/PROCESS_EXIT_NONZERO；true 时若结果合法则保留输出便于排查，非法/缺失不覆盖原进程失败原因。取消、续租异常、日志缓存写入失败等优先保持已有控制原因。
- 0/非0 退出是平台的进程成功定义；脚本捕获业务失败后须主动非零退出，日志级别和结果业务 status 不替代退出码。
- RunSpec 新增末尾 result_enabled=False，避免位置参数偏移。claim 新增 camelCase resultEnabled；实际启用仍绑定不可变版本 manifest，与 plan 固定版本语义一致。
- 数据库已有 result_schema_json/output_snapshot_json 允许 null。开关存在 manifest_json 内，不新建字段/外键/迁移，不批量改写现有流程或历史执行快照。
- PDD 源码示例显式 enabled:true 保留结果，但已发布版本不会被自动修改；需要采集的旧版包须显式配置后发布新版本。

真实验证报告：[未启用](../artifacts/optional-results-20261103/live-report-disabled.json)、[已启用](../artifacts/optional-results-20261103/live-report-enabled.json)。两种模式都在 RUNNING 时收到日志、最终 SUCCEEDED、outbox 排空；关闭时无结果文件且 outputSnapshot=null，开启时保存业务 JSON。使用本地当前代码 HTTP API 连接真实依赖，不代表部署域名或业务浏览器已验收。测试数据已按精确 ID/key 清理，Nacos 配置不变。
