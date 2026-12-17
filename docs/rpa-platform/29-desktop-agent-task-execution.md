# 桌面客户端如何领取和执行任务

以 [天猫极致建品 1.0.5](../../processes/tmall_sale/rpa.yaml) 为例，假设你在平台选择了云电脑 01 和天猫店铺 A，上传了一份商品 Excel，并创建立即执行任务。后端生成一条 `QUEUED` 执行记录。接下来，桌面 Agent 负责把这个版本的流程跑起来，天猫脚本负责操作网页，Agent 再把执行结果交回平台。

## 1. 从领取到上报

```mermaid
sequenceDiagram
    participant API as RPA 后端
    participant Agent as 桌面 Agent
    participant Task as 天猫 Python 流程
    participant SDK as rpa_sdk
    participant Browser as Sincerely 浏览器
    Agent->>API: 心跳，空闲时请求领取
    API-->>Agent: 执行租约、流程版本、包地址、参数、店铺 Profile
    Agent->>Agent: 准备流程包、虚拟环境和本次工作目录
    Agent->>API: 下载上传的 Excel，获取店铺登录配置
    Agent->>Task: 传入运行文件路径，启动 src/main.py
    Task->>SDK: 读取店铺身份，消费一次性登录文件
    Task->>SDK: 申请独占使用该店铺的 Profile
    SDK-->>Task: 将目录绝对路径传给浏览器启动函数
    Task->>Browser: 指定用户数据目录，访问千牛
    Browser-->>Task: 工作台或登录页
    Task->>Browser: 按需登录，核对店铺，逐行处理商品
    Task-->>Agent: 输出日志，写入结果，关闭浏览器后退出
    Agent->>API: 校验并上报执行结果
```

## 2. 客户端领取任务并开始监管

1. 桌面 Agent 大约每 5 秒执行一轮心跳循环。满足领取条件时，调用 `POST /api/v1/executions/claim`。没有待执行任务就等待下一轮。
2. 领取成功后，执行记录从 `QUEUED` 变为 `RUNNING`。此时客户端可能还在准备依赖，浏览器尚未出现。后端同时返回执行租约，用于确认这台机器拥有本次执行权。
3. Agent 启动后台监管，持续续租并检查取消请求。Python 启动后，Agent 还会采集标准输出和错误输出、上报日志并监控超时。天猫流程声明的运行超时为 4 小时。已领取的任务若因客户端掉线导致租约过期，中心将其标记为失败，不自动重新排队。

一次领取响应包含三组信息。遇到任务一直显示运行中、浏览器却迟迟没有出现时，可以先根据客户端日志判断卡在哪一步。

| 信息 | 客户端拿来做什么 |
| --- | --- |
| 执行 ID、租约令牌和代次 | 创建独立工作目录，续租、下载输入、上报结果 |
| 流程清单、流程包地址及哈希、结果 Schema | 确定 Python 版本和入口，准备代码，按需校验输出 |
| 业务参数、输入文件元数据、浏览器配置 | 准备 Excel、店铺身份和本次运行所需的文件 |

## 3. 准备代码、依赖和输入

- **流程包**按包的 SHA-256 缓存。首次使用时下载、校验并解压。任务使用计划绑定的已发布版本，本地仓库修改不会自动影响它。
- **Python 环境**按流程编码、版本、Python 版本及依赖锁文件哈希复用。需要新建时，Agent 用 uv 准备 Python 3.12.4 和 `requirements.lock` 中的依赖。
- **本次工作目录**按执行 ID 单独创建。上传的 Excel 在平台参数快照中为 `rpa-file://...`。Agent 下载并核对字节数和 SHA-256，仅在本次 `input.json` 中替换为本地绝对路径。直接填写 Agent 本机路径时，脚本读取该路径。

客户端数据目录示意如下。前两类缓存可供后续执行复用，工作目录跟随本次执行 ID。

```text
packages/{流程包哈希}/src/main.py
envs/{环境哈希}/venv/Scripts/python.exe
work/{执行ID}/input-files/
```

## 4. 将任务交给 Python

Agent 将领取响应中的浏览器配置写入 `browser.json`。对于托管店铺，另带租约调用 `POST /api/v1/executions/{executionId}/shop-login-context`。只有返回已配置且店铺身份一致时才写入临时登录文件。服务器明确返回未配置时可以继续，接口请求失败时 Agent 会终止准备并上报失败。

| 本次工作目录中的文件 | 传递路径的环境变量 | 谁使用它 |
| --- | --- | --- |
| `input.json` | `RPA_INPUT_FILE` | 天猫脚本读取 Excel 路径、等待时间等业务参数 |
| `browser.json` | `RPA_BROWSER_SPEC_FILE` | SDK 读取店铺身份、Profile ID 和版本 |
| `shop-login.json` | `RPA_SHOP_LOGIN_FILE` | SDK 一次性读取登录配置，随后删除文件 |
| `output.json` | `RPA_OUTPUT_FILE` | 脚本写入逐行结果，Agent 读取并校验 |

Agent 还设置 `RPA_EXECUTION_SOURCE=platform`、执行 ID 和中心地址，以本次工作目录为当前目录，用虚拟环境中的 Python 启动流程包里的 `src/main.py`。浏览器由接下来的 Python 脚本启动。

等价的启动命令如下，路径使用占位符。

```text
{虚拟环境}\Scripts\python.exe -u {流程包目录}\src\main.py
```

## 5. Python 执行业务时，客户端在做什么

天猫脚本读取输入和店铺配置，启动浏览器，进入千牛工作台并核对店铺。登录态的判断和账号切换见[天猫多店铺 Profile 与登录流程](30-tmall-profile-login.md)。

与此同时，客户端持续读取 Python 的标准输出和错误输出，批量上报日志。流程输出归为 `PROCESS`，客户端监管事件归为 `PLATFORM`。如果收到取消请求、丢失租约或子进程运行超时，客户端会尝试终止进程树。即使浏览器已经打开，运行期间也需要维持租约。

## 6. 保存商品结果并回传执行状态

1. 通过店铺校验后，脚本逐行读取 Excel。结果列已有内容的行标记为 `SKIPPED`。其余行依次做禁售和控价检查，未通过的标记为 `BLOCKED`，通过后才执行上架。
2. 每行结束时更新结构化结果并保存结果 Excel。默认在工作目录生成 `<原文件名>-result.xlsx`。检测浏览器已关闭时停止处理后续行。
3. 脚本在退出前调用 `browser.quit()`，SDK 释放锁，保留 Profile 目录。脚本异常或任一商品为 `FAILED`、`SUBMIT_UNKNOWN` 时，流程返回失败。仅有跳过或拦截不会触发失败，因此任务成功也要看商品明细。
4. Agent 汇总退出码、取消、租约和超时状态。天猫流程开启了结果采集，正常退出还要求 `output.json` 存在且符合结果 Schema。Agent 向 `POST /api/v1/executions/{executionId}/complete` 上报，结束监管并恢复空闲。

| 现象 | 对应阶段和排查方向 |
| --- | --- |
| 显示运行中，浏览器尚未打开 | 先看流程包下载、uv 环境、Excel 下载、店铺配置和脚本启动日志 |
| 浏览器已关闭，平台显示失败 | 查看退出码、取消或超时记录，以及输出文件是否存在、是否符合 Schema |
| 平台显示成功，但上架数量少于 Excel 行数 | 查看逐行结果中的跳过和拦截原因 |

## 7. 源码阅读顺序

| 环节 | 入口 |
| --- | --- |
| 心跳、领取、运行环境和上报 | [agent.rs](../../apps/desktop-agent/src-tauri/src/agent.rs#L82) · [claim_and_run](../../apps/desktop-agent/src-tauri/src/execution.rs#L66) · [run_claimed](../../apps/desktop-agent/src-tauri/src/execution.rs#L327) · [结果校验](../../apps/desktop-agent/src-tauri/src/execution.rs#L763) |
| 输入文件和 Python 启动 | [materialize_inputs](../../apps/desktop-agent/src-tauri/src/execution.rs#L994) · [设置环境变量](../../apps/desktop-agent/src-tauri/src/execution.rs#L583) · [启动子进程](../../apps/desktop-agent/src-tauri/src/execution.rs#L636) |
| 天猫业务入口与结果写入 | [main.py](../../processes/tmall_sale/src/main.py#L1514) · [商品处理循环](../../processes/tmall_sale/src/main.py#L223) · [Runtime.complete](../../processes/tmall_sale/src/modules/runtime.py#L16) |
