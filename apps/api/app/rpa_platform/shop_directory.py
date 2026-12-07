"""Read-only upstream shop catalogue; no local shop master or credential output."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import httpx

from app.config import Settings


class ShopDirectoryError(RuntimeError):
    pass


class ShopDirectoryClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = Lock()
        self._items: list[dict] | None = None
        self._deadline = 0.0
        self._fetched_at = ""
        self._expires_at = ""

    def list_shops(self, *, platform: str = "", keyword: str = "") -> dict:
        self._check_config()
        with self._lock:
            if self._items is None or monotonic() >= self._deadline:
                try:
                    with httpx.Client(timeout=self.settings.shop_directory_timeout_seconds,
                                      follow_redirects=False, trust_env=False) as client:
                        response = client.get(
                            self.settings.shop_directory_url,
                            auth=(self.settings.shop_directory_username, self.settings.shop_directory_password),
                        )
                        response.raise_for_status()
                        items = self._parse(response.json())
                except (httpx.HTTPError, ValueError, TypeError, KeyError):
                    raise ShopDirectoryError("SHOP_DIRECTORY_UNAVAILABLE") from None
                now = datetime.now(timezone.utc)
                ttl = self.settings.shop_directory_cache_ttl_seconds
                self._items = items
                self._deadline = monotonic() + ttl
                self._fetched_at = now.isoformat().replace("+00:00", "Z")
                self._expires_at = (now + timedelta(seconds=ttl)).isoformat().replace("+00:00", "Z")
            query = keyword.strip().casefold()
            rows = [dict(item) for item in self._items
                    if (not platform or item["platform"] == platform)
                    and (not query or query in item["originType"].casefold() or query in item["shopName"].casefold())]
            return {"items": rows, "fetchedAt": self._fetched_at, "expiresAt": self._expires_at}

    def _check_config(self) -> None:
        s = self.settings
        try:
            url = urlsplit(s.shop_directory_url)
            valid = (s.shop_directory_enabled and url.scheme in {"http", "https"} and url.hostname
                     and not url.username and not url.password and not url.fragment
                     and s.shop_directory_username and s.shop_directory_password
                     and math.isfinite(s.shop_directory_timeout_seconds) and s.shop_directory_timeout_seconds > 0
                     and math.isfinite(s.shop_directory_cache_ttl_seconds) and s.shop_directory_cache_ttl_seconds > 0)
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ShopDirectoryError("SHOP_DIRECTORY_NOT_CONFIGURED")

    @staticmethod
    def _parse(payload: object) -> list[dict]:
        if not isinstance(payload, dict) or payload.get("success") is not True or not isinstance(payload.get("data"), list):
            raise ValueError("invalid shop catalogue")

        def string(value: object, limit: int, required: bool = True) -> str:
            if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
                raise ValueError("invalid shop field")
            return value.strip()

        result = []
        seen = set()
        for group in payload["data"]:
            if not isinstance(group, dict) or not isinstance(group.get("items"), list):
                raise ValueError("invalid platform group")
            platform = string(group.get("platform"), 32)
            platform_name = string(group.get("platformName"), 128)
            for item in group["items"]:
                if not isinstance(item, dict):
                    raise ValueError("invalid shop item")
                origin = string(item.get("originType"), 128)
                if origin in seen:
                    raise ValueError("duplicate originType")
                seen.add(origin)
                result.append({"originType": origin, "shopName": string(item.get("shopName"), 256),
                               "channelCode": string(item.get("channelCode", ""), 128, False),
                               "platform": platform, "platformName": platform_name})
        return sorted(result, key=lambda row: (row["platform"], row["originType"]))


def register_shop_directory_routes(app, directory: ShopDirectoryClient) -> None:
    from fastapi import Query
    from fastapi.responses import JSONResponse

    app.state.shop_directory = directory

    @app.exception_handler(ShopDirectoryError)
    async def directory_unavailable(request, error):
        return JSONResponse(status_code=503, content={"code": str(error)})

    @app.get("/api/v1/shops")
    def list_shops(platform: str = Query(default="", max_length=32), keyword: str = Query(default="", max_length=256)):
        try:
            return directory.list_shops(platform=platform, keyword=keyword)
        except ShopDirectoryError as error:
            return JSONResponse(status_code=503, content={"code": str(error)})
