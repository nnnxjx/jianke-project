"""京东药品普通发品，平台流程包入口。"""

import argparse
import contextlib
import json
import os
import time
from pathlib import Path

from rpa_sdk import browser, log

from modules.accounts import load_shop_config, prepare_profile_dir, profile_lock, resolve_shop
from modules.browser_config import _browser_config, _find_browser, _profile_for_shop, operator_profile_dir
from modules.catalog import FlowError, get_specs, max_spec_num, read_rows, write_results
from modules.login import LoginCredentials, ensure_shop_session
from modules.normalize import build_normalize_text, normalize_with_warmup, with_normalized_product
from modules.precheck import build_preflight, check_one_product
from modules.runtime import Runtime
from workflows.category import read_build_category, select_publish_category
from workflows.medical_listing import MedicalListing
from workflows.std_library import HealthPage, clean


PROCESS_CODE = "jd-drug-sale"


def load_inputs(input_file):
    input_file = input_file or os.getenv("RPA_INPUT_FILE")
    if not input_file:
        raise FlowError("INPUT_INVALID", "请用 --input 或 RPA_INPUT_FILE 指定任务参数")
    path = Path(input_file).resolve()
    inputs = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(inputs, dict):
        raise FlowError("INPUT_INVALID", "参数必须为 JSON 对象")
    return inputs, path.parent


def prepare_session(inputs, *, operator_directory=None):
    config = _browser_config(inputs)
    config["type"], config["executablePath"] = _find_browser(config.get("executablePath"), config.get("type"))
    config.setdefault("keepOpen", False)
    credentials = LoginCredentials.from_input(inputs)
    profile = resolve_shop(
        clean(inputs.get("shopName") or os.getenv("JD_SHOP_NAME")),
        load_shop_config(),
        phone=clean(inputs.get("phone") or os.getenv("JD_LOGIN_PHONE")),
        login_account=credentials.account,
    )
    explicit_dir = config.get("profileDir")
    if operator_directory is not None and (not explicit_dir or Path(explicit_dir) == Path("work/browser-profile")):
        explicit_dir = operator_profile_dir(operator_directory, config["type"])
    if explicit_dir:
        config["profileDir"] = str(Path(os.path.expandvars(explicit_dir)).resolve())
    elif profile.shop_name or profile.phone or credentials.account:
        config["profileDir"] = prepare_profile_dir(profile)
    else:
        config["profileDir"] = _profile_for_shop(browser_type=config["type"])
    lock = contextlib.nullcontext() if explicit_dir else profile_lock(config["profileDir"])
    return config, credentials, profile, lock


def validate_product(row, spec_count):
    for name in ("商品ID", "批准文号", "通用名", "品牌", "商品规格"):
        if not clean(row.get(name)):
            raise FlowError("PRODUCT_REQUIRED", f"商品缺少 Excel 字段「{name}」")
    specs = get_specs(row, spec_count)
    if not specs:
        raise FlowError("SPEC_EMPTY", "商品缺少销售规格")
    for spec in specs:
        for name in ("规格", "价格", "库存", "商家sku"):
            if not clean(spec[name]):
                raise FlowError("SPEC_REQUIRED", f"规格「{clean(spec['规格']) or '未填写'}」缺少「{name}」")


def run_row(health, row, item, listing, normalize_base_url=None):
    health.reset_product_context(item["productId"])
    health.collect_std_candidates(row)
    normalized = normalize_with_warmup(
        build_normalize_text(row), health.search_results, base_url=normalize_base_url, logger=health.log,
    )
    normalized_row = with_normalized_product(row, normalized)
    item["normalizedSpec"] = normalized.spec
    query_approval = health.create_by_approval(normalized_row)
    path = read_build_category(health.page, health.timeout)
    item["categoryPath"] = list(path)
    health.log.info("category.read", f"建品类目：{' > '.join(path)}")
    select_publish_category(health.page, path, health.timeout)
    health.log.info("category.selected", f"普通发品类目已核对：{' > '.join(path)}")
    listing.page = health.page
    listing.run(normalized_row, query_approval=query_approval, original_spec=clean(row.get("商品规格")))
    return normalized_row


def run_rows(df, excel_path, runtime, inputs, health=None, listing=None, shop_name=None, preflight=None):
    items = []
    spec_count = max_spec_num(df)
    limit = inputs.get("limit") or 0
    if "结果" not in df.columns:
        df["结果"] = ""
    for index, row in df.iterrows():
        if limit and len(items) >= limit:
            break
        if clean(row.get("结果")):
            continue
        start = time.monotonic()
        product_id = clean(row.get("商品ID"))
        item = {"productId": product_id, "row": int(index) + 1, "errorCode": None}
        with log.context(productId=product_id, excelRow=int(index) + 1):
            try:
                validate_product(row, spec_count)
                if health is None:
                    item.update(status="VALIDATED", message="Excel 商品字段校验通过")
                else:
                    decision = preflight.check(product_id)
                    if not decision.allowed:
                        raise FlowError("BANNED_BLOCKED", decision.message)
                    allowed, reason = check_one_product(row, platform="jd", shop_name=shop_name)
                    if not allowed:
                        raise FlowError("PRICE_BLOCKED", reason)
                    normalized = run_row(health, row, item, listing, inputs.get("normalizeBaseUrl"))
                    for column in ("品牌", "通用名", "商品规格"):
                        df.at[index, column] = normalized[column]
                    item.update(status="SUCCEEDED", message="上传成功")
            except Exception as exc:
                code = getattr(exc, "code", "PRODUCT_FAILED")
                item.update(status="FAILED", errorCode=code, message=f"失败({code})：{exc}")
                runtime.log("product.failed", item["message"], "product", level="ERROR", errorCode=code)
        item["durationMs"] = round((time.monotonic() - start) * 1000)
        items.append(item)
        if health is not None:
            df.at[index, "结果"] = item["message"]
            try:
                write_results(excel_path, df)
            except OSError:
                runtime.complete(items, "EXCEL_WRITE_FAILED")
                raise
            runtime.complete(items)
    return items


def execute(inputs, excel, runtime, *, operator_directory=None):
    df = read_rows(excel)
    if inputs.get("mode") == "validate" and os.getenv("RPA_EXECUTION_SOURCE") != "platform":
        return runtime.complete(run_rows(df, excel, runtime, inputs))

    timeout = float(inputs.get("timeoutSeconds", 40))
    wait_login = float(inputs.get("waitLoginSeconds", 600))
    if not 1 <= timeout <= 300 or not 1 <= wait_login <= 3600:
        raise FlowError("INPUT_INVALID", "页面等待时间须为 1 至 300 秒，登录等待时间须为 1 至 3600 秒")
    config, credentials, profile, lock = prepare_session(inputs, operator_directory=operator_directory)
    logger = log.get_logger("jd_drug_sale")
    with lock, browser.open(config) as session:
        health = HealthPage(session.page, logger, timeout=timeout)
        cache, name = ensure_shop_session(
            session.page, profile, credentials=credentials, read_shop=health.shop_name, wait_seconds=wait_login,
            log=lambda stage, detail="": runtime.log(stage, detail, "login"),
        )
        runtime.log("shop.session", f"店铺={name} 缓存={cache}", "login")
        preflight = build_preflight(name)
        listing = MedicalListing(session.page, logger, max_spec_num(df))
        items = run_rows(df, excel, runtime, inputs, health, listing, name, preflight)
        return runtime.complete(items, context={"shopName": name, "phoneMasked": profile.phone_masked,
                                                "cacheStatus": cache})


def main(argv=None, *, operator_mode=False):
    parser = argparse.ArgumentParser(description="从京东标品库读取类目后执行药品普通发品")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    args = parser.parse_args(argv)
    log.configure(process_code=PROCESS_CODE)
    runtime = None
    try:
        inputs, base = load_inputs(args.input)
        log.configure(process_code=PROCESS_CODE, **inputs.get("logging", {}))
        excel_path = clean(inputs.get("excelPath"))
        excel = (base / os.path.expandvars(excel_path)).resolve()
        work = (base / os.path.expandvars(inputs["workDir"])).resolve() if inputs.get("workDir") else excel.parent
        runtime = Runtime(work, output=args.output)
        if not excel_path or excel.suffix.lower() != ".xlsx" or not excel.is_file():
            raise FlowError("EXCEL_INVALID", "excelPath 必须指向可读取的 .xlsx 商品文件")
        with runtime:
            result = execute(inputs, excel, runtime, operator_directory=base if operator_mode else None)
            return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        code = getattr(exc, "code", "PROCESS_FAILED")
        log.get_logger("entrypoint", "SYSTEM").error("execution.failed", str(exc), errorCode=code)
        if runtime is None:
            output = args.output or os.getenv("RPA_OUTPUT_FILE")
            if output:
                runtime = Runtime(Path(output).resolve().parent, output=output)
        if runtime is not None and code != "WORKDIR_BUSY":
            if not runtime.output.exists():
                runtime.complete([], code)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
