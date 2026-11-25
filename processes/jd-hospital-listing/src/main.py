"""SDK 本地流程入口：--input / --output / --login-only。

模式：
  validate  仅校验 Excel 与字段（不启动浏览器）
  prepare   填写并保留表单（需 limit=1、keepOpen=true），供人工核对
  publish   真实上架（默认 draft=保存草稿，可由 submitAction 切换）

每商品处理完即写回 Excel「结果」列与 result.json。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.request import build_opener, ProxyHandler

from rpa_sdk import log

from modules.catalog import (DEFAULT_CATEGORY_PATH, FlowError, build_title,
                             read_products, write_results)
from modules.image_tool import DEFAULT_PRODUCT_API_BASE, ImageTool
from modules.precheck import build_preflight, price_check_row
from modules.runtime import Runtime
from workflows.jd import HOME_URL, JdPage, install_clean_console


def _sleep(low, high):
    """步骤间随机休眠，打散固定节奏降低风控概率。"""
    time.sleep(random.uniform(low, high))


@contextmanager
def launch_stealth_browser(config):
    """启动带反风控参数的本地 Chromium，并注入 stealth.min.js 隐藏自动化特征。

    rpa_sdk.browser.open() 的启动参数是硬编码的，无法传入反检测参数，
    故这里自行启动浏览器再交给 DrissionPage 连接（对齐 pdd-legacy-sale 的三层防护）。
    """
    executable = config.get("executablePath")
    if not executable or not Path(executable).is_file():
        # 默认探测 Sincerely Chromium（与 input.example.json 一致）
        candidate = Path(os.getenv("LOCALAPPDATA", "")) / "Chromium" / "Application" / "chrome.exe"
        if not candidate.is_file():
            raise FlowError("BROWSER_NOT_FOUND", "未找到浏览器可执行文件，请配置 executablePath")
        executable = str(candidate)
    profile = str(Path(config.get("profileDir", ".rpa/browser-profile")).expanduser().resolve())

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    cmd = [
        executable,
        f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
        # 反风控：隐藏自动化标志
        "--disable-blink-features=AutomationControlled",
    ]
    if config.get("headless", False):
        cmd.append("--headless=new")
    cmd.append("about:blank")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    page = None
    try:
        from DrissionPage import ChromiumOptions, ChromiumPage
        opener = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + float(config.get("startupTimeoutSeconds", 30))
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise FlowError("BROWSER_START_FAILED", "浏览器提前退出，检查目录占用和启动参数")
            try:
                with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=1) as response:
                    version = json.load(response)
                if version.get("webSocketDebuggerUrl"):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        else:
            raise FlowError("BROWSER_START_TIMEOUT", "浏览器调试端口启动超时")

        options = ChromiumOptions(read_file=False).set_address(f"127.0.0.1:{port}").existing_only()
        options.headless("HeadlessChrome" in version.get("User-Agent", ""))
        page = ChromiumPage(options)

        # 注入反检测脚本：隐藏 navigator.webdriver 等自动化特征
        stealth_path = Path(__file__).resolve().parent.parent / "resources" / "stealth.min.js"
        if stealth_path.is_file():
            page.run_cdp('Page.addScriptToEvaluateOnNewDocument',
                         source=stealth_path.read_text(encoding="utf-8"))
            log.get_logger("browser", "SYSTEM").info(
                "browser.stealth", "已注入 stealth.min.js 反检测脚本", step="browser")
        else:
            log.get_logger("browser", "SYSTEM").warning(
                "browser.stealth_missing", "未找到 resources/stealth.min.js，跳过反检测注入",
                step="browser")
        yield page
    finally:
        if not config.get("keepOpen", True):
            if page is not None:
                try:
                    page.quit()
                except Exception:  # noqa: BLE001
                    pass
            if proc.poll() is None:
                proc.terminate()


def run(inputs, runtime, page_factory=None, image_tool_factory=ImageTool, workflow_factory=JdPage):
    mode = inputs.get("mode", "validate")
    if mode not in {"validate", "prepare", "publish"}:
        raise FlowError("INPUT_INVALID", "mode 必须是 validate、prepare 或 publish")
    timeout = float(inputs.get("timeoutSeconds", 40))
    if not math.isfinite(timeout) or not 1 <= timeout <= 300:
        raise FlowError("INPUT_INVALID", "timeoutSeconds 须在 1 至 300 之间")

    with log.get_logger("excel", "SYSTEM").step("excel", "读取商品目录"):
        products = read_products(inputs)
    if mode == "prepare" and len(products) != 1:
        raise FlowError("INPUT_INVALID", "prepare 请设置 limit=1，保留当前待检查表单")

    runtime.log("execution.started", "商品输入校验完成", "input", count=len(products), mode=mode)
    if mode == "validate":
        return runtime.complete([{"productId": p["productId"], "row": p["row"], "status": "VALIDATED"} for p in products])

    category_path = inputs.get("categoryPath") or DEFAULT_CATEGORY_PATH
    if len(category_path) < 4:
        raise FlowError("INPUT_INVALID", f"categoryPath 至少四级: {category_path}")
    store_group = inputs.get("storeGroup") or "启石医院"
    verify_days = int(inputs.get("verifyDays", 30))
    api_base = inputs.get("productApiBase") or DEFAULT_PRODUCT_API_BASE
    jfs_url = inputs.get("jfsToolUrl")
    submit_action = str(inputs.get("submitAction") or "list")  # list 提交并上架  draft 保存草稿

    with ExitStack() as stack:
        if page_factory:
            page = page_factory()
            workflow = workflow_factory(page, runtime, timeout=timeout, selectors=inputs.get("selectors"))
            image_tool = image_tool_factory(page, runtime, api_base, jfs_url,
                                            design_debug=bool(inputs.get("designDebug")))
        else:
            page = stack.enter_context(launch_stealth_browser(inputs.get("browser", {})))
            workflow = workflow_factory(page, runtime, timeout=timeout, selectors=inputs.get("selectors"))
            image_tool = image_tool_factory(page, runtime, api_base, jfs_url,
                                            design_debug=bool(inputs.get("designDebug")))
        # 登录：导航到商家首页并轮询店铺名，确认已登录后直接返回店铺名
        # （与 jd_health_create_dpage 同机制，复用 profile 里已有的登录态）。
        shop_name = workflow.login(wait_seconds=float(inputs.get("waitLoginSeconds", 600)))
        # 用登录时读到的店铺名做前置检查，避免再单独调 read_jd_shop_name 二次读取失败。
        if shop_name:
            inputs["shopName"] = shop_name

        # 前置检查（禁售 + 控价）：复用仓库 common.service，fail-closed。
        # 后端「店铺配置」缺失（如 dev 期未录入）时，按 skipPrecheckOnMissing 临时跳过，
        # 不阻塞上架；待后端录入配置后移除该开关即可自动恢复校验。
        skip_on_missing = bool(inputs.get("skipPrecheckOnMissing", False))
        preflight = None
        try:
            preflight = build_preflight(workflow.page, inputs, timeout=timeout)
        except Exception as exc:
            if skip_on_missing:
                runtime.log("precheck.skipped",
                            f"前置检查初始化失败，按 skipPrecheckOnMissing 跳过: {exc}",
                            "precheck", level="WARNING")
                preflight = None
            else:
                raise FlowError(
                    "PRECHECK_INIT_FAILED",
                    f"禁售/控价前置检查初始化失败（店铺名读取或接口异常）: {exc}") from exc

        def finalize(it):
            it["durationMs"] = round((time.monotonic() - started) * 1000)
            items.append(it)
            runtime.complete(items)
            write_results(inputs["excelPath"], inputs.get("sheetName"), [it])
            runtime.log("product.finished", "商品处理结束", "result",
                        productId=product["productId"], status=it["status"], durationMs=it["durationMs"])
            return it["status"]

        items = []
        for index, product in enumerate(products, 1):
            with log.context(productId=product["productId"], productName=product.get("drugName"),
                             excelRow=product["row"], itemIndex=index, itemTotal=len(products)):
                started = time.monotonic()
                item = {"productId": product["productId"], "row": product["row"], "status": "FAILED"}
                try:
                    # ---- 前置检查：禁售 + 控价（调接口）----
                    # 任一不通过则标记 BLOCKED 并跳过该商品，不中断整体流程。
                    if preflight is not None:
                        decision = preflight.check(product["productId"])
                        if decision.error and skip_on_missing:
                            # 店铺配置缺失等数据问题：dev 期临时跳过校验，继续上架。
                            runtime.log("product.precheck_skipped",
                                        "禁售校验跳过（店铺配置缺失），继续上架", "precheck",
                                        level="WARNING", productId=product["productId"])
                        elif not decision.allowed:
                            item.update(status="BLOCKED", errorCode=decision.status.upper(),
                                        message=decision.message or "禁售校验未通过")
                            runtime.log("product.precheck_blocked", item["message"], "precheck",
                                        level="WARNING", productId=product["productId"])
                            finalize(item)
                            continue
                        else:
                            try:
                                passed, msg = price_check_row(product, preflight.shop_name)
                            except Exception as exc:
                                # 控价检查自身异常（如规格非数字导致 float 失败）按「不通过」处理，
                                # 只跳过该商品，不让单个异常中断整批上架（fail-closed）。
                                passed, msg = False, f"控价检查异常: {exc}"
                            if not passed:
                                item.update(status="BLOCKED", errorCode="PRICE_CONTROL", message=msg)
                                runtime.log("product.precheck_price_blocked", msg, "precheck",
                                            level="WARNING", productId=product["productId"])
                                finalize(item)
                                continue
                            runtime.log("product.precheck_passed", "前置检查通过（禁售+控价）", "precheck",
                                        productId=product["productId"])

                    # ---- 上架流程（逐步隔离：单步失败记录到结果列并继续，不阻断整批）----
                    product["title"] = build_title(product)
                    step_failures = []

                    def run_step(step_code, title, fn, *args, critical=False, fatal=False, **kwargs):
                        """执行步骤：成功后随机休眠；失败记入 step_failures。
                        fatal=True 时把异常抛给外层，立即写表并跳到下一条商品。"""
                        try:
                            with runtime.logger.step(step_code, title):
                                result = fn(*args, **kwargs)
                            _sleep(3.0, 5.0) if critical else _sleep(0.8, 1.8)
                            return result
                        except Exception as exc:  # noqa: BLE001
                            code = getattr(exc, "code", "PROCESS_FAILED")
                            detail = (str(exc) if isinstance(exc, FlowError)
                                      else f"{type(exc).__name__}: {exc}")
                            step_failures.append(f"[{title}] {detail}")
                            if fatal:
                                raise
                            runtime.log("step.failed", f"{title}失败，已记录并继续: {detail}",
                                        "flow", level="WARNING", errorCode=code,
                                        stepCode=step_code)
                            return None

                    # 商品之间随机缓冲，降低连续操作触发风控的概率
                    if index > 1:
                        _sleep(5.0, 10.0)

                    run_step("listing.enter", "进入发品页", workflow.start_listing,
                             critical=True)
                    # 先处理图片：优先 Excel JFS/图片链接，否则本地套模板生成 PNG，
                    # 保存到 runtime.work/posters/{商品ID}.png，再本地上传（不走羚珑/JFS 链接）。
                    source = run_step("listing.image", "准备主图",
                                      workflow.prepare_main_image,
                                      product, image_tool, runtime.work / "posters")
                    if source is None:
                        # 准备主图失败（接口 400/图片缺失等）：后续步骤都依赖主图，
                        # 继续填只会留下半个商品。直接记录失败、写回结果列，跳到下一条。
                        item.update(status="FAILED", errorCode="IMAGE_PREPARE_FAILED",
                                    message="；".join(step_failures) or "准备主图失败")
                        runtime.log("product.failed", item["message"], "result", level="ERROR",
                                    productId=product["productId"],
                                    errorCode="IMAGE_PREPARE_FAILED")
                        finalize(item)
                        continue
                    item["jfs"] = source[1]  # 链接或本地文件路径，写回结果列
                    run_step("listing.category", "选择类目", workflow.select_category,
                             category_path, critical=True)
                    run_step("listing.title", "填写标题", workflow.fill_title, product)
                    run_step("listing.brand", "填写品牌", workflow.fill_brand_item,
                             product, fatal=True)
                    run_step("listing.main_image", "上传主图",
                             workflow.upload_main_image, source, critical=True)
                    # 「主图类目」已由上游/人工填好，不再重复定位（其入口仅主图上传后
                    # 才出现且易误判），直接切「销售属性」页签继续填规格与 SKU。
                    run_step("listing.sku", "填写规格与 SKU",
                             workflow.fill_spec_sku, product, critical=True)
                    run_step("listing.detail", "添加商品详情图",
                             workflow.add_detail_images, product, image_tool)
                    run_step("listing.store", "设置门店组与核销时间",
                             workflow.set_store_group, store_group, verify_days)
                    run_step("listing.other", "其他设置与保存", workflow.other_settings_and_save,
                             do_save=(mode != "publish"))
                    if mode == "publish":
                        run_step("listing.publish", "提交上架",
                                 workflow.publish, product, action=submit_action, critical=True)
                        item["submitAction"] = submit_action

                    # 汇总：任一步失败 → 该商品 FAILED 并写结果列；全部成功 → 成功状态
                    if workflow is not None:
                        partial = getattr(workflow, "last_form_result", None) or {}
                        item["filled"] = partial.get("filled") or []
                        item["skipped"] = partial.get("skipped") or []
                    if step_failures:
                        item.update(status="FAILED", errorCode="STEP_FAILED",
                                    message="；".join(step_failures))
                        try:
                            item["screenshot"] = workflow.screenshot(product["productId"])
                        except Exception:  # noqa: BLE001
                            pass
                        runtime.log("product.failed", item["message"], "result", level="ERROR",
                                    productId=product["productId"], errorCode="STEP_FAILED",
                                    failedSteps=len(step_failures))
                    else:
                        item["status"] = "SUCCEEDED" if mode == "publish" else "PREPARED"
                except Exception as exc:
                    # 兜底：非步骤内的意外异常（如 build_title/结果写回），仍记录并继续下一条
                    code = getattr(exc, "code", "PROCESS_FAILED")
                    detail = (str(exc) if isinstance(exc, FlowError)
                              else f"流程执行异常（{type(exc).__name__}）：{exc}")
                    item.update(status="SUBMIT_UNKNOWN" if code == "SUBMIT_UNKNOWN" else "FAILED",
                                errorCode=code, message=detail)
                    if workflow is not None:
                        partial = getattr(workflow, "last_form_result", None) or {}
                        item.setdefault("filled", partial.get("filled") or [])
                        item.setdefault("skipped", partial.get("skipped") or [])
                    if workflow:
                        try:
                            item["screenshot"] = workflow.screenshot(product["productId"])
                        except Exception:
                            pass
                    runtime.log("product.failed", item["message"], "result", level="ERROR",
                                productId=product["productId"], errorType=type(exc).__name__, errorCode=code)
                finalize(item)
        return runtime.complete(items)


def _base_dir():
    """EXE 冻结态用 sys.executable 所在目录，否则用本脚本目录。"""
    if getattr(sys, "frozen", False):
        return Path(os.path.dirname(sys.executable))
    return Path(__file__).resolve().parent


def _default_work_dir(base):
    """平台运行时用用户数据目录，避免锁文件落在共享的流程包内。"""
    if os.getenv("RPA_EXECUTION_SOURCE") == "platform":
        root = os.environ.get("LOCALAPPDATA") or os.getenv("TEMP") or str(Path.home())
        return Path(root) / "RpaAgent" / "work" / "jd-hospital-listing"
    return base / "jd-hospital-work"


def _find_browser(explicit=None):
    """定位浏览器，返回 (type, path)。与 jd_health_create_dpage 同逻辑：
    优先 sincere 的 Chromium，其次 Google Chrome；都没则返回 ("chrome", None) 交 SDK 探测。
    """
    if explicit:
        # 显式路径若指向 Chromium，则按 sincere 处理，避免被误标 chrome 后走到 .rpa
        # profile 触发自杀；其余与参考文件一致。
        p = os.path.abspath(os.path.expandvars(explicit))
        return ("sincerely" if "chromium" in p.lower() else "chrome"), p
    local = os.environ.get("LOCALAPPDATA") or ""
    candidate = os.path.join(local, "Chromium", "Application", "chrome.exe")
    if os.path.isfile(candidate):
        return "sincerely", candidate
    for base in (os.environ.get("PROGRAMFILES"),
                 os.environ.get("PROGRAMFILES(X86)"), local):
        if base:
            chrome = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(chrome):
                return "chrome", chrome
    return "chrome", None


def _default_inputs(base):
    """零配置文件时的内置默认参数（门店相关为硬编码）。"""
    repo_root = (Path(__file__).resolve().parent.parent.parent.parent) \
        if not getattr(sys, "frozen", False) else base
    return {
        "excelPath": str(repo_root / "data" / "jd-hospital-listing.xlsx"),
        "sheetName": "Sheet1",
        "workDir": str(_default_work_dir(base)),
        "mode": "publish",
        "limit": 500,
        "skipDuplicates": True,
        "waitLoginSeconds": 600,
        "categoryPath": ["医药", "药品卡药品", "便民预约核销卡", "其他便民预约核销卡"],
        "storeGroup": "启石医院",
        "verifyDays": 30,
        "productApiBase": "https://fe-acgi.jianke.com/v2/products",
        "jfsToolUrl": "https://ling.jd.com/v4/design?template=2082339893702303746&type=edit&zoneCode=shop_20254066",
        "designDebug": False,
        "submitAction": "list",  #list 上架
        "precheckEnabled": True,
        "skipPrecheckOnMissing": True,
        "shopName": "",
        "logging": {"level": "INFO", "format": "text"},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="京东医院店上架，本地 SDK 运行（零配置文件）")
    parser.add_argument("--input", help="可选：覆盖默认参数的 JSON（缺省使用内置默认）")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    parser.add_argument("--login-only", action="store_true", help="仅打开店铺登录窗口")
    parser.add_argument("--wait-login-seconds", type=float, default=None, help="等待人工登录的最长时间（秒），默认 600")
    parser.add_argument("--excel", help="商品 Excel 路径（默认 EXE 旁 jd-hospital-listing.xlsx）")
    parser.add_argument("--mode", choices=["validate", "prepare", "publish"], default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--headless", action="store_true", help="无头模式（不建议，登录需人工）")
    args = parser.parse_args(argv)
    runtime = None
    log.configure(process_code="jd-hospital-listing")
    try:
        # 内置默认参数（门店相关为硬编码）；--input / RPA_INPUT_FILE 可选覆盖
        base = _base_dir()
        inputs = _default_inputs(base)
        cfg_dir = base
        if args.input or os.getenv("RPA_INPUT_FILE"):
            cfg_path = Path(args.input or os.getenv("RPA_INPUT_FILE")).resolve()
            overrides = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            if not isinstance(overrides, dict):
                raise FlowError("INPUT_INVALID", "参数须为 JSON 对象")
            inputs.update(overrides)
            cfg_dir = cfg_path.parent

        log.configure(process_code="jd-hospital-listing", **inputs.get("logging", {}))

        # excelPath / workDir：相对路径以 cfg_dir 为基准；支持 %LOCALAPPDATA% 等环境变量
        for key in ("excelPath", "workDir"):
            val = inputs.get(key)
            if val:
                p = Path(os.path.expandvars(val))
                if not p.is_absolute():
                    p = cfg_dir / p
                inputs[key] = str(p.resolve())

        # 浏览器：自动探测 + 配套 profile（参考 jd_health_create_dpage）
        _here = Path(__file__).resolve().parent
        local_appdata = os.environ.get("LOCALAPPDATA") or ""
        browser_config = dict(inputs.get("browser", {}))
        btype, exe = _find_browser(browser_config.get("executablePath"))
        browser_config["type"] = btype
        browser_config["executablePath"] = exe  # None 时交给 SDK 自动探测
        # profile 必须和浏览器配套（参考 jd_health_create_dpage）：
        #   1) sincerely 的 Chromium 只认自己那个 User Data，换成自建目录会启动后自杀；
        #   2) 高版本 Chrome 打开 Chromium 的 profile 会做数据迁移，迁完 sincere 客户端
        #      就打不开了。所以两边要么一起用 sincere 的，要么一起用 Chrome 的。
        if browser_config.get("profileDir"):
            profile_dir = os.path.abspath(os.path.expandvars(browser_config["profileDir"]))
        elif btype == "sincerely":
            profile_dir = os.path.join(local_appdata, "Chromium", "User Data")
        else:
            # 打包成 exe 后 __file__ 落在临时解压目录（onefile 每次运行都换一个），
            # profile 必须放在 exe 所在目录，否则登录态每次运行都丢。
            base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else str(_here)
            profile_dir = os.path.join(base_dir, ".rpa", "browser-profile")
        browser_config["profileDir"] = profile_dir
        browser_config.setdefault("headless", False)
        browser_config.setdefault("keepOpen", True)
        #browser_config.setdefault("keepOpen", True)  //关闭浏览器
        browser_config.setdefault("startupTimeoutSeconds", 60)
        inputs["browser"] = browser_config

        # CLI 便捷覆盖（不影响零配置）
        if args.excel:
            inputs["excelPath"] = str(Path(os.path.expandvars(args.excel)).resolve())
        if args.mode:
            inputs["mode"] = args.mode
        if args.limit is not None:
            inputs["limit"] = args.limit
        if args.wait_login_seconds is not None:
            inputs["waitLoginSeconds"] = args.wait_login_seconds
        if args.headless:
            browser_config["headless"] = True

        work = Path(inputs.get("workDir", base / "jd-hospital-work"))
        runtime = Runtime(work, output=args.output)
        install_clean_console()
        with runtime:
            if args.login_only:
                if browser_config.get("headless"):
                    raise FlowError("INPUT_INVALID", "登录窗口须设置 headless=false")
                with launch_stealth_browser({**browser_config, "keepOpen": True}) as stealth_page:
                    stealth_page.get(HOME_URL)
                    runtime.log("login.opened", "请在浏览器完成登录，然后关闭窗口再运行流程", "login")
                result = runtime.complete([])
            else:
                if args.wait_login_seconds is not None:
                    inputs["waitLoginSeconds"] = args.wait_login_seconds
                if inputs.get("mode") == "prepare" and browser_config.get("keepOpen") is False:
                    raise FlowError("INPUT_INVALID", "prepare 请设置 keepOpen=true 以保留表单")
                result = run(inputs, runtime)
        return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        import traceback
        code = getattr(exc, "code", "INPUT_INVALID")
        detail = str(exc) if str(exc) else repr(exc)
        if runtime is not None:
            runtime.log("execution.failed",
                        f"输入或运行环境异常（{type(exc).__name__}）：{detail}",
                        "input", level="ERROR", errorCode=code, error=exc)
            result = runtime.complete([], code)
        else:
            log.get_logger("entrypoint", "SYSTEM").error("execution.failed", "流程启动失败",
                                                        errorCode=code, error=exc)
        # 打印真实异常与堆栈，避免被框架泛型文案吞掉
        try:
            print(f"[错误] {type(exc).__name__}: {detail}", file=sys.stderr)
            traceback.print_exc()
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
