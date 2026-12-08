# rpa-sdk 0.3.0

```powershell
python -m pip install -e apps/rpa-sdk
```

独立安装使用构建出的 rpa_sdk-0.3.0-py3-none-any.whl。日志只输出控制台，默认 text，可切换 json。SDK支持Python 3.11及以上。

```python
from rpa_sdk import log, browser

log.configure(process_code="pdd-non-drug-sale", format="text")
business = log.get_logger("listing", category="BUSINESS")
with browser.open({"profileDir": "D:/rpa-work/profiles/shop-01", "keepOpen": False}) as session:
    with log.context(productId="888120", productName="芳香护理液", skuCode="888120"):
        with business.step("category", "选择商品分类"):
            session.page.get("https://mms.pinduoduo.com/goods/category")
```

configure 每次执行调用一次；既有 Logger 随新配置更新，不重复添加控制台 Handler。系统组件使用 category=SYSTEM。context 自动恢复，线程池显式传播上下文。step 记录代码步骤状态，不自动判定业务上架成功。

浏览器由 SDK 本地启动。普通本地模式保留profileDir配置；平台managedProfile模式读取RPA_BROWSER_SPEC_FILE并通过稳定profileId取得共享目录，不允许流程改为其他目录。普通模式keepOpen默认true，管理模式默认false；正常退出等待浏览器落盘，登录目录保留。Windows过长目录会明确报错，避免浏览器启动却无法保存数据。

## 同店共享Profile

平台任务和同机同用户的独立RPA使用同一份经授权的Profile上下文：profileId、originType、browserType、generation、environmentRevision、serviceScope。目录由SDK本机注册映射决定，不含流程名、账号或手机号；不同中心服务隔离。

```python
from rpa_sdk import profiles

# Selenium：锁持有至driver.quit()，网站操作仍由流程负责。
driver = profiles.start_selenium(lambda path: make_driver(user_data_dir=path))
try:
    verify_expected_shop(driver)
    run_read_only_business(driver)
finally:
    driver.quit()
```

维护时可调用profiles.register_existing(spec, old_directory)，复用已核验的闲置旧目录，不复制Cookie。profiles.describe只解析路径，浏览器启动须用profiles.session或start_selenium持锁。真实浏览器仍占用目录时其他消费者报忙，不创建临时替代目录。

`rpa_sdk.shop.current_account()`读取当前managedProfile对应店铺和本次有效租约的账号配置；它读取`RPA_SHOP_LOGIN_FILE`后立即删除临时文件，返回的密码字段只保留在当前Python进程内。不要打印、序列化或写入日志/结果。读取失败抛出`ShopAccountError`稳定错误码；`required=False`允许本地无平台上下文时返回None。旧`profiles.apply_login_config()`保持兼容。

```python
from rpa_sdk.shop import current_account

account = current_account()  # ShopAccount: origin_type/shop_name/platform/login_method
                              # login_account/password/login_phone/otp_channel_id
if account.login_method == "PASSWORD":
    use_credentials_only_in_memory(account.login_account, account.password)
```

OTP可用send_and_wait_code(channel=...,send_code=...)统一封装，只有acquire成功后执行发送一次。

独立RPA只读导航示例见examples/shared_shop_profile.py。需要在绑定Agent同一Windows用户运行；店铺/账号授权与真实登录确认仍由平台和业务适配器负责。

API 输入/业务字段不要包含原始密码、请求头或完整响应。SDK 目前保留已有的递归脱敏和异常摘要行为。日志 `category` 可暂时兼容传入 `SYSTEM/BUSINESS`，但已不输出来源分类；SDK 产生的所有日志统一输出 `logSource=PROCESS`。当前没有自动接管第三方根日志器或日志持久化；执行服务负责采集 stdout/stderr 并上传。

## OTP 占用等待与验证码登录

```python
from threading import Event
from rpa_sdk import OtpClient, RequestsTransport

stop = Event()
otp = OtpClient(RequestsTransport("https://rpa.example.com", timeout_seconds=10))
with otp.acquire(channel=channel_id, acquire_timeout=180,
                 timeout_seconds=120, retry_interval=1, cancelled=stop.is_set) as session:
    click_send_code()  # 仅在成功占用通道/手机号后调用一次
    code = session.wait_code(timeout=90)
    fill_code_and_login(code)
```

`acquire()` 仅重试 `PHONE_BUSY/CHANNEL_BUSY`，不保证排队顺序；`acquire_timeout=0` 只申请一次。每轮 acquire 自动生成独立 requestId，重试复用；执行 ID 显式传 `execution_id` 或读 `RPA_EXECUTION_ID`。原 `open_session()` 保留立即抛出占用错误的接口。

`OtpAcquireTimeout` 继承 `OtpTimeout`；`OtpCancelled` 继承 `OtpError`。取消回调也传递给 `wait_code()`，重试等待期间每 0.1 秒检查一次；HTTP 请求本身由 Transport timeout 限制，不承诺中断正在进行的请求。服务端 Session 从申请成功时开始计时，本地 wait_code 超时从调用时开始；服务端到期可能先发生。

发送失败、取消、等待异常或正常退出未消费的上下文会关闭 Session；清理失败不覆盖已有业务异常，只添加说明。服务端按原语义在消费/关闭/到期时释放占用。网络或其他服务端错误直接传播，不自动申请新 Session、不重试发送验证码；服务端 TTL 处理响应丢失等情况下的残留占用。
