# “陶森的电脑”真实Agent验收结果

日期：2026-12-07（北京时间）。结论：**两轮真实执行通过，跨流程包Profile数据复用通过。**

## 实测结果

| 检查 | 结果 |
|---|---|
| 设备 | 已安装“健客机器人”0.1.3，陶森的电脑，Agent B18DCB4A654D4B02B79E10AD59 |
| 中心 | http://rpa-platform-api.tst.jianke.com |
| 第一份流程包 | Agent真实领取、下载、准备venv；启动可见Chrome，在新隔离Profile写本地标记，关闭浏览器；SUCCEEDED，退出码0 |
| 第二份流程包 | Agent真实领取另一流程包，使用相同Profile；重新启动浏览器读到第一轮数据；markerReused=true，SUCCEEDED，退出码0 |
| 日志及结果 | 中心和桌面详情均能看到PLATFORM/PROCESS、浏览器启动/关闭、业务JSON结果和成功终态 |
| 只读API复查 | Postman 5请求、22断言通过；集合lint 0错误0警告 |
| 测试退出 | 两份版本已停用RETIRED，设备保持原配置与空闲状态；保留执行历史，不删除已有数据 |

运行编号：2635f30486284dfd。Profile ID：01E655A96EEEED41A9968E1F4E。首轮执行BB69F58D192F43B78B47F00FF2，复用轮执行1F9B3B777E584A5BA321018D9F。两轮返回同一实际profileDir，运行机器为taoheihei。

测试只使用本地只读HTML页面及新建desktop-test Profile，不涉及登录密码、商家Cookie、商品发布或处方动作。第一次发布因旧中心默认multipart元数据与manifest不同返回MANIFEST_METADATA_MISMATCH，未创建执行；脚本改为显式传manifest同值后，重新生成独立运行通过，原失败记录仍保留。

## 验证边界

中心新的/shops和/shop-agent-bindings接口当前404，因此测试通过显式agentId指定真实机器，流程包内构造专用Profile身份。证明了**真实Agent执行及SDK跨包Profile复用**，不证明中心新路由功能已部署或自动按originType分配。此次未迁移共享业务库、未写Nacos、未替换Agent程序或改变设备绑定。

仍待：新API及015在测试发布环境部署并配置目录/凭据；指定真实店铺originType进行只读登录/OTP验收；旧Profile登记；两机迁移和灰度。桌面详情时间列部分采用UTC显示，而日志为北京时间，此为本次观察的已有UI问题，未在该验收中顺带修改。

## 重复检查

只读复查当前已完成记录（不再创建任务）：

```powershell
postman collection lint apps/api/tests/postman/desktop-profile-acceptance
postman collection run apps/api/tests/postman/desktop-profile-acceptance --no-report-events --timeout-request 15000
```

需要重新执行真实Agent测试时，使用仓库apps/desktop-agent/scripts/verify-desktop-profile.py；运行前核对指定机器在线、无待运行/运行任务。脚本每次新建独立测试流程、Profile和执行，运行后自动停用自己的版本，不修改其他流程。

报告：outputs/desktop-agent-validation/2635f30486284dfd/result.json、rechecked.json、postman-results.txt。测试代码：apps/desktop-agent/tests/fixtures/desktop_profile_smoke/main.py；包结构测试：apps/desktop-agent/tests/test_desktop_profile_verifier.py。
