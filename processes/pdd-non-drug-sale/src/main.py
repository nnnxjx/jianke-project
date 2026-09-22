"""SDK 本地流程入口：--input / --output / --login-only。"""
from __future__ import annotations

import json
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import time
import math

from rpa_sdk import browser, log

from modules.catalog import FlowError, fetch_product, number, read_products
from modules.runtime import Runtime
from workflows.pdd import PddPage


def run(inputs, runtime, page_factory=None, fetch=fetch_product, workflow_factory=PddPage):
    mode = inputs.get("mode", "validate")
    if mode not in {"validate", "prepare", "publish"}:
        raise FlowError("INPUT_INVALID", "mode 必须是 validate、prepare 或 publish")
    timeout = float(inputs.get("timeoutSeconds", 40))
    if not math.isfinite(timeout) or not 1 <= timeout <= 300:
        raise FlowError("INPUT_INVALID", "timeoutSeconds 须在 1 至 300 之间")
    if inputs.get("discount") is not None and not 5 <= number(inputs["discount"]) <= 9.9:
        raise FlowError("INPUT_INVALID", "满件折扣须在 5.0 至 9.9 之间")
    with log.get_logger("excel", "SYSTEM").step("excel", "读取商品目录"):
        products = read_products(inputs)
    if mode == "prepare" and len(products) != 1:
        raise FlowError("INPUT_INVALID", "prepare 请设置 limit=1，保留当前待检查表单")
    runtime.log("execution.started", "商品输入校验完成", "input", count=len(products), mode=mode)
    if mode == "validate":
        return runtime.complete([{"productId": p["productId"], "row": p["row"], "status": "VALIDATED"} for p in products])
    with ExitStack() as stack:
        workflow, items = None, []
        for index, product in enumerate(products, 1):
            with log.context(productId=product["productId"], productName=product["title"], skuCode=product["skuCode"], excelRow=product["row"], itemIndex=index, itemTotal=len(products)):
                started = time.monotonic()
                item = {"productId": product["productId"], "row": product["row"], "status": "FAILED"}
                phase = "input"
                try:
                    previous = runtime.checkpoint(product)
                    if previous and previous["status"] == "SUCCEEDED":
                        item["status"] = "SKIPPED"
                        runtime.log("product.skipped", "商品已有发布成功记录", "input", productId=product["productId"])
                        items.append(item)
                        runtime.complete(items)
                        continue
                    if previous and previous["status"] in {"SUBMITTING", "SUBMIT_UNKNOWN"}:
                        raise FlowError("SUBMIT_UNKNOWN", "该商品存在待核对的提交记录")
                    phase = "images"
                    runtime.log("product.started", "开始处理商品", phase, productId=product["productId"], row=product["row"])
                    with log.get_logger("catalog", "SYSTEM").step("download", "获取商品信息及图片"):
                        metadata, images = fetch(product["productId"], runtime.work / "images" / product["productId"])
                    product["brand"] = product["brand"] or metadata.get("brandName", "")
                    if not product["brand"]:
                        raise FlowError("PRODUCT_DATA_INVALID", "商品品牌缺失")
                    if workflow is None:
                        workflow = workflow_factory(page_factory() if page_factory else stack.enter_context(browser.open(inputs.get("browser", {}))).page, runtime, timeout=timeout, selectors=inputs.get("selectors"))
                    phase = "category"
                    with runtime.logger.step("category", "选择分类和品牌"):
                        workflow.category(product)
                    with runtime.logger.step("form", "填写商品信息"):
                        workflow.form(product, images, inputs.get("discount"))
                    if mode == "publish":
                        with runtime.logger.step("publish", "提交并确认商品上架"):
                            workflow.publish(product)
                        item["status"] = "SUCCEEDED"
                    else:
                        item["status"] = "PREPARED"
                except Exception as exc:
                    code = getattr(exc, "code", "PROCESS_FAILED")
                    item.update(status="SUBMIT_UNKNOWN" if code == "SUBMIT_UNKNOWN" else "FAILED", errorCode=code,
                                message=str(exc) if isinstance(exc, FlowError) else "流程执行异常，请查看失败截图及异常类型")
                    if workflow:
                        try:
                            item["screenshot"] = workflow.screenshot(product["productId"])
                        except Exception:
                            pass
                    runtime.log("product.failed", item["message"], workflow.step if workflow else phase, level="ERROR", productId=product["productId"], errorType=type(exc).__name__, errorCode=code)
                item["durationMs"] = round((time.monotonic() - started) * 1000)
                items.append(item)
                runtime.complete(items)
                runtime.log("product.finished", "商品处理结束", "result", productId=product["productId"], status=item["status"], durationMs=item["durationMs"])
                if item["status"] in {"FAILED", "SUBMIT_UNKNOWN"}:
                    break
        return runtime.complete(items)


def main(argv=None):
    parser = argparse.ArgumentParser(description="拼多多非药上架，本地 SDK 运行")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    parser.add_argument("--login-only", action="store_true", help="仅打开店铺登录窗口")
    args = parser.parse_args(argv)
    runtime = None
    log.configure(process_code="pdd-non-drug-sale")
    try:
        input_path = args.input or os.getenv("RPA_INPUT_FILE")
        if not input_path:
            input_path = str(Path(__file__).resolve().parents[1] / "input.example.json")
        path = Path(input_path).resolve()
        inputs = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(inputs, dict):
            raise FlowError("INPUT_INVALID", "参数须为 JSON 对象")
        log.configure(process_code="pdd-non-drug-sale", **inputs.get("logging", {}))
        for key in ("excelPath", "workDir"):
            if inputs.get(key):
                inputs[key] = str((path.parent / inputs[key]).resolve())
        work = Path(inputs.get("workDir", path.parent / "pdd-non-drug-work"))
        browser_config = dict(inputs.get("browser", {}))
        for key in ("profileDir", "executablePath"):
            if browser_config.get(key):
                browser_config[key] = str((path.parent / browser_config[key]).resolve())
        browser_config.setdefault("profileDir", str(work / "browser-profile"))
        inputs["browser"] = browser_config
        runtime = Runtime(work, output=args.output)
        with runtime:
            try:
                if args.login_only:
                    if browser_config.get("headless"):
                        raise FlowError("INPUT_INVALID", "登录窗口须设置 headless=false")
                    with browser.open({**browser_config, "keepOpen": True}) as session:
                        session.page.get("https://mms.pinduoduo.com/")
                        runtime.log("login.opened", "请在浏览器完成登录，然后关闭窗口再运行流程", "login")
                    result = runtime.complete([])
                else:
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
