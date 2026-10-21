"""SDK 本地流程入口：--input / --output / --login-only。"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from contextlib import ExitStack
from pathlib import Path

from rpa_sdk import browser, log

from modules.catalog import (DRUG_MARKERS, FlowError, fetch_category_path,
                             fetch_product, read_products, write_results)
from modules.runtime import Runtime
from workflows.jd import HOME_URL, JdPage, install_clean_console


def _mock_fetch(mock):
    """mock 商品详情接口：不请求网络，主图用本地生成的测试图。

    入参 inputs["mock"]["metadata"] 按真实接口结构给
    （mainData.product + images + brandName/isImported/productUseCrowd/classCode）。
    imageCount 控制生成几张测试图，默认 1。
    """
    from PIL import Image

    def _fetch(product_id, directory, **kwargs):
        metadata = dict(mock.get("metadata") or {})
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        files = []
        for index in range(int(mock.get("imageCount") or 1)):
            path = directory / f"{index + 1:02d}.png"
            # 京东主图要求 JPEG/PNG、宽高>480、比例 1:1 或 3:4，800x800 满足
            Image.new("RGB", (800, 800), (238, 238, 238)).save(path)
            files.append(str(path.resolve()))
        return metadata, files
    return _fetch


def _mock_category_path(mock):
    """mock 类目接口：直接用 inputs["mock"]["categories"] 的路径。"""
    def _path(product_id, class_code=None, **kwargs):
        categories = list(mock.get("categories") or [])
        if len(categories) < 3:
            raise FlowError("CATEGORY_INCOMPLETE", f"mock 类目路径不足三级: {categories}")
        return categories
    return _path


def run(inputs, runtime, page_factory=None, fetch=fetch_product, workflow_factory=JdPage):
    mode = inputs.get("mode", "validate")
    if mode not in {"validate", "prepare", "publish"}:
        raise FlowError("INPUT_INVALID", "mode 必须是 validate、prepare 或 publish")
    timeout = float(inputs.get("timeoutSeconds", 40))
    if not math.isfinite(timeout) or not 1 <= timeout <= 300:
        raise FlowError("INPUT_INVALID", "timeoutSeconds 须在 1 至 300 之间")
    # mock 模式：用入参数据替代商品详情与类目两个接口，用于本地调试填表逻辑。
    # 不设置 mock 时走真实接口，行为与原来完全一致。
    mock = inputs.get("mock") or {}
    fetch_fn = _mock_fetch(mock) if mock else fetch
    category_fn = _mock_category_path(mock) if mock else fetch_category_path
    # 物流等字段的默认值：接口没给数据时填什么。可由入参覆盖，
    # 不同商品类目的毛重/发货地不一样，不该写死在代码里。
    from modules.basic_form import apply_input_defaults
    apply_input_defaults(inputs.get("fieldDefaults"))
    with log.get_logger("excel", "SYSTEM").step("excel", "读取商品目录"):
        products = read_products(inputs)
    if mode == "prepare" and len(products) != 1:
        raise FlowError("INPUT_INVALID", "prepare 请设置 limit=1，保留当前待检查表单")
    runtime.log("execution.started", "商品输入校验完成", "input", count=len(products), mode=mode)
    if mode == "validate":
        return runtime.complete([{"productId": p["productId"], "row": p["row"], "status": "VALIDATED"} for p in products])
    with ExitStack() as stack:
        workflow = workflow_factory(page_factory() if page_factory else stack.enter_context(browser.open(inputs.get("browser", {}))).page, runtime, timeout=timeout, selectors=inputs.get("selectors"))
        workflow.login(timeout=float(inputs.get("waitLoginSeconds", 600)))
        items = []
        for index, product in enumerate(products, 1):
            with log.context(productId=product["productId"], productName=product["title"], skuCode=product["skuCode"], excelRow=product["row"], itemIndex=index, itemTotal=len(products)):
                started = time.monotonic()
                item = {"productId": product["productId"], "row": product["row"], "status": "FAILED"}
                phase = "input"
                try:
                    # ignoreCheckpoints：调试/重跑同一批数据时跳过检查点。
                    # 默认 false——检查点是防重复提交的唯一屏障，
                    # 线上批量跑时不能因为想重跑就把它关掉。
                    if inputs.get("ignoreCheckpoints"):
                        runtime.log("product.checkpoints_ignored",
                                    "按入参忽略检查点，强制重跑该商品", "input",
                                    level="WARNING", productId=product["productId"])
                        previous = None
                    else:
                        previous = runtime.checkpoint(product)
                    if previous and previous["status"] == "SUCCEEDED":
                        item["status"] = "SKIPPED"
                        runtime.log("product.skipped", "商品已有发布成功记录", "input", productId=product["productId"])
                        items.append(item)
                        runtime.complete(items)
                        write_results(inputs["excelPath"], inputs.get("sheetName"), [item])
                        continue
                    if previous and previous["status"] in {"SUBMITTING", "SUBMIT_UNKNOWN"}:
                        # 有待核对的提交记录时默认拦住：点了提交却不知道成没成，
                        # 盲目重试可能重复提交。确认过没提交成功（如按钮定位失败）
                        # 或已去后台核对过，再传 "forceRetry": true 放行。
                        if not inputs.get("forceRetry"):
                            raise FlowError("SUBMIT_UNKNOWN", "该商品存在待核对的提交记录")
                        runtime.log("product.force_retry",
                                    f"强制重试，忽略待核对记录（原状态 {previous['status']}）",
                                    "input", level="WARNING", productId=product["productId"])
                    phase = "images"
                    runtime.log("product.started",
                                f"开始处理商品：{product['title'] or product['productId']}"
                                f"（ID={product['productId']}）",
                                phase, productId=product["productId"], row=product["row"])
                    with log.get_logger("catalog", "SYSTEM").step("download", "获取商品信息及主图"):
                        metadata, images = fetch_fn(product["productId"], runtime.work / "images" / product["productId"])
                    product["brand"] = product["brand"] or (metadata.get("brandName") or "")
                    product["formFields"] = metadata.get("formFields") or {}
                    # 健康标品「申请新标品」表单里的品牌下拉：选项必须和京东品牌库
                    # 完全对得上，而接口的 brandName 常是
                    # 「复舒芬[1652476]-湖南及正医药科技有限公司」这种脏数据，
                    # 直接拿去匹配必然选不中。允许 mock/接口单独给一个干净值。
                    product["healthBrand"] = (metadata.get("healthBrand") or "").strip()
                    # 资质有效期：食品(蓝帽保健)申请表单的必填日期，器械表单没有此字段。
                    # 格式 YYYY-MM-DD，mock/接口未给则留空（由 jd.py 判为必填缺失、不提交）。
                    product["healthLicenseValidity"] = (metadata.get("healthLicenseValidity") or "").strip()
                    # 商品物流区取值：毛重、无理由退货、包装尺寸、包装清单。
                    # 由接口/mock 统一给（真实接口字段名待确认，先用 logistics 直传）。
                    product["logistics"] = metadata.get("logistics") or {}
                    # 注册证号：Excel 没给「批准文号」列时用接口/mock 兜底，
                    # 健康标品查询要按 品牌+注册证号+规格 三个条件一起查
                    product["approvalNo"] = (product.get("approvalNo")
                                             or (metadata.get("approvalNo") or ""))
                    # 商品详情 -> 京东表单属性的映射，供 basic_form 的下拉字段取值。
                    # 键名必须与 basic_form.FORM_FIELDS 里 select 型字段的名称一致。
                    attrs = product.setdefault("attributes", {})
                    # 类目特有字段的额外取值：mock 模式下由 metadata.attributes 直接给，
                    # 便于调试「类别」「电加热」这类接口没自动映射的字段。
                    # 已由上面逻辑设好的（国产/进口、适用人群）不被覆盖。
                    for key, value in (metadata.get("attributes") or {}).items():
                        attrs.setdefault(key, value)
                    # 国产/进口：京东该下拉只有「国产」「进口」两项
                    if metadata.get("isImported") or metadata.get("isGlobal"):
                        attrs["国产/进口"] = "进口"
                    elif metadata.get("manufacturer"):
                        attrs["国产/进口"] = "国产"
                    # 适用人群：接口值是 "成人,女性" 这种，取第一个人群；
                    # 京东选项按类目不同（通用/青少年/老年人...），对不上时
                    # basic_form 会记 skipped 并跳过，不会中断流程。
                    crowd = metadata.get("productUseCrowd")
                    if crowd:
                        attrs["适用人群"] = str(crowd).split(",")[0].strip()
                    # 类目查询依据：商品详情接口返回的 classCode（mainData.product.classCode），
                    # 先取它再查类目，避免让类目接口按 productId 自行模糊匹配
                    product["classCode"] = str(metadata.get("classCode") or "").strip()
                    if not product["classCode"]:
                        # 诊断：把商品详情里与类目相关的真实字段名打印出来，
                        # 便于确认接口返回的是 classCode 还是别的键名
                        runtime.log("product.class_code_missing",
                                    f"商品详情未返回 classCode；类目相关字段="
                                    f"{ {k: v for k, v in metadata.items() if 'lass' in k or 'ategory' in k or 'ode' in k} }",
                                    "download", level="WARNING",
                                    productId=product["productId"])
                    phase = "category"
                    # 类目统一走 price-pulse 接口，不做 Excel/入参兜底：
                    # 查不到或失败会抛 FlowError，由外层 except 捕获并写入「结果」列
                    # 注意 class_code 是第二个位置参数，platform_code 必须显式关键字传入
                    product["categories"] = category_fn(
                        product["productId"], class_code=product["classCode"],
                        platform_code=inputs.get("platformCode", "jd"),
                        verbose=inputs.get("logCategory"))
                    if len(product["categories"]) < 3:
                        raise FlowError("CATEGORY_INCOMPLETE",
                                        f"类目路径不足三级: {product['categories']}")
                    # 非药判定以末级类目为准：京东「医药」大类下含保健食品等非药商品，
                    # 按一级类目判断会误杀（如 医药 > 自营线下大药房 > 保健食品）
                    if any(marker in product["categories"][-1] for marker in DRUG_MARKERS):
                        raise FlowError("NON_DRUG_REQUIRED",
                                        f"末级类目为药品类目: {product['categories'][-1]}")
                    with runtime.logger.step(
                        "category",
                        f"选择商品类目：{' > '.join(product['categories'])}"
                        f"（{product['title'] or product['productId']} ID={product['productId']}）",
                    ):
                        workflow.category(product)
                    with runtime.logger.step("form", "填写商品信息"):
                        form_result = workflow.form(product, images, inputs.get("transportName")) or {}
                    # 填写明细：出过问题的字段要写进 Excel 结果列，
                    # 不能只给个固定状态（用户明确要求：有问题就写问题）
                    item["filled"] = form_result.get("filled") or []
                    item["skipped"] = form_result.get("skipped") or []
                    if mode == "publish":
                        # submitAction 决定点底部哪个按钮，默认 "draft"（保存草稿）。
                        #   draft  保存草稿      —— 最安全，只存本地草稿
                        #   noList 提交暂不上架  —— 进待上架/仓库，需人工上架
                        #   list   提交并上架    —— 直接上线，风险最高
                        # 默认不上架：价格/图片一旦上线就可能被买家看到，
                        # 批量跑时万一条目有问题就是事故，草稿可先人工核。
                        action = str(inputs.get("submitAction") or "draft")
                        with runtime.logger.step("publish", "提交商品"):
                            workflow.publish(product, action=action)
                        item["status"] = "SUCCEEDED"
                        item["submitAction"] = action      # 结果列要区分草稿/待上架/已上架
                    else:
                        item["status"] = "PREPARED"
                except Exception as exc:
                    code = getattr(exc, "code", "PROCESS_FAILED")
                    item.update(status="SUBMIT_UNKNOWN" if code == "SUBMIT_UNKNOWN" else "FAILED", errorCode=code,
                                message=str(exc) if isinstance(exc, FlowError) else "流程执行异常，请查看失败截图及异常类型")
                    # 中途失败也要把已填/未填带上：结果列只有一句「失败」的话，
                    # 看不出进行到哪一步、哪些字段已经填好
                    if workflow is not None:
                        partial = getattr(workflow, "last_form_result", None) or {}
                        item.setdefault("filled", partial.get("filled") or [])
                        item.setdefault("skipped", partial.get("skipped") or [])
                    if workflow:
                        try:
                            item["screenshot"] = workflow.screenshot(product["productId"])
                        except Exception:
                            pass
                    runtime.log("product.failed", item["message"], workflow.step if workflow else phase, level="ERROR", productId=product["productId"], errorType=type(exc).__name__, errorCode=code)
                item["durationMs"] = round((time.monotonic() - started) * 1000)
                items.append(item)
                runtime.complete(items)
                # 每处理完一个商品立即写回「结果」列，避免中断时丢失已处理的结果
                write_results(inputs["excelPath"], inputs.get("sheetName"), [item])
                runtime.log("product.finished", "商品处理结束", "result", productId=product["productId"], status=item["status"], durationMs=item["durationMs"])
                if item["status"] in {"FAILED", "SUBMIT_UNKNOWN"}:
                    break
        return runtime.complete(items)

def main(argv=None):
    parser = argparse.ArgumentParser(description="京东非药上架，本地 SDK 运行")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    parser.add_argument("--login-only", action="store_true", help="仅打开店铺登录窗口")
    parser.add_argument("--wait-login-seconds", type=float, default=None, help="等待人工登录的最长时间（秒），默认 600")
    args = parser.parse_args(argv)
    runtime = None
    log.configure(process_code="jd-non-drug-sale")
    try:
        input_path = args.input or os.getenv("RPA_INPUT_FILE")
        if not input_path:
            input_path = str(Path(__file__).resolve().parents[1] / "input.example.json")
        path = Path(input_path).resolve()
        inputs = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(inputs, dict):
            raise FlowError("INPUT_INVALID", "参数须为 JSON 对象")
        log.configure(process_code="jd-non-drug-sale", **inputs.get("logging", {}))
        for key in ("excelPath", "workDir"):
            if inputs.get(key):
                inputs[key] = str((path.parent / inputs[key]).resolve())
        work = Path(inputs.get("workDir", path.parent / "jd-non-drug-work"))
        browser_config = dict(inputs.get("browser", {}))
        for key in ("profileDir", "executablePath"):
            if browser_config.get(key):
                browser_config[key] = str((path.parent / browser_config[key]).resolve())
        browser_config.setdefault("profileDir", str(work / "browser-profile"))
        inputs["browser"] = browser_config
        runtime = Runtime(work, output=args.output)
        install_clean_console()
        with runtime:
            try:
                if args.login_only:
                    if browser_config.get("headless"):
                        raise FlowError("INPUT_INVALID", "登录窗口须设置 headless=false")
                    with browser.open({**browser_config, "keepOpen": True}) as session:
                        session.page.get(HOME_URL)
                        runtime.log("login.opened", "请在浏览器完成登录，然后关闭窗口再运行流程", "login")
                    result = runtime.complete([])
                else:
                    if args.wait_login_seconds is not None:
                        inputs["waitLoginSeconds"] = args.wait_login_seconds
                    if inputs.get("mode") == "prepare" and browser_config.get("keepOpen") is False:
                        raise FlowError("INPUT_INVALID", "prepare 请设置 keepOpen=true 以保留表单")
                    result = run(inputs, runtime)
            except Exception as exc:
                code = getattr(exc, "code", "INPUT_INVALID")
                runtime.log("execution.failed", str(exc) if isinstance(exc, FlowError) else "输入或运行环境异常", "input", level="ERROR", errorCode=code, error=exc)
                result = runtime.complete([], code)
        return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        log.get_logger("entrypoint", "SYSTEM").error("execution.failed", "流程启动失败", errorCode=getattr(exc, "code", "INPUT_INVALID"), error=exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
