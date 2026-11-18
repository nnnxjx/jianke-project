# -*- coding: utf-8 -*-
"""京东「健康极致发品」建品流程 —— rpa_sdk + DrissionPage 版。

用法：
  python main.py                          # 跑 E:\\py-rpa\\data\\jd.xlsx
  python main.py --excel 数据.xlsx
  python main.py --login-only             # 只开登录窗口，登录后关掉窗口再正式跑

商品规格归一化：采集阶段只填批准文号（国药准字），跨页采集该批准文号下的
全部标品结果行，再调
POST /api/rpa/normalize。text 数组第 0 条是「品牌 通用名 商品规格」（唯一使用），
其后是采集行按同格式拼好的文本（只为写进服务端缓存做预热，结果一概不解析）。
取 results[index=0].normalized.spec 覆盖写回 Excel「商品规格」列，再用归一化
规格重查标品库并点「建品」。
服务地址由 --normalize-base-url 或 PRICE_PULSE_BASE_URL 指定，
默认 http://127.0.0.1:8000；基准归一化失败则该行不建品，结果写入「结果」列。

与 Selenium 版（src/jd_health_create）的差异：
  - 浏览器由 rpa_sdk.browser.open 独占式拉起（独立 profile + 调试端口），
    不再依赖 chromedriver；
  - 交互全部换成 DrissionPage 原生（CDP 真实点击/输入），见 page.py；
  - 日志走 rpa_sdk.log 结构化输出，同时写回 Excel「结果」列。
"""
from __future__ import annotations

import argparse
import os
import sys

_here = os.path.abspath(os.path.dirname(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)
_src = os.path.split(_here)[0]
if _src not in sys.path:
    sys.path.append(_src)

# 本工程要的是仓库自带的 rpa_sdk（apps/rpa-sdk，DrissionPage 体系）。
# 环境里常装着另一个**同名但不同物**的包（AITMC rpa_sdk 1.1.3，Playwright 体系）：
# 它没有 browser 模块，直接 pip 覆盖安装又会弄坏依赖它的其它流程。
# 因此把仓库 SDK 源码目录放到 sys.path 最前面——只影响本进程，不动环境。
_repo = os.path.split(_src)[0]
_sdk_src = os.path.join(_repo, "apps", "rpa-sdk", "src")
if os.path.isdir(os.path.join(_sdk_src, "rpa_sdk")):
    sys.path.insert(0, _sdk_src)

try:
    from rpa_sdk import browser, log                  # noqa: E402
except ImportError as exc:                            # noqa: E402
    raise SystemExit(
        f"导入 rpa_sdk 失败：{exc}\n"
        f"本工程需要仓库自带的 rpa_sdk（{_sdk_src}，DrissionPage 体系）；"
        "当前环境里装的可能是另一个同名包，它不提供 browser 模块。")

from excel import get_specs, max_spec_num, read_rows, write_results   # noqa: E402
from page import FlowError, HealthPage, clean                         # noqa: E402
from jd_selectors import HOME_URL                                     # noqa: E402
from spec_normalize import (BASE_URL_ENV, DEFAULT_BASE_URL, NORMALIZE_PATH,  # noqa: E402
                            NormalizeError, build_normalize_text,
                            normalize_with_warmup, with_normalized_spec)

DEFAULT_EXCEL = os.path.join(os.getcwd(), "data", "jd.xlsx")


def _find_browser(explicit=None):
    """定位浏览器可执行文件，返回 (type, path)。

    与老工程 src/jd_health_create 对齐：它的 undriver_detection / sincerely_detection
    用的都是 %LOCALAPPDATA%\\Chromium\\Application\\chrome.exe（sincerely 的 Chromium），
    所以这里也优先用它，机器没装 sincerely 时才退回 Google Chrome。

    注意：sincerely 的 Chromium 只认自己那套 user-data-dir，放到自建目录里会
    启动后立刻自杀（实测），所以 profile 目录也要跟着配套（见 main 里的选择）。

    rpa_sdk 的 type=chrome 只认 Google Chrome 的若干默认位置，找不到就抛
    BROWSER_NOT_FOUND；type=sincerely 则必须显式给 executablePath（它的候选
    列表是空的）。所以这里必须自己定位路径。
    """
    if explicit:
        return "chrome", os.path.abspath(explicit)
    local = os.environ.get("LOCALAPPDATA") or ""
    candidate = os.path.join(local, "Chromium", "Application", "chrome.exe")
    if os.path.isfile(candidate):
        return "sincerely", candidate
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"),
                 local):
        if base:
            chrome = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(chrome):
                return "chrome", chrome
    return "chrome", None


def _price_precheck():
    """控价预检（与公共模块同源）；导入失败就跳过，不阻断建品。"""
    try:
        from common.service.price_precheck import check_one_product
        return check_one_product
    except Exception:                                  # noqa: BLE001
        return None


def _banned_preflight(shop_name):
    """禁售预检（与公共模块同源）；导入或构造失败就返回 None，不阻断建品。

    复用 common.service.banned_channel 的 BannedChannelPreflight；其内部会自行
    构造带进程内缓存的 BannedChannelClient（与 price_precheck 的共享缓存思路一致，
    但两者客户端类型不同，不能共用实例）。
    """
    try:
        from common.service.banned_channel import BannedChannelPreflight  # noqa: E402
        return BannedChannelPreflight("jd", shop_name)
    except Exception:                                  # noqa: BLE001
        return None


def _writeback_spec(df, index):
    """返回把归一化规格直接覆盖写回该行的回调（lambda 里不能写赋值语句）。"""
    def writeback(spec):
        df.at[index, "商品规格"] = spec
    return writeback


def run_row(page, row, index, total, logger, publish=True,
            normalize_base_url=None, on_normalized=None):
    """单条商品：采集 → 归一化(含预热) → 写回 → 建品 → … → 保存/上架。"""
    product_id = clean(row.get("商品ID"))
    logger.info("product.started", f"开始处理商品 ID={product_id or '-'}"
                                   f"（第{index + 1}/{total}条）")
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
        raw_spec = clean(row.get("商品规格"))
        logger.info("spec.normalized",
                    f"商品 {product_id} 规格归一化: {raw_spec or '-'} → {normalized.spec}",
                    productId=product_id, sourceText=source_text, rawSpec=raw_spec,
                    normalizedSpec=normalized.spec, cacheHit=normalized.cache_hit)
        # 归一化成功即覆盖写回；后续建品失败也保留该值
        if on_normalized:
            on_normalized(normalized.spec)
        row = with_normalized_spec(row, normalized)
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
        page.fill_specs(row, specs)
    with logger.step("sku", "填写 SKU 详情"):
        page.enable_merchant_sku()
        page.fill_sku_rows(specs)
    with logger.step("logistics", "设置发货时效与运费模板"):
        page.select_dropdown("发货时效", "48小时内发货", scope="商品物流")
        #page.select_dropdown("设置运费模版", "默认模板", scope="商品物流")
        #page.fill_package_size()
    with logger.step("save", "保存/上架"):
        page.save(publish=publish)
    logger.info("product.finished", f"商品 {product_id} 处理完成")


def main(argv=None):
    parser = argparse.ArgumentParser(description="京东健康极致发品，SDK + DrissionPage 运行")
    parser.add_argument("--excel", default=DEFAULT_EXCEL, help="商品数据 Excel 路径")
    parser.add_argument("--profile-dir", default=None, help="浏览器 profile 目录（独占）")
    parser.add_argument("--headless", action="store_true", help="无头模式（不建议，登录需人工）")
    parser.add_argument("--keep-open", action="store_true", help="结束后保留浏览器窗口")
    parser.add_argument("--login-only", action="store_true", help="仅打开登录窗口")
    parser.add_argument("--chrome-path", default=None,
                        help="浏览器可执行文件（默认自动探测 Google Chrome，"
                             "其次 sincerely 的 Chromium）")
    parser.add_argument("--wait-login-seconds", type=float, default=600,
                        help="等待人工登录的最长时间（秒）")
    parser.add_argument("--timeout", type=float, default=40, help="单步定位超时（秒）")
    parser.add_argument("--limit", type=int, default=0,
                        help="只处理前 N 条，处理完即停（0 = 全部）；首跑建议 1")
    parser.add_argument("--publish", action="store_true",
                        help="最后一步点「提交并上架」直接上架（默认只保存草稿）")
    parser.add_argument("--normalize-base-url", default=None,
                        help="商品规格归一化服务地址（默认取环境变量 "
                             "PRICE_PULSE_BASE_URL，否则 http://127.0.0.1:8000）")
    args = parser.parse_args(argv)

    log.configure(process_code="jd-health-create")
    logger = log.get_logger("health_create")
    logger.info("normalize.config",
                f"商品规格归一化服务: "
                f"{args.normalize_base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL}"
                f"（文本归一化接口 {NORMALIZE_PATH}）")

    excel_path = os.path.abspath(args.excel)
    if not os.path.isfile(excel_path):
        logger.error("excel.missing", f"找不到数据文件: {excel_path}")
        return 1
    df = read_rows(excel_path)
    if "结果" not in df.columns:
        df["结果"] = ""
    spec_count = max_spec_num(df)
    logger.info("excel.loaded", f"读取完成，共{len(df)}条数据，最大规格列号={spec_count}")

    local_appdata = os.environ.get("LOCALAPPDATA") or ""
    browser_type, executable = _find_browser(args.chrome_path)
    if browser_type == "sincerely" and not executable:
        logger.error("browser.missing", "未发现浏览器，请用 --chrome-path 指定 chrome.exe")
        return 1
    # profile 必须和浏览器配套：
    #   1) sincerely 的 Chromium 只认自己那个 User Data，换成自建目录会启动后自杀；
    #   2) 高版本 Chrome 打开 Chromium 的 profile 会做数据迁移，迁完 sincere 客户端
    #      就打不开了。所以两边要么一起用 sincere 的，要么一起用 Chrome 的。
    if args.profile_dir:
        profile_dir = os.path.abspath(args.profile_dir)
    elif browser_type == "sincerely":
        profile_dir = os.path.join(local_appdata, "Chromium", "User Data")
    else:
        # 打包成 exe 后 __file__ 落在临时解压目录（onefile 每次运行都换一个），
        # profile 必须放在 exe 所在目录，否则登录态每次运行都丢。
        base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else _here
        profile_dir = os.path.join(base_dir, ".rpa", "browser-profile")
    browser_config = {
        "mode": "launch",
        "type": browser_type,
        "executablePath": executable,      # None 时交给 SDK 自动探测
        "headless": args.headless,
        "keepOpen": True if args.login_only else args.keep_open,
        "profileDir": profile_dir,
        "startupTimeoutSeconds": 60,
    }
    check_one_product = _price_precheck()
    if check_one_product is None:
        logger.warning("precheck.price.skip",
                       "控价预检不可用（模块导入失败），本轮跳过控价检查")
    status = 0
    with browser.open(browser_config) as session:
        page = HealthPage(session.page, logger, timeout=args.timeout,
                          max_spec_num=spec_count)
        if args.login_only:
            session.page.get(HOME_URL)
            logger.info("login.opened", "请在浏览器完成登录，然后关闭窗口再运行流程")
            return 0
        try:
            shop_name = page.login(timeout=args.wait_login_seconds)
        except FlowError as exc:
            logger.error("login.failed", str(exc))
            return 1
        preflight = _banned_preflight(shop_name)
        if preflight is None:
            logger.warning("precheck.banned.skip",
                           "禁售预检不可用（模块导入/构造失败），本轮跳过禁售检查")
        processed = 0
        for index, row in df.iterrows():
            # 只统计实际处理的条数：已有结果的跳过行不占额度
            if args.limit and processed >= args.limit:
                logger.info("excel.limit", f"已处理 {processed} 条，按 --limit 停止")
                break
            if clean(row.get("结果")):
                logger.info("product.skipped", f"第{index + 1}条跳过，已有结果: "
                                               f"{clean(row.get('结果'))}")
                continue
            processed += 1
            product_id = clean(row.get("商品ID"))
            message = ""
            try:
                if preflight is not None:
                    decision = preflight.check(product_id)
                    if decision.allowed:
                        logger.info("precheck.banned.ok",
                                    f"商品 {product_id} 禁售校验通过",
                                    productId=product_id)
                    else:
                        logger.info("precheck.banned.blocked",
                                    f"商品 {product_id} 禁售校验未通过: "
                                    f"{decision.message or '未知原因'}",
                                    productId=product_id)
                        raise FlowError("BANNED_BLOCKED",
                                        decision.message or "禁售校验未通过")
                if check_one_product is not None:
                    passed, reason = check_one_product(row, platform="jd",
                                                       shop_name=shop_name)
                    if passed:
                        logger.info("precheck.price.ok",
                                    f"商品 {product_id} 控价校验通过",
                                    productId=product_id)
                    else:
                        logger.info("precheck.price.blocked",
                                    f"商品 {product_id} 控价校验未通过: {reason}",
                                    productId=product_id)
                        raise FlowError("PRICE_BLOCKED", reason)
                with log.context(productId=product_id, excelRow=index + 1):
                    run_row(page, row, index, len(df), logger, publish=True,
                            normalize_base_url=args.normalize_base_url,
                            on_normalized=_writeback_spec(df, index))
                df.at[index, "结果"] = "上传成功"
            except KeyboardInterrupt:
                write_results(excel_path, df)
                raise
            except Exception as exc:                   # noqa: BLE001
                code = getattr(exc, "code", "PROCESS_FAILED")
                if isinstance(exc, FlowError):
                    detail = str(exc) or code
                    if code == "BANNED_BLOCKED":
                        text = f"禁售未通过: {detail}"
                    elif code == "PRICE_BLOCKED":
                        text = f"控价未通过: {detail}"
                    else:
                        text = f"失败({code}): {detail}"
                else:
                    text = f"{type(exc).__name__}: {exc}"
                df.at[index, "结果"] = text
                message = text
                logger.error("product.failed", message,
                             errorCode=code, productId=product_id)
                status = 1
            else:
                logger.info("product.succeeded", f"第{index + 1}条结果: 上传成功",
                            productId=product_id)
            write_results(excel_path, df)
    return status


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        raise SystemExit(130)
