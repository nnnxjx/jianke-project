# -*- coding: utf-8 -*-
"""京东多店铺的缓存目录与账号解析（与快手 kuaishou_sale/shops.py 对齐）。

平台任务参数只传店铺名称，登录手机号从本地 ``shops.json`` 读取或由参数覆盖。
每个店铺一份独立 Chromium profile，放在系统默认目录下的独立文件夹里：

    %LOCALAPPDATA%\\RpaJd\\profiles\\jd_<手机号>_<店铺名 md5 前 8 位>

目录名全 ASCII，中文店铺名只保留在 ``profiles.json`` 索引和日志里。
同名店铺 + 同手机号复用同一份缓存；缓存失效才重新登录。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PROFILE_ROOT_NAME = "RpaJd"
DEFAULT_SHOP_CONFIG_NAME = "shops.json"

PROCESS_ROOT = Path(__file__).resolve().parents[2]


class ShopConfigError(RuntimeError):
    """店铺配置/缓存目录问题：带稳定错误码。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ShopProfile:
    """一次执行对应的店铺会话。"""

    shop_name: str
    phone: str
    profile_dir: str

    @property
    def phone_masked(self) -> str:
        return mask_phone(self.phone)


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) < 7:
        return digits
    return f"{digits[:3]}****{digits[-4:]}"


def profile_root() -> str:
    """缓存根目录：默认系统默认目录下的独立文件夹，可用环境变量覆盖。"""
    override = (os.getenv("RPA_JD_PROFILE_ROOT") or "").strip()
    if override:
        return os.path.abspath(os.path.expandvars(override))
    local_appdata = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(local_appdata, DEFAULT_PROFILE_ROOT_NAME, "profiles")


def shop_dir_key(shop_name: str) -> str:
    """店铺名 → 目录用的 8 位哈希（纯 ASCII，避免中文路径）。"""
    text = str(shop_name or "").strip()
    if not text:
        return "default"
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


def safe_dir_name(shop_name: str, phone: str = "") -> str:
    """手机号 + 店铺哈希 → 目录名，例如 ``jd_13800138000_1f3c9a7b``。"""
    digits = re.sub(r"[^\d]", "", str(phone or ""))
    phone_part = digits if digits else "nophone"
    return f"jd_{phone_part}_{shop_dir_key(shop_name)}"


def shop_profile_dir(
    shop_name: str, phone: str = "", *, root: str | None = None, override: str = ""
) -> str:
    name = (override or "").strip() or safe_dir_name(shop_name, phone)
    return os.path.join(root or profile_root(), name)


def load_shop_config(path: str | None = None) -> dict:
    """读取店铺配置；文件不存在时返回空配置（退化成单账号模式）。"""
    candidate = path or (os.getenv("JD_SHOPS_FILE") or "").strip() or str(
        PROCESS_ROOT / DEFAULT_SHOP_CONFIG_NAME
    )
    if not candidate or not os.path.isfile(candidate):
        return {"shops": {}, "default": None, "source": None}
    try:
        with open(candidate, "r", encoding="utf-8-sig") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ShopConfigError("SHOP_CONFIG_INVALID", f"店铺配置读取失败：{exc}") from exc
    if not isinstance(payload, dict):
        raise ShopConfigError("SHOP_CONFIG_INVALID", "店铺配置根节点必须是对象")
    shops = payload.get("shops") or {}
    if not isinstance(shops, dict):
        raise ShopConfigError("SHOP_CONFIG_INVALID", "shops 必须是对象")
    default = payload.get("default")
    if default is not None and not isinstance(default, dict):
        raise ShopConfigError("SHOP_CONFIG_INVALID", "default 必须是对象")
    return {"shops": shops, "default": default, "source": candidate}


def _entry_to_profile(
    shop_name: str, entry: dict, *, root: str | None, phone_override: str = "", login_account: str = ""
) -> ShopProfile:
    # 平台参数传入的手机号优先；shops.json 只在没传时兜底
    phone = str(phone_override or entry.get("phone") or "").strip()
    phone = re.sub(r"[\s\-]", "", phone)
    if phone and not re.fullmatch(r"\+?\d{6,15}", phone):
        raise ShopConfigError(
            "SHOP_CONFIG_INVALID", f"店铺 {shop_name or 'default'} 的手机号格式不正确"
        )
    override = str(entry.get("profile") or "").strip()
    if not override and not shop_name and not phone and login_account:
        account_key = hashlib.sha256(login_account.encode("utf-8")).hexdigest()[:24]
        override = f"jd_account_{account_key}"
    return ShopProfile(
        shop_name=shop_name,
        phone=phone,
        profile_dir=shop_profile_dir(
            shop_name,
            phone,
            root=root,
            override=override,
        ),
    )


def resolve_shop(
    shop_name: str,
    config: dict,
    *,
    phone: str = "",
    phone_fallback: str = "",
    login_account: str = "",
    root: str | None = None,
) -> ShopProfile:
    """平台参数（店铺名 + 手机号）→ 本次会话（手机号 + 缓存目录）。

    手机号优先级：平台参数 > shops.json 条目 > 环境变量兜底。
    - 有配置表但店铺不在表里：报 SHOP_NOT_CONFIGURED，绝不回退到默认账号；
    - 没有配置表：退化成单账号模式，缓存目录用 jd_<手机号>_default。
    """
    name = (shop_name or "").strip()
    shops = config.get("shops") or {}
    if shops:
        if not name:
            default_entry = config.get("default")
            if not default_entry:
                raise ShopConfigError(
                    "SHOP_REQUIRED", "未传 shopName，且配置里没有 default 店铺，无法确定要登哪个店"
                )
            return _entry_to_profile("", default_entry, root=root, phone_override=phone, login_account=login_account)
        entry = shops.get(name)
        if entry is None:
            raise ShopConfigError(
                "SHOP_NOT_CONFIGURED",
                f"店铺「{name}」未在 shops.json 中配置账号，请先补充手机号后再执行",
            )
        if not isinstance(entry, dict):
            raise ShopConfigError("SHOP_CONFIG_INVALID", f"店铺「{name}」配置必须是对象")
        return _entry_to_profile(name, entry, root=root, phone_override=phone)

    entry = {"phone": phone_fallback}
    return _entry_to_profile(name, entry, root=root, phone_override=phone, login_account=login_account)


def prepare_profile_dir(profile: ShopProfile) -> str:
    """确保缓存目录存在，并把 目录↔店铺 的索引写进 profiles.json。"""
    os.makedirs(profile.profile_dir, exist_ok=True)
    _update_index(profile)
    return profile.profile_dir


def _update_index(profile: ShopProfile) -> None:
    root = os.path.dirname(profile.profile_dir)
    index_path = os.path.join(root, "profiles.json")
    try:
        index = {}
        if os.path.isfile(index_path):
            with open(index_path, "r", encoding="utf-8-sig") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                index = loaded
        index[os.path.basename(profile.profile_dir)] = {
            "shopName": profile.shop_name,
            "phoneMasked": profile.phone_masked,
            "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with open(index_path, "w", encoding="utf-8") as handle:
            json.dump(index, handle, ensure_ascii=False, indent=2)
    except (OSError, ValueError):
        # 索引只用于排查，写失败不影响主流程
        return


@contextlib.contextmanager
def profile_lock(profile_dir: str):
    """同一个缓存目录不能被两个浏览器同时占用。"""
    lock_path = f"{profile_dir}.lock"
    os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
    handle = open(lock_path, "a+b")
    try:
        try:
            _lock_file(handle)
        except OSError as exc:
            raise ShopConfigError(
                "PROFILE_BUSY", f"缓存目录已被其它进程占用：{os.path.basename(profile_dir)}"
            ) from exc
        try:
            yield lock_path
        finally:
            _unlock_file(handle)
    finally:
        handle.close()


def _lock_file(handle) -> None:
    if sys.platform.startswith("win"):
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_file(handle) -> None:
    try:
        if sys.platform.startswith("win"):
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
