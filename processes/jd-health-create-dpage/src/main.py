# -*- coding: utf-8 -*-
"""京东「健康极致发品」建品流程 —— rpa_sdk + DrissionPage 版（流程包入口）。

入口契约（与 processes/ 下其它流程一致）：
  --input      参数 JSON（优先于 RPA_INPUT_FILE），缺省用 input.example.json
  --output     结果 JSON（优先于 RPA_OUTPUT_FILE）
  --login-only 仅打开登录窗口

平台运行（RPA_EXECUTION_SOURCE=platform）强制 mode=publish。
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import sys
import time
from pathlib import Path

try:
    from rpa_sdk import browser, log
except ModuleNotFoundError as error:
    _repo_root = Path(__file__).resolve().parents[3]
    _sdk_source = _repo_root / "apps" / "rpa-sdk" / "src"
    if not _sdk_source.is_dir():
        raise error
    sys.path.insert(0, str(_sdk_source))
    from rpa_sdk import browser, log

from modules.accounts import (
    ShopConfigError,
    load_shop_config,
    prepare_profile_dir,
    profile_lock,
    resolve_shop,
)
from modules.catalog import (get_specs, max_spec_num, read_rows, write_results, FlowError)
from modules.login import LoginCredentials, LoginError, ensure_shop_session
from modules.runtime import Runtime
from modules.normalize import (NormalizeError, build_normalize_text,
                               normalize_with_warmup, with_normalized_product)
from modules.precheck import check_one_product, build_preflight
from modules.selectors import HOME_URL
from workflows.jd import HealthPage, clean


def _find_browser(explicit=None, preferred=None):
    """定位浏览器可执行文件；平台显式指定时按指定类型，不做静默切换。"""
    if preferred not in {None, "chrome", "sincerely"}:
        raise FlowError("BROWSER_CONFIG_INVALID", "浏览器类型须为 chrome 或 sincerely")
    if explicit:
        path = os.path.abspath(os.path.expandvars(explicit))
        if not os.path.isfile(path):
            raise FlowError("BROWSER_NOT_FOUND", f"指定的浏览器不存在：{path}")
        return preferred or "chrome", path
    local = os.environ.get("LOCALAPPDATA") or ""
    sincerely = os.path.join(local, "Chromium", "Application", "chrome.exe")
    chrome_candidates = [
        os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), local)
        if base
    ]
    if preferred == "sincerely":
        if os.path.isfile(sincerely):
            return "sincerely", sincerely
        raise FlowError("BROWSER_NOT_FOUND", "未找到计划指定的 Sincerely Chromium")
    if preferred == "chrome":
        for candidate in chrome_candidates:
            if os.path.isfile(candidate):
                return "chrome", candidate
        raise FlowError("BROWSER_NOT_FOUND", "未找到计划指定的 Google Chrome")
    if os.path.isfile(sincerely):
        return "sincerely", sincerely
    for chrome in chrome_candidates:
        if os.path.isfile(chrome):
            return "chrome", chrome
    return "chrome", None


# 单账号兼容模式（没传 shopName 也没传手机号）沿用浏览器默认数据目录，
# 保留历史登录态；一旦传了店铺或手机号，就切到按「手机号 + 店铺」隔离的目录：
#   %LOCALAPPDATA%\RpaJd\profiles\jd_<手机号>_<店铺名 md5 前 8 位>
# Chrome:    %LOCALAPPDATA%\Google\Chrome\User Data
# Sincerely: %LOCALAPPDATA%\Chromium\User Data
FIXED_PROFILE_DIR = "User Data"



def _profile_for_shop( platform: str = "jd", browser_type: str = "chrome") -> str:
    """返回固定的登录态目录，忽略 shopName。

    优先用 RPA_PROFILE_DIR 环境变量指定的完整路径；否则在浏览器数据目录下用 FIXED_PROFILE_DIR。
    目录与流程包版本无关，重新发版不会丢失登录态。
    """
    override = os.environ.get("RPA_PROFILE_DIR")
    if override:
        return os.path.abspath(os.path.expandvars(override))
    local = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local")
    root = os.environ.get("RPA_PROFILE_ROOT")
    if not root:
        vendor = "Chromium" if browser_type == "sincerely" else os.path.join("Google", "Chrome")
        root = os.path.join(local, vendor)
    return os.path.join(os.path.expandvars(root), FIXED_PROFILE_DIR)


def _browser_config(inputs):
    config = dict(inputs.get("browser") or {})
    spec_path = os.getenv("RPA_BROWSER_SPEC_FILE")
    if spec_path:
        try:
            spec = json.loads(Path(spec_path).read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FlowError("BROWSER_CONFIG_INVALID", "平台下发的浏览器配置文件无法读取") from exc
        if not isinstance(spec, dict):
            raise FlowError("BROWSER_CONFIG_INVALID", "平台下发的浏览器配置须为 JSON 对象")
        config.update(spec)
    return config


def execution_inputs(inputs, source):
    """平台来源强制 publish；本地默认 publish。"""
    result = dict(inputs)
    if source == "platform":
        result["mode"] = "publish"
    else:
        result.setdefault("mode", "publish")
    return result


def load_inputs(args):
    input_path = args.input or os.getenv("RPA_INPUT_FILE")
    if input_path:
        path = Path(input_path).resolve()
        if not path.is_file():
            raise SystemExit(f"找不到参数文件: {path}")
        inputs = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(inputs, dict):
            raise FlowError("INPUT_INVALID", "参数须为 JSON 对象")
        return inputs, path

    if getattr(sys, "frozen", False):
        path = Path(sys.executable).resolve().parent / "input.json"
        if path.is_file():
            inputs = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(inputs, dict):
                return inputs, path
    return {}, None


def _writeback_normalized(df, index):
    def writeback(normalized):
        for column, value in (
            ("品牌", normalized.brand),
            ("通用名", normalized.common_name),
            ("商品规格", normalized.spec),
        ):
            if value and column in df.columns:
                df.at[index, column] = value
    return writeback


def _format_success_message(report):
    """把实际/未上架规格写进结果，便于区分哪些规格真正创建了。"""
    created = list((report or {}).get("specsCreated") or [])
    skipped = list((report or {}).get("specsSkipped") or [])
    if not skipped:
        return "上传成功"
    skipped_specs = "、".join(str(item.get("spec") or "") for item in skipped if item.get("spec"))
    reasons = list(dict.fromkeys(
        str(item.get("reason") or "") for item in skipped if item.get("reason")
    ))
    parts = [f"实际上架规格：{'、'.join(created) or '无'}"]
    if skipped_specs:
        parts.append(f"未上架规格：{skipped_specs}")
    if reasons:
        parts.append(f"原因：{'；'.join(reasons)}")
    return "上传成功（" + "；".join(parts) + "）"


def run_row(page, row, index, total, logger, publish=True,
            normalize_base_url=None, on_normalized=None):
    """单条商品：采集 → 归一化(含预热) → 写回 → 建品 → … → 保存/上架。"""
    product_id = clean(row.get("商品ID"))
    logger.info("product.started", f"开始处理商品 ID={product_id or '-'}（第{index + 1}/{total}条）")
    page.reset_product_context(product_id)
    spec_report = {"specsCreated": [], "specsSkipped": []}
    with logger.step("collect", "采集标品库全部结果行"):
        page.collect_std_candidates(row)
    with logger.step("normalize", "归一化基准规格并预热采集文本"):
        try:
            source_text = build_normalize_text(row)
            normalized = normalize_with_warmup(
                source_text, page.search_results,
                base_url=normalize_base_url, logger=logger)
        except NormalizeError as exc:
            raise FlowError(exc.code, str(exc)) from exc
        logger.info("spec.normalized",
                    f"商品 {product_id} 归一化: "
                    f"品牌[{clean(row.get('品牌')) or '-'}]→[{normalized.brand or '-'}] "
                    f"通用名[{clean(row.get('通用名')) or '-'}]→[{normalized.common_name or '-'}] "
                    f"规格[{clean(row.get('商品规格')) or '-'}]→[{normalized.spec}]",
                    productId=product_id, sourceText=source_text,
                    rawBrand=clean(row.get("品牌")),
                    normalizedBrand=normalized.brand,
                    rawCommonName=clean(row.get("通用名")),
                    normalizedCommonName=normalized.common_name,
                    rawSpec=clean(row.get("商品规格")),
                    normalizedSpec=normalized.spec,
                    cacheHit=normalized.cache_hit)
        if on_normalized:
            on_normalized(normalized)
        row = with_normalized_product(row, normalized)
    with logger.step("create", "药品标品库查询并建品"):
        page.create_by_approval(row)
    specs = get_specs(row, page.max_spec_num)
    if not specs:
        raise FlowError("SPEC_EMPTY", "无规格数据")
    with logger.step("price", "建品页填写价格与库存"):
        page.fill_create_price(row, specs)
    with logger.step("edit", "回商品列表并进入编辑页"):
        page.back_and_edit(row)
    with logger.step("basic", "填写标题/搜索关键词与货号"):
        page.fill_keyword_and_huohao(product_id, row=row)
    with logger.step("spec", "设置销售属性规格"):
        spec_report = page.fill_specs(row, specs) or spec_report
    with logger.step("sku", "填写 SKU 详情"):
        page.enable_merchant_sku()
        page.fill_sku_rows(specs)
    with logger.step("logistics", "设置发货时效"):
        page.select_dropdown("发货时效", "48小时内发货", scope="商品物流")
        # 运费模板 / 包装长 暂跳过（用户确认可不填）；若保存被京东拦截再放开
        # page.select_dropdown("设置运费模版", "默认模板", scope="商品物流")
        # page.fill_package_size()
    with logger.step("save", "保存/上架"):
        page.save(publish=publish)
    logger.info("product.finished", f"商品 {product_id} 处理完成")
    return spec_report


def main(argv=None):
    parser = argparse.ArgumentParser(description="京东健康极致发品，SDK + DrissionPage 运行")
    parser.add_argument("--input", help="参数 JSON，优先于 RPA_INPUT_FILE")
    parser.add_argument("--output", help="结果 JSON，优先于 RPA_OUTPUT_FILE")
    parser.add_argument("--login-only", action="store_true", help="仅打开店铺登录窗口")
    parser.add_argument("--excel", help="商品 Excel 路径（覆盖 input.excelPath）")
    parser.add_argument("--mode", choices=["validate", "publish"], default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--wait-login-seconds", type=float, default=None)
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args(argv)

    log.configure(process_code="jd-health-create-dpage")
    try:
        inputs, cfg_path = load_inputs(args)
        from rpa_sdk import profiles
        inputs = profiles.apply_login_config(inputs)
        inputs = execution_inputs(inputs, os.getenv("RPA_EXECUTION_SOURCE"))
        log.configure(process_code="jd-health-create-dpage", **inputs.get("logging", {}))

        # CLI 便捷覆盖
        if args.excel:
            inputs["excelPath"] = str(Path(os.path.expandvars(args.excel)).resolve())
        if args.mode:
            inputs["mode"] = args.mode
        if args.limit is not None:
            inputs["limit"] = args.limit
        if args.wait_login_seconds is not None:
            inputs["waitLoginSeconds"] = args.wait_login_seconds
        if args.headless:
            inputs.setdefault("browser", {})["headless"] = True

        # 相对路径基准：有参数文件用其目录，否则用当前工作目录
        cfg_dir = cfg_path.parent if cfg_path is not None else Path.cwd()
        for key in ("excelPath", "workDir"):
            val = inputs.get(key)
            if val:
                p = Path(os.path.expandvars(val))
                if not p.is_absolute():
                    p = cfg_dir / p
                inputs[key] = str(p.resolve())

        # 兜底：没有任何配置时，依次在脚本/可执行文件同级、流程包根、仓库根、cwd 下找 data/jd.xlsx
        if not inputs.get("excelPath"):
            _base = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
                     else Path(__file__).resolve().parent)
            _candidates = [
                _base / "data" / "jd.xlsx",            # 脚本/可执行文件同级 data
                _base.parent / "data" / "jd.xlsx",     # 流程包根 data
                _base.parents[2] / "data" / "jd.xlsx", # 仓库根 data
                Path.cwd() / "data" / "jd.xlsx",       # 兼容旧 cwd 行为
            ]
            inputs["excelPath"] = str(next((p for p in _candidates if p.is_file()), _candidates[0]))

        if not inputs.get("excelPath") or not os.path.isfile(inputs["excelPath"]):
            log.get_logger("entrypoint", "SYSTEM").error(
                "excel.missing", f"找不到数据文件: {inputs.get('excelPath')}")
            return 1

        # 浏览器配置（自动探测 + 配套 profile）
        local_appdata = os.environ.get("LOCALAPPDATA") or ""
        browser_config = _browser_config(inputs)
        btype, exe = _find_browser(browser_config.get("executablePath"), browser_config.get("type"))
        browser_config["type"] = btype
        browser_config["executablePath"] = exe
        if browser_config.get("profileDir"):
            # 显式指定的 profileDir 优先（高级用法）
            browser_config["profileDir"] = os.path.abspath(os.path.expandvars(browser_config["profileDir"]))
        # 未显式指定 profileDir 时，由店铺会话按「手机号 + 店铺」决定（见 main()）
        browser_config.setdefault("headless", False)
        browser_config.setdefault("keepOpen", False)
        browser_config.setdefault("startupTimeoutSeconds", 60)
        # 店铺会话：平台参数 shopName + 手机号 → 按「手机号 + 店铺」隔离的缓存目录。
        # 没有店铺和收信号码时，已配置账号使用账号专用目录，否则沿用历史默认目录。
        shop_name_input = clean(inputs.get("shopName") or os.getenv("JD_SHOP_NAME") or "")
        login_phone_input = clean(inputs.get("phone") or os.getenv("JD_LOGIN_PHONE") or "")
        credentials = LoginCredentials()
        if args.login_only or inputs.get("mode") != "validate":
            credentials = LoginCredentials.from_input(inputs)
        shop_profile = resolve_shop(
            shop_name_input,
            load_shop_config(),
            phone=login_phone_input,
            phone_fallback=os.getenv("JD_LOGIN_PHONE", ""),
            login_account=credentials.account,
        )
        managed_spec = profiles.managed()
        if managed_spec:
            from dataclasses import replace
            resolved = profiles.describe(managed_spec)
            browser_config["profileDir"] = str(resolved.path)
            shop_profile = replace(shop_profile, profile_dir=str(resolved.path))
        explicit_profile = bool(browser_config.get("profileDir"))
        if explicit_profile:
            pass  # 高级用法：显式目录优先，不参与按店铺隔离
        elif shop_profile.shop_name or shop_profile.phone or credentials.account:
            browser_config["profileDir"] = prepare_profile_dir(shop_profile)
        else:
            browser_config["profileDir"] = _profile_for_shop(
                platform="jd", browser_type=btype)
        inputs["browser"] = browser_config
        if args.login_only or inputs.get("mode") != "validate":
            profile_dir = browser_config["profileDir"]
            if Path(profile_dir).exists():
                log.get_logger("entrypoint", "SYSTEM").info(
                    "profile.cached", f"找到已存登录态目录: {profile_dir}")
            else:
                log.get_logger("entrypoint", "SYSTEM").info(
                    "profile.new", f"未找到登录态，将跳转登录页: {profile_dir}")
            log.get_logger("entrypoint", "SYSTEM").info(
                "shop.profile",
                f"店铺={shop_profile.shop_name or '(默认)'} "
                f"手机号={shop_profile.phone_masked or '(未配置)'} "
                f"缓存={Path(profile_dir).name}")

        timeout = float(inputs.get("timeoutSeconds", 40))
        if not math.isfinite(timeout) or not 1 <= timeout <= 300:
            log.get_logger("entrypoint", "SYSTEM").error(
                "input.invalid", f"timeoutSeconds 须在 1 至 300 之间: {timeout}")
            return 1

        excel_dir = Path(inputs["excelPath"]).resolve().parent
        work = Path(inputs.get("workDir") or excel_dir)
        inputs["workDir"] = str(work)
        runtime = Runtime(work, output=args.output)
        logger = log.get_logger("health_create")

        with runtime:
            if args.login_only:
                if browser_config.get("headless"):
                    log.get_logger("entrypoint", "SYSTEM").error(
                        "input.invalid", "登录窗口须设置 headless=false")
                    return 1
                with browser.open({**browser_config, "keepOpen": True}) as session:
                    session.page.get(HOME_URL)
                    runtime.log("login.opened", "请在浏览器完成登录，然后关闭窗口再运行流程", "login")
                result = runtime.complete([])
                return 0 if result["status"] == "SUCCEEDED" else 1

            # validate 模式：只读 Excel 校验 + 归一化文本拼装，不启动浏览器
            if inputs.get("mode") == "validate":
                df = read_rows(inputs["excelPath"])
                if "结果" not in df.columns:
                    df["结果"] = ""
                items = []
                for index, row in df.iterrows():
                    product_id = clean(row.get("商品ID"))
                    try:
                        source_text = build_normalize_text(row)
                    except NormalizeError as exc:
                        items.append({"productId": product_id, "row": int(index) + 1,
                                      "status": "FAILED", "errorCode": exc.code, "message": str(exc),
                                      "normalizedSpec": None, "screenshot": None, "durationMs": 0})
                        continue
                    items.append({"productId": product_id, "row": int(index) + 1,
                                  "status": "VALIDATED", "errorCode": None,
                                  "message": f"规格归一化文本: {source_text}",
                                  "normalizedSpec": None, "screenshot": None, "durationMs": 0})
                runtime.log("excel.validated", f"校验完成，共 {len(items)} 条", "input", count=len(items))
                result = runtime.complete(items)
                return 0 if result["status"] == "SUCCEEDED" else 1

            # publish 模式
            df = read_rows(inputs["excelPath"])
            if "结果" not in df.columns:
                df["结果"] = ""
            spec_count = max_spec_num(df)
            publish = inputs.get("submitAction", "list") == "list"
            normalize_base_url = inputs.get("normalizeBaseUrl") or None

            status = 0
            items = []
            processed = 0
            limit = int(inputs.get("limit", 0) or 0)
            # 同一缓存目录不能被两个浏览器同时占用；显式 profileDir 不参与隔离，不加锁
            lock_ctx = contextlib.nullcontext() if explicit_profile else profile_lock(
                browser_config["profileDir"])
            sdk_config = {k:v for k,v in browser_config.items() if k != "profileDir"} if managed_spec else browser_config
            with lock_ctx, browser.open(sdk_config) as session:
                page = HealthPage(session.page, logger, timeout=timeout, max_spec_num=spec_count)
                runtime.log(
                    "login.profile",
                    f"profileDir={browser_config.get('profileDir')}; "
                    f"店铺={shop_profile.shop_name or '(未指定)'} "
                    f"手机号={shop_profile.phone_masked or '(未配置)'}",
                    "login",
                )
                try:
                    cache_status, shop_name = ensure_shop_session(
                        page.page,
                        shop_profile,
                        credentials=credentials,
                        log=lambda stage, detail="": runtime.log(stage, detail, "login"),
                        wait_seconds=float(inputs.get("waitLoginSeconds", 600)),
                        read_shop=page.shop_name,
                    )
                except LoginError as exc:
                    logger.error("login.failed", str(exc))
                    runtime.log("login.failed", str(exc), "login", errorCode=exc.code)
                    runtime.complete([], exc.code, context={
                        "shopName": shop_profile.shop_name,
                        "phoneMasked": shop_profile.phone_masked,
                        "cacheStatus": exc.code,
                    })
                    return 1
                except FlowError as exc:
                    logger.error("login.failed", str(exc))
                    runtime.log("login.failed", str(exc), "login", errorCode=exc.code)
                    runtime.complete([], exc.code)
                    return 1
                runtime.log("shop.session", f"店铺={shop_name} 缓存={cache_status}", "login")

                preflight = build_preflight(page, {**inputs, "shopName": inputs.get("shopName") or shop_name},
                                            timeout=timeout)
                for index, row in df.iterrows():
                    if limit and processed >= limit:
                        logger.info("excel.limit", f"已处理 {processed} 条，按 limit 停止")
                        break
                    if clean(row.get("结果")):
                        logger.info("product.skipped", f"第{index + 1}条跳过，已有结果")
                        continue
                    processed += 1
                    product_id = clean(row.get("商品ID"))
                    started = time.monotonic()
                    item = {"productId": product_id, "row": int(index) + 1,
                            "status": "FAILED", "errorCode": None, "message": "",
                            "normalizedSpec": None, "screenshot": None, "durationMs": 0}
                    try:
                        if preflight is not None:
                            decision = preflight.check(product_id)
                            if decision.allowed:
                                logger.info("precheck.banned.ok", f"商品 {product_id} 禁售校验通过", productId=product_id)
                            else:
                                logger.info("precheck.banned.blocked",
                                            f"商品 {product_id} 禁售校验未通过: {decision.message or '未知原因'}",
                                            productId=product_id)
                                raise FlowError("BANNED_BLOCKED", decision.message or "禁售校验未通过")
                            passed, reason = check_one_product(row, platform="jd", shop_name=shop_name)
                            if passed:
                                logger.info("precheck.price.ok", f"商品 {product_id} 控价校验通过", productId=product_id)
                            else:
                                logger.info("precheck.price.blocked",
                                            f"商品 {product_id} 控价校验未通过: {reason}", productId=product_id)
                                raise FlowError("PRICE_BLOCKED", reason)
                        with log.context(productId=product_id, excelRow=int(index) + 1):
                            spec_report = run_row(page, row, index, len(df), logger, publish=publish,
                                                  normalize_base_url=normalize_base_url,
                                                  on_normalized=_writeback_normalized(df, index))
                        spec_report = spec_report or {}
                        success_message = _format_success_message(spec_report)
                        df.at[index, "结果"] = success_message
                        item.update(
                            status="SUCCEEDED",
                            errorCode=None,
                            message=success_message,
                            specsCreated=list(spec_report.get("specsCreated") or []),
                            specsSkipped=list(spec_report.get("specsSkipped") or []),
                        )
                    except KeyboardInterrupt:
                        write_results(inputs["excelPath"], df)
                        raise
                    except Exception as exc:
                        code = getattr(exc, "code", "PROCESS_FAILED")
                        if isinstance(exc, FlowError):
                            detail = str(exc) or code
                            if code == "BANNED_BLOCKED":
                                text = f"禁售未通过: {detail}"
                            elif code == "PRICE_BLOCKED":
                                text = f"控价未通过: {detail}"
                            elif code == "RX_LIMIT_BLOCKED":
                                text = f"处方限量未通过: {detail}"
                            elif code == "STD_NOT_FOUND":
                                text = f"标品库无该商品: {detail}"
                            elif code == "STD_QUERY_MISMATCH":
                                text = f"标品查询条件不匹配: {detail}"
                            elif code == "STD_BUILD_MATCH_MISMATCH":
                                text = f"标品候选四字段匹配不上: {detail}"
                            elif code == "STD_BUILD_AMBIGUOUS":
                                text = f"标品候选多条匹配: {detail}"
                            else:
                                text = f"失败({code}): {detail}"
                        else:
                            text = f"{type(exc).__name__}: {exc}"
                        df.at[index, "结果"] = text
                        blocked_codes = {
                            "BANNED_BLOCKED",
                            "PRICE_BLOCKED",
                            "RX_LIMIT_BLOCKED",
                            "APPROVAL_EMPTY",
                            "STD_NOT_FOUND",
                            "STD_QUERY_MISMATCH",
                            "STD_BUILD_MATCH_MISMATCH",
                            "STD_BUILD_AMBIGUOUS",
                        }
                        item.update(
                            status="BLOCKED" if code in blocked_codes else "FAILED",
                            errorCode=code,
                            message=text,
                        )
                        logger.error("product.failed", text, errorCode=code, productId=product_id)
                        status = 1
                    finally:
                        item["durationMs"] = round((time.monotonic() - started) * 1000)
                        items.append(item)
                        runtime.complete(items)
                        write_results(inputs["excelPath"], df)
            result = runtime.complete(items, context={
                "shopName": shop_name,
                "phoneMasked": shop_profile.phone_masked,
                "cacheStatus": cache_status,
            })
            return 0 if result["status"] == "SUCCEEDED" else 1
    except Exception as exc:
        code = getattr(exc, "code", "INPUT_INVALID")
        detail = str(exc) if str(exc) else repr(exc)
        log.get_logger("entrypoint", "SYSTEM").error(
            "execution.failed", f"流程启动失败: {detail}", errorCode=code, error=exc)
        return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        raise SystemExit(130)
