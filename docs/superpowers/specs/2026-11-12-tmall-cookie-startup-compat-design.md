# 天猫浏览器站点 Cookie 参数兼容

## 问题与范围

天猫入口使用 `cookie_site_exceptions=MEDIA_COOKIE_SITE_EXCEPTIONS` 初始化浏览器，但公共 `undriver_detection` 缺少该关键字参数，导致浏览器启动前抛出 TypeError。本次仅补齐调用方已经使用的参数及站点配置，不改商品核验、上传、销售和提交流程，不恢复整份历史暂存代码，不涉及平台 API、Agent、Web 或数据库契约。

## 行为

`undriver_detection` 新增仅限关键字的可选参数 `cookie_site_exceptions=()`。非空时，将每个 Chromium 站点匹配模式写入传给 ChromeOptions 的 `profile.content_settings.exceptions.cookies`，值为 `{"setting": 1}`；空值时不增加该配置，维持其他平台原有默认行为。沿用现有第三方 Cookie 和会话恢复配置。天猫只传淘宝素材服务在天猫发布页内的限定模式，不通过删除参数绕过素材登录配置。

## 验证

使用替代浏览器捕获启动选项，验证默认参数兼容、空/单个/多个站点例外、与第三方 Cookie 开关及会话恢复组合时的配置。测试不启动实际浏览器、不执行商品发布；真实素材登录状态需用户重新运行后验证。

本次验证：浏览器及天猫相关测试209项通过，API测试150项通过/4项跳过，Agent测试69项通过，Web测试26项通过，类型检查和Web构建通过。使用用户当前项目虚拟环境确认实际导入的是本仓库driver.py，并验证天猫传入的关键字参数能够绑定。
