import math
import re
from dataclasses import dataclass

import requests


_BRAND_PATTERN = re.compile(r"\(([^()]*)\)|（([^（）]*)）")
NORMALIZE_API_URL = "http://drug-api.internal.jianke.com/api/normalize"


class NormalizationError(Exception):
    pass


@dataclass(frozen=True)
class NormalizedProduct:
    brand: str
    common_name: str
    spec: str


def _clean_value(value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""

    cleaned = str(value).strip()
    return "" if cleaned.lower() == "nan" else cleaned


def _normalize_spec_for_search(value):
    cleaned = re.sub(r"\s+", "", _clean_value(value)).casefold()
    return cleaned.translate(str.maketrans({"×": "*", "x": "*"}))


def build_fallback_query(product_name, specification):
    cleaned_name = _clean_value(product_name)
    cleaned_spec = _clean_value(specification)
    normalized_name = _normalize_spec_for_search(cleaned_name)
    normalized_spec = _normalize_spec_for_search(cleaned_spec)

    if normalized_spec and normalized_spec in normalized_name:
        cleaned_spec = ""
    return " ".join(filter(None, (cleaned_name, cleaned_spec)))


def extract_brand(value):
    brands = []
    for match in _BRAND_PATTERN.finditer(_clean_value(value)):
        brand = _clean_value(match.group(1) if match.group(1) is not None else match.group(2))
        if brand:
            brands.append(brand)
    return brands[-1] if brands else ""


def parse_normalized_product(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise NormalizationError("normalization response must contain a data object")

    data = payload["data"]
    fields = (data.get("trade_name"), data.get("common_name"), data.get("spec"))
    if not all(isinstance(value, str) for value in fields):
        raise NormalizationError("normalization product fields must be strings")

    product = NormalizedProduct(
        brand=extract_brand(data.get("trade_name")),
        common_name=_clean_value(data.get("common_name")),
        spec=_clean_value(data.get("spec")),
    )
    if not all((product.brand, product.common_name, product.spec)):
        raise NormalizationError("normalization response contains incomplete product data")
    return product


def is_strict_match(source, candidate):
    if not isinstance(source, NormalizedProduct) or not isinstance(candidate, NormalizedProduct):
        return False
    values = (
        source.brand,
        source.common_name,
        source.spec,
        candidate.brand,
        candidate.common_name,
        candidate.spec,
    )
    if not all(_clean_value(value) for value in values):
        return False
    return source == candidate


def normalize_title(text, post=requests.post, timeout=10):
    try:
        response = post(
            NORMALIZE_API_URL,
            headers={"Content-Type": "application/json"},
            json={"text": text},
            timeout=timeout,
        )
        response.raise_for_status()
        return parse_normalized_product(response.json())
    except NormalizationError:
        raise
    except Exception as exc:
        raise NormalizationError(str(exc)) from exc
