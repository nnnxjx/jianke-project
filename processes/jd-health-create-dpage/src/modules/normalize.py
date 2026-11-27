# -*- coding: utf-8 -*-
"""商品规格归一化（Price Pulse 文本归一化接口）。

京东「健康极致发品」建品时，Excel 的「商品规格」用于药品标品库查询、选择标品
和销售属性规格。上架前把「品牌 通用名 商品规格」拼成文本，调文本归一化接口，
把 ``results[0].normalized.spec`` 作为本轮的「商品规格」，避免 Excel 里的
非标准写法查错标品。

接口：``POST /api/rpa/normalize``，请求体 ``{"text": "品牌 通用名 规格"}``
（只传单个字符串，不传数组；响应仍是 ``results`` / ``errors`` 数组，按 index=0 取）。
配置：环境变量 ``PRICE_PULSE_BASE_URL``，默认 ``http://127.0.0.1:8000``。

只使用归一化后的规格；品牌/通用名虽然解析出来供日志核对，但不会覆盖 Excel 原值。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import requests

BASE_URL_ENV = "PRICE_PULSE_BASE_URL"
#DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_BASE_URL = "http://price-pulse.internal.jianke.com"
NORMALIZE_PATH = "/api/rpa/normalize"
DEFAULT_TIMEOUT = (5, 60)
BATCH_LIMIT = 200
# rpa_sdk.log 的 message 截断 2000 字符、结构化数组截断 60 项，
# 每条日志只打印 20 条文本，保证大批量预热时也能完整看到实际请求内容。
LOG_TEXT_CHUNK = 20
TEXT_FIELDS = ("品牌", "通用名", "商品规格")


class NormalizeError(Exception):
    """归一化失败：code 会由 main 转成 FlowError 写进 Excel「结果」列。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class NormalizedProduct:
    text: str
    spec: str
    brand: str
    common_name: str
    cache_hit: bool


def clean(value) -> str:
    """Excel 单元格 / 接口字段 → 干净字符串（NaN/None 一律空串）。"""
    text = "" if value is None else str(value).strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def build_normalize_text(row) -> str:
    """按「品牌 空格 通用名 空格 规格」拼归一化文本；空字段跳过。"""
    parts = [clean(row.get(field)) for field in TEXT_FIELDS]
    text = " ".join(part for part in parts if part)
    if not text:
        raise NormalizeError("TEXT_EMPTY", "品牌/通用名/商品规格均为空，无法拼归一化文本")
    return text


def _payload(response) -> dict:
    try:
        data = response.json()
    except Exception as exc:                          # noqa: BLE001
        raise NormalizeError("UPSTREAM_ERROR", f"归一化接口返回非 JSON: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _error_detail(payload) -> tuple[str, str]:
    """兼容 ``{"code","message"}`` 与 FastAPI 的 ``{"detail": ...}``。"""
    detail = payload.get("detail")
    if isinstance(detail, dict):
        return clean(detail.get("code")), clean(detail.get("message"))
    if isinstance(detail, str):
        return "", clean(detail)
    return clean(payload.get("code")), clean(payload.get("message"))


def _at_index_zero(items) -> dict | None:
    """单条请求对应 index=0；服务省略 index 时退回数组首项。"""
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and item.get("index") == 0:
            return item
    for item in items:
        if isinstance(item, dict) and "index" not in item:
            return item
    return None


def normalize_text(text, *, base_url=None, session=None,
                   timeout=DEFAULT_TIMEOUT) -> NormalizedProduct:
    """把拼好的文本交给归一化接口；失败一律抛 :class:`NormalizeError`。

    :param text: 已拼好的完整文本（品牌 通用名 规格）
    :param base_url: 服务地址；未传时取 ``PRICE_PULSE_BASE_URL``，再取默认本地地址
    :param session: 可注入的 HTTP 客户端（测试用），需实现 ``post(url, json=..., timeout=...)``
    :param timeout: 请求超时（连接, 读取）
    """
    source = clean(text)
    if not source:
        raise NormalizeError("TEXT_EMPTY", "归一化文本为空")
    base = (base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
    url = base + NORMALIZE_PATH
    client = session or requests
    try:
        response = client.post(url, json={"text": source}, timeout=timeout)
    except requests.RequestException as exc:
        raise NormalizeError("UPSTREAM_ERROR", f"归一化接口调用失败: {exc}") from exc
    except Exception as exc:                          # noqa: BLE001
        raise NormalizeError("UPSTREAM_ERROR", f"归一化接口调用失败: {exc}") from exc

    status = getattr(response, "status_code", 0)
    payload = _payload(response)
    if status != 200:
        code, message = _error_detail(payload)
        raise NormalizeError(code or "UPSTREAM_ERROR",
                             message or f"归一化接口 HTTP {status}")

    hit = _at_index_zero(payload.get("results") or [])
    if hit is None:
        err = _at_index_zero(payload.get("errors") or [])
        if err is not None:
            raise NormalizeError(clean(err.get("code")) or "NORMALIZE_ERROR",
                                 clean(err.get("message")) or "归一化失败")
        raise NormalizeError("UPSTREAM_ERROR", "归一化响应缺少该文本的结果")

    normalized = hit.get("normalized")
    if not isinstance(normalized, dict):
        raise NormalizeError("SPEC_NORMALIZE_EMPTY", "归一化响应缺少 normalized")
    spec = clean(normalized.get("spec"))
    if not spec:
        raise NormalizeError("SPEC_NORMALIZE_EMPTY", "归一化规格为空")
    spec = _post_process_spec(spec)
    return NormalizedProduct(
        text=clean(hit.get("text")) or source,
        spec=spec,
        brand=clean(normalized.get("brand")),
        common_name=clean(normalized.get("commonName")),
        cache_hit=bool(hit.get("cacheHit")),
    )


def convert_mg_spec(spec_text: str) -> str:
    """``数字mg*数字(粒|片|丸|枚)`` 中 mg>=100 的转成 g（等于 100 也转）。

    仅命中上述形态时处理；ml、袋、揿、带冒号复合规格（如 ``5ml:5mg``）
    以及 mg<100 的片段一律原样保留。小数 mg（如 ``0.5mg*30片``）按数值判定，
    但 <100 同样保留原始写法。
    """
    pattern = re.compile(r"([0-9]+(?:\.[0-9]+)?)mg\*(\d+)(粒|片|丸|枚)")
    def replace_func(match):
        mg_val = float(match.group(1))
        num = match.group(2)
        suffix = match.group(3)
        if mg_val >= 100:
            g_val = round(mg_val / 1000, 3)
            g_str = f"{int(g_val)}" if g_val.is_integer() else f"{g_val}"
            return f"{g_str}g*{num}{suffix}"
        return f"{match.group(1)}mg*{num}{suffix}"
    return pattern.sub(replace_func, spec_text)


def _post_process_spec(spec: str) -> str:
    """归一化结果的后处理（预留以后扩展其它规则）；当前仅 mg→g。"""
    return convert_mg_spec(spec)



def with_normalized_product(row, normalized: NormalizedProduct):
    """用归一化结果覆盖品牌/通用名/规格；接口字段为空时保留 Excel 原值。"""
    updated = row.copy()
    for column, value in (
        ("品牌", normalized.brand),
        ("通用名", normalized.common_name),
        ("商品规格", normalized.spec),
    ):
        if value:
            updated[column] = value
    return updated


def with_normalized_spec(row, normalized: NormalizedProduct):
    """兼容旧调用：等同于 with_normalized_product。"""
    return with_normalized_product(row, normalized)


def build_candidate_text(row) -> str:
    """按「品牌 通用名 规格」拼完整文本，与 Excel 基准同格式。

    fields 由 SEARCH_ROWS_JS 按表头列下标给出。hash 对象是完整文本，
    所以绝不能把纯规格或整行 dataText 丢去预热（格式不同等于白预热）。
    拼不出来的行返回空串，由调用方跳过。
    """
    fields = row.get("fields") or {}
    parts = [clean(fields.get("brand")), clean(fields.get("commonName")),
             clean(fields.get("spec"))]
    return " ".join(part for part in parts if part)


def _looks_dirty(spec) -> bool:
    """缓存脏数据的轻量判据：同一「数字+单位」片段重复出现（如 270粒*270粒）。"""
    text = clean(spec)
    spec = _post_process_spec(spec)
    if not text:
        return True
    pieces = re.findall(r"\d+(?:\.\d+)?\s*[^\d\s*×xX]+", text)
    return any(pieces.count(piece) > 1 for piece in set(pieces))


def _first_result(payload, source) -> NormalizedProduct | None:
    """只解析 index=0（Excel 基准）；返回 None 表示要降级单条重试。"""
    results = [item for item in (payload.get("results") or []) if isinstance(item, dict)]
    errors = [item for item in (payload.get("errors") or []) if isinstance(item, dict)]
    hit = next((item for item in results if item.get("index") == 0), None)
    if hit is None and len(results) == 1 and "index" not in results[0]:
        hit = results[0]                         # 服务省略 index 时兜底
    if hit:
        normalized = hit.get("normalized")
        if not isinstance(normalized, dict):
            raise NormalizeError("SPEC_NORMALIZE_EMPTY", "归一化响应缺少 normalized")
        echo = clean(hit.get("text")) or source
        # 8005 没调通时的兜底结果：未命中缓存 + commonName 退化成整串原文 + brand/spec 为空
        if (not bool(hit.get("cacheHit"))
                and clean(normalized.get("commonName")) == echo
                and not clean(normalized.get("brand"))
                and not clean(normalized.get("spec"))):
            raise NormalizeError("UPSTREAM_FALLBACK", "8005 未调通，返回兜底结果")
        spec = clean(normalized.get("spec"))
        if not spec:
            raise NormalizeError("SPEC_NORMALIZE_EMPTY", "归一化规格为空")
        spec = _post_process_spec(spec)
        return NormalizedProduct(
            text=echo,
            spec=spec,
            brand=clean(normalized.get("brand")),
            common_name=clean(normalized.get("commonName")),
            cache_hit=bool(hit.get("cacheHit")),
        )
    err = next((item for item in errors if item.get("index") == 0), None)
    if err:
        raise NormalizeError(clean(err.get("code")) or "NORMALIZE_ERROR",
                             clean(err.get("message")) or "归一化失败")
    return None


def _log_request_texts(logger, batch_no, texts):
    """把实际 POST 的 ``text`` 数组分段打印出来（第 1 片的 index=0 是 Excel 基准）。"""
    for part_no, start in enumerate(range(0, len(texts), LOG_TEXT_CHUNK), 1):
        chunk = texts[start:start + LOG_TEXT_CHUNK]
        logger.info(
            "normalize.request_texts",
            f"归一化请求 text[第{batch_no}片/第{part_no}段] "
            f"片内下标 {start}-{start + len(chunk) - 1}: " + " | ".join(chunk),
            batch=batch_no, part=part_no, offset=start,
            count=len(chunk), texts=chunk,
            baseline=(texts[0] if batch_no == 1 and start == 0 else ""))


def normalize_with_warmup(excel_text, candidates, *, base_url=None, session=None,
                          timeout=DEFAULT_TIMEOUT, logger=None) -> NormalizedProduct:
    """第 0 条 = Excel 基准（唯一使用）；其后 = 页面采集文本（仅预热缓存，结果不看）。

    - 分片前按完整文本去重：与基准相同、或采集行之间相同的文本只发一次，
      保持原有顺序，避免重复调 8005 / 重复写缓存；
    - 第一片固定 ``[基准] + 最多 199 条采集文本``，保证基准永远是 index=0；
    - 剩余采集文本按 200 分片，发完即弃，任何失败都吞掉（预热不能拖挂建品）；
    - 第一片整体失败或第 0 条异常时降级为单条 normalize_text，保证主流程可用。
    """
    source = clean(excel_text)
    if not source:
        raise NormalizeError("TEXT_EMPTY", "归一化文本为空")
    # 采集行可能与表格那条拼出完全相同的完整文本；同一批里发两次会重复调
    # 8005、重复写缓存。分片前统一去重，基准先入 seen，采集行之间也去重。
    seen = {source}
    warmups, duplicate_count = [], 0
    for row in candidates or []:
        text = build_candidate_text(row)
        if not text:
            continue
        if text in seen:
            duplicate_count += 1
            continue
        seen.add(text)
        warmups.append(text)
    first_batch = [source] + warmups[:BATCH_LIMIT - 1]
    rest = warmups[BATCH_LIMIT - 1:]

    base = (base_url or os.getenv(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
    url = base + NORMALIZE_PATH
    client = session or requests
    if logger:
        _log_request_texts(logger, 1, first_batch)
    try:
        response = client.post(url, json={"text": first_batch}, timeout=timeout)
        status = getattr(response, "status_code", 0)
        payload = _payload(response) if status == 200 else {}
    except Exception:                                  # noqa: BLE001
        status, payload = 0, {}
    try:
        target = _first_result(payload, source) if status == 200 else None
    except NormalizeError as exc:
        try:
            target = normalize_text(source, base_url=base_url, session=session,
                                    timeout=timeout)
        except NormalizeError:
            raise exc
    if target is None:
        target = normalize_text(source, base_url=base_url, session=session,
                                timeout=timeout)

    for batch_no, start in enumerate(range(0, len(rest), BATCH_LIMIT), 2):
        chunk = rest[start:start + BATCH_LIMIT]
        if logger:
            _log_request_texts(logger, batch_no, chunk)
        try:
            client.post(url, json={"text": chunk}, timeout=timeout)
        except Exception:                              # noqa: BLE001
            pass                                       # 预热失败不影响建品
    if logger:
        logger.info("normalize.warmup",
                    f"基准归一化完成，顺带预热 {len(warmups)} 条采集文本"
                    f"（去重跳过 {duplicate_count} 条）",
                    warmupCount=len(warmups), duplicateCount=duplicate_count,
                    spec=target.spec, cacheHit=target.cache_hit,
                    baselineText=source)
        if target.cache_hit and _looks_dirty(target.spec):
            logger.warning("normalize.dirty_cache",
                           f"命中缓存的规格疑似脏数据: {target.spec}",
                           spec=target.spec)
    return target
