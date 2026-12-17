# RPA 任务表单如何随分配策略切换输入项

本文复盘 2026-12-15 的提交 `4f065252bfb0fc98f5d069b222ce18f099ccc363`，对照父提交 `5ddd1c8c`。示例取自快手商品上架流程 `0.2.4 → 0.2.5`，描述该次提交时的行为。

## 1. 用户遇到了什么问题

在普通分配策略下，操作员可以手填店铺名称和登录手机号。切换到店铺固定分配后，操作员已经能从平台店铺目录选择店铺，表单却仍保留这两个可编辑输入框。如果下拉框选了 A 店，手填名称又改成 B 店，用户很难判断应该以哪一处为准。

这次改动让流程作者在字段上声明哪些策略需要隐藏它。快手流程在店铺固定分配下少展示两个手填项，同时保留必填的商品 Excel。

| 快手创建任务界面 | 旧版店铺固定分配 | 新版店铺固定分配 | 新版其他三种策略 |
|---|---|---|---|
| 平台店铺下拉框 | 显示 | 显示 | 隐藏 |
| 执行 Agent 选择框 | 隐藏 | 隐藏 | 显示 |
| 商品 Excel | 必填 | 必填 | 必填 |
| 店铺名称、登录手机号 | 可手填 | 隐藏 | 可手填 |

前两行由原有的平台路由逻辑控制。此次变更集中在流程参数，保留了原有的店铺选择和机器分配方式。

## 2. 流程作者如何配置

在 `rpa.yaml` 的 `parameters.properties` 下，为可选字段添加 `x-task-hidden-when`。以下为快手 `0.2.5` 的相关配置节选，省略了说明和部分校验约束。

```yaml
parameters:
  type: object
  required: [excelPath]
  properties:
    excelPath:
      type: string
      format: excel
      title: 商品 Excel
    shopName:
      type: string
      title: 店铺名称
      x-task-visible: true
      x-task-hidden-when: [SHOP_AFFINITY]
    phone:
      type: string
      title: 登录手机号
      x-task-visible: true
      x-task-hidden-when: [SHOP_AFFINITY]
```

`x-task-hidden-when` 是平台自定义的 Web 展示规则，值为策略名数组。若另一个流程希望在两种策略下隐藏某字段，可写成 `[SHOP_AFFINITY, FIXED_AGENT]`。数组中任意一项与当前策略完全匹配就会生效。

| 判断顺序 | 条件 | 结果 |
|---|---|---|
| 1 | 字段在顶层 `required` 中 | 始终显示，即使策略命中隐藏列表 |
| 2 | 可选字段未显式设置 `x-task-visible: true` | 默认隐藏 |
| 3 | 可选字段已开启展示，且隐藏列表包含当前策略 | 隐藏 |
| 4 | 可选字段已开启展示，隐藏列表缺省、为空或未命中 | 显示 |

旧流程未声明新属性时沿用旧行为。要让已发布的旧流程采用新规则，需要发布带有新配置的版本，并确保创建任务时加载的是该版本。

## 3. 从策略加载到表单提交

### 读取版本和策略

创建弹窗打开、所选流程变化或触发重新加载时，`TaskPlanModal` 先将策略重置为 `LEGACY`，从 `GET /api/v1/processes/{processId}/versions` 读取最新已发布版本的 `parameterSchema`。如果流程列表标明了非默认策略，再请求 `GET /api/v1/processes/{processId}/routing`，通过 `setRouting(config)` 更新 React 状态。

这里的“动态”指组件收到策略后重新计算字段。弹窗没有订阅其他页面的策略修改。若在别处保存了新策略，应刷新流程列表并重新打开弹窗核对。

### 计算当前可见字段

旧版只判断必填或显式可见。新版在可选字段分支中加入策略判断，核心代码如下。

```typescript
const fields = Object.entries(schema.properties ?? {}).filter(([key, field]) => {
  if (schema.required?.includes(key)) return true;
  const hiddenWhen = field['x-task-hidden-when'];
  return field['x-task-visible'] === true &&
    !(Array.isArray(hiddenWhen) && hiddenWhen.includes(routing.policy));
});
```

例如 `phone` 是可选字段，且开启了展示。当前策略为 `LOAD_BALANCED` 时它会进入 `fields`。当策略变为 `SHOP_AFFINITY`，隐藏列表命中，`fields.map(...)` 就不再生成对应的 Ant Design 表单项。`excelPath` 在第一步已被保留。

### 组装创建请求

结构化表单的渲染和提交共用 `fields`。即使选择店铺时表单内部写入了 `inputs.shopName`，提交时也只遍历筛选后的字段。因此在快手示例里，隐藏的店铺名称和手机号不会从表单状态带入 `parameters`。平台选中的店铺标识通过顶层 `originType` 单独提交。

以下为 `POST /api/v1/task-plans` 的请求片段，省略版本、调度及浏览器等公共字段。

**普通策略下，用户手填了两个可选项**

```json
{
  "agentId": "agent-demo",
  "parameters": {
    "excelPath": "rpa-file://example",
    "shopName": "示例店铺",
    "phone": "13800000000"
  }
}
```

**店铺固定分配下，用户从下拉框选择店铺**

```json
{
  "originType": "003",
  "parameters": {
    "excelPath": "rpa-file://example"
  }
}
```

## 4. 实现边界与验收

- **校验边界**　隐藏规则只影响 Web 表单。服务端仍按原有 JSON Schema 校验，直接请求 API 时不会因该扩展自动拒绝隐藏字段。
- **空表单回退**　若所有字段都被过滤，原有逻辑会展示“参数 JSON”输入框，提交时直接解析 JSON。快手流程始终有必填 Excel，因此不会进入该分支。
- **密码显示**　本次还支持 `type: string` 配合 `format: password` 渲染密码框，只改变输入时的显示方式。快手示例实际新增隐藏规则的字段只有 `shopName` 和 `phone`。

提交中的参数化测试使用模拟字段“商品名称、登录手机号、登录密码”。其中必填商品名称也配置了隐藏规则，用于验证必填优先。下表列出快手流程对应的手工验收预期。

| 策略 | 商品 Excel | 店铺名称、手机号 | 提交时重点核对 |
|---|---|---|---|
| `LEGACY` | 必填 | 显示 | 手填值进入 `parameters` |
| `LOAD_BALANCED` | 必填 | 显示 | 手填值进入 `parameters` |
| `FIXED_AGENT` | 必填 | 显示 | 手填值进入 `parameters` |
| `SHOP_AFFINITY` | 必填 | 隐藏 | 顶层有 `originType`，`parameters` 无 `shopName` 和 `phone` |

新增测试覆盖四种策略下的字段显示和密码控件类型。建议后续补充请求体断言，尤其验证选店后自动填入的隐藏值没有被提交，并覆盖所有字段隐藏时的 JSON 回退。

## 5. 项目亮点与面试表达

**简历表述**

基于 React、TypeScript 和 JSON Schema 扩展 RPA 任务表单，支持按 4 种分配策略控制参数显隐。复用同一份字段列表渲染控件和组装请求，让快手店铺固定分配场景减少 2 个手填项，并通过参数化测试覆盖必填优先和策略切换后的显示规则。

**面试时可以重点讲三个设计决策**

1. **业务规则放在哪里？** 流程作者最清楚哪些参数适用于哪些策略，因此把规则放进版本化的流程配置。通用表单只识别策略数组，无需硬编码平台名称、流程编码或手机号等具体字段。
2. **怎样避免界面隐藏后仍提交旧值？** 选店动作可能向表单状态写值。结构化提交只遍历当前可见字段，复用渲染时的筛选结果，避免维护第二套判断条件。
3. **如何兼容旧流程？** 新属性可省略，缺省时行为保持不变。必填规则优先，避免出现后端要求填写、前端却没有输入框的情况。服务端校验契约保持不变。

## 6. 源码定位

以下路径指向工作区，复盘历史实现可在仓库根目录执行 `git show 4f065252 -- <文件路径>`。

- [快手流程参数配置](../../processes/kuaishou-sale/rpa.yaml)
- [任务弹窗字段筛选、渲染与提交](../../apps/web/src/TaskPlanModal.tsx)
- [四种分配策略的参数化测试](../../apps/web/tests/shop-profile-task.test.tsx)
- [Web 设计说明](02-react-web-design.md) 与 [API 契约](08-api-contracts.md)
