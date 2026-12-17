"""快手店铺会话和本地缓存管理。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field

DEFAULT_PROFILE_ROOT_NAME = "RpaKuaishou"
DEFAULT_SHOP_CONFIG_NAME = "shops.json"
BACKUP_KEEP_DAYS = int(os.getenv("KS_PROFILE_BACKUP_DAYS", "7"))
VALID_ROLES = ("staff", "owner")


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
    phone: str = field(repr=False)
    role: str
    profile_dir: str
    channel_id: str = ""
    manual_sms: bool = False

    @property
    def phone_masked(self) -> str:
        return mask_phone(self.phone)


def sms_profile(inputs: dict, spec: dict | None) -> ShopProfile:
    """共享模式完全由租约决定身份，本地模式按手机号和店铺隔离缓存。"""
    manual_sms = False
    if spec is not None:
        from rpa_sdk import profiles
        from rpa_sdk.shop import ShopAccountError, current_account

        name = str(spec.get("shopName") or "").strip()
        if not name or spec.get("platform") != "ks":
            raise ShopConfigError("SHOP_IDENTITY_INVALID", "缺少快手店铺名称或平台不匹配")
        try:
            credentials = current_account(required=False)
        except ShopAccountError as exc:
            raise ShopConfigError(exc.code, "无法读取当前店铺的登录配置") from None
        phone = channel = ""
        if credentials and credentials.login_method == "SMS":
            phone = credentials.login_phone
            channel = credentials.otp_channel_id or ""
        elif credentials and credentials.login_method == "PASSWORD":
            manual_sms = True
            candidate = credentials.login_account.strip()
            if re.fullmatch(r"(?:\+?86)?1[0-9]{10}", candidate):
                phone = candidate
        directory = str(profiles.describe(spec).path)
    else:
        name = str(inputs.get("shopName") or os.getenv("KS_SHOP_NAME", "")).strip()
        phone = inputs.get("loginPhone") or inputs.get("phone") or os.getenv("KS_LOGIN_PHONE", "")
        channel = inputs.get("otpChannelId") or os.getenv("KS_OTP_CHANNEL_ID", "")
    phone = re.sub(r"^\+?86", "", str(phone).strip())
    if spec is None:
        digest = hashlib.sha256(phone.encode()).hexdigest()[:16]
        directory = os.path.join(profile_root(), f"ks_sms_{digest}_{shop_dir_key(name)}")
    return ShopProfile(shop_name=name, phone=phone, role="staff", profile_dir=directory,
                       channel_id=str(channel).strip(), manual_sms=manual_sms)


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) < 7:
        return digits
    return f"{digits[:3]}****{digits[-4:]}"


def profile_root() -> str:
    """缓存根目录：默认系统默认目录下的独立文件夹，可用环境变量覆盖。"""
    override = (os.getenv("RPA_KS_PROFILE_ROOT") or "").strip()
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
    """手机号 + 店铺哈希 → 目录名，例如 ``ks_13800138000_1f3c9a7b``。

    缓存按「手机号 + 店铺」命中：同一个店换子账号、或同一个账号换店，都会落到
    不同目录，避免串号。目录名只用 ASCII，中文店铺名只保留在 profiles.json 索引
    和日志里，避免中文路径带来的编码问题。
    """
    digits = re.sub(r"\D", "", str(phone or ""))
    phone_part = digits if digits else "nophone"
    return f"ks_{phone_part}_{shop_dir_key(shop_name)}"


def shop_profile_dir(
    shop_name: str, phone: str = "", *, root: str | None = None, override: str = ""
) -> str:
    name = (override or "").strip() or safe_dir_name(shop_name, phone)
    return os.path.join(root or profile_root(), name)


def load_shop_config(path: str | None = None) -> dict:
    """读取店铺配置；文件不存在时返回空配置（退化成单账号模式）。"""
    candidate = path or (os.getenv("KS_SHOPS_FILE") or "").strip() or None
    if not candidate:
        return {"shops": {}, "default": None, "source": None}
    if not os.path.isfile(candidate):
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
    shop_name: str, entry: dict, *, root: str | None, phone_override: str = ""
) -> ShopProfile:
    # 平台参数传入的手机号优先；shops.json 只在没传时兜底
    phone = str(phone_override or entry.get("phone") or "").strip()
    role = str(entry.get("role") or "staff").strip().lower()
    if role not in VALID_ROLES:
        raise ShopConfigError(
            "SHOP_CONFIG_INVALID", f"店铺 {shop_name or 'default'} 的 role 只能是 staff/owner"
        )
    if phone and not re.fullmatch(r"(\+?\d{6,15})", re.sub(r"[\s\-]", "", phone)):
        raise ShopConfigError(
            "SHOP_CONFIG_INVALID", f"店铺 {shop_name or 'default'} 的手机号格式不正确"
        )
    return ShopProfile(
        shop_name=shop_name,
        phone=re.sub(r"[\s\-]", "", phone),
        role=role,
        profile_dir=shop_profile_dir(
            shop_name,
            re.sub(r"[\s\-]", "", phone),
            root=root,
            override=str(entry.get("profile") or ""),
        ),
    )


def resolve_shop(
    shop_name: str,
    config: dict,
    *,
    phone: str = "",
    phone_fallback: str = "",
    role_fallback: str = "staff",
    root: str | None = None,
) -> ShopProfile:
    """平台参数（店铺名 + 手机号）→ 本次会话（手机号 + 缓存目录）。

    手机号优先级：平台参数 > shops.json 条目 > 环境变量兜底。
    - 有配置表但店铺不在表里：报 SHOP_NOT_CONFIGURED，绝不回退到默认账号；
    - 没有配置表：退化成单账号模式，缓存目录用 ks_<手机号>_default。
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
            return _entry_to_profile("", default_entry, root=root, phone_override=phone)
        entry = shops.get(name)
        if entry is None:
            raise ShopConfigError(
                "SHOP_NOT_CONFIGURED",
                f"店铺「{name}」未在 shops.json 中配置账号，请先补充手机号后再执行",
            )
        if not isinstance(entry, dict):
            raise ShopConfigError("SHOP_CONFIG_INVALID", f"店铺「{name}」配置必须是对象")
        return _entry_to_profile(name, entry, root=root, phone_override=phone)

    entry = {"phone": phone_fallback, "role": role_fallback}
    return _entry_to_profile(name, entry, root=root, phone_override=phone)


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


def backup_profile_dir(profile_dir: str) -> str:
    """缓存损坏时先备份再重建，不直接删。"""
    stamp = time.strftime("%Y%m%d%H%M%S")
    backup = f"{profile_dir}.bak-{stamp}"
    try:
        if os.path.isdir(profile_dir):
            os.rename(profile_dir, backup)
    except OSError as exc:
        raise ShopConfigError(
            "SHOP_CACHE_BROKEN", f"缓存目录无法重建（可能被占用）：{exc}"
        ) from exc
    os.makedirs(profile_dir, exist_ok=True)
    return backup


def cleanup_backups(root: str | None = None) -> int:
    """清理过期的 .bak-* 备份目录。"""
    target = root or profile_root()
    if not os.path.isdir(target):
        return 0
    deadline = time.time() - BACKUP_KEEP_DAYS * 86400
    removed = 0
    try:
        entries = os.listdir(target)
    except OSError:
        return 0
    for name in entries:
        if ".bak-" not in name:
            continue
        path = os.path.join(target, name)
        try:
            if os.path.isdir(path) and os.path.getmtime(path) < deadline:
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed
