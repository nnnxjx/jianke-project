import base64
import os

import requests


PRODUCT_DETAIL_URL = "http://service-gateway.internal.jianke.com/products/"
PRODUCT_DATA_URL = "https://acgi.jianke.com/details/api/app/mainData/"


def getProduct(product_id):
    try:
        response = requests.get(PRODUCT_DATA_URL + str(product_id), timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return None


def get_product_tag(product_id):
    try:
        username = os.getenv("BANNED_CHANNEL_USERNAME", "")
        password = os.getenv("BANNED_CHANNEL_PASSWORD", "")
        if not username or not password:
            return ""
        credential = base64.b64encode(f"{username}:{password}".encode()).decode()
        response = requests.get(
            PRODUCT_DETAIL_URL + str(product_id),
            headers={"Authorization": f"Basic {credential}"},
            timeout=10,
        )
        response.raise_for_status()
        tag = (response.json() or {}).get("productTag")
        return str(tag).strip() if tag else ""
    except Exception:
        return ""
