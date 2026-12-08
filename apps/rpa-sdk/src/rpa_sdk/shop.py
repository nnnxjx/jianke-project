"""Lease-scoped current shop identity and login account access."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path

from . import profiles


class ShopAccountError(RuntimeError):
    """A stable error for missing or invalid current-shop login context."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ShopAccount:
    origin_type: str
    shop_name: str
    platform: str
    login_method: str
    login_account: str = field(default='', repr=False)
    password: str = field(default='', repr=False)
    login_phone: str = field(default='', repr=False)
    otp_channel_id: str | None = field(default=None, repr=False)


def current_account(*, required: bool = True) -> ShopAccount | None:
    """Read the current managed shop's lease-scoped login data once.

    The Agent places credentials in an ephemeral file only for a valid shop
    execution lease. This function consumes and deletes that file immediately.
    Callers must keep the returned password in memory and never log/serialize it.
    """
    spec = profiles.managed()
    if spec is None:
        if required:
            raise ShopAccountError('SHOP_CONTEXT_REQUIRED')
        return None
    try:
        identity = profiles._identity(spec)
        origin = identity['originType']
        source = os.getenv('RPA_SHOP_LOGIN_FILE')
        if not source:
            if required:
                raise ShopAccountError('SHOP_LOGIN_CONTEXT_REQUIRED')
            return None
        path = Path(source)
        try:
            context = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(context, dict) or context.get('originType') != origin:
                raise ValueError()
            if context.get('configured') is False:
                if required:
                    raise ShopAccountError('SHOP_ACCOUNT_NOT_CONFIGURED')
                return None
            if context.get('configured') is not True:
                raise ValueError()
            method = context.get('loginMethod')
            if method not in ('MANUAL', 'PASSWORD', 'SMS'):
                raise ValueError()
            account = context.get('loginAccount', '')
            password = context.get('password', '')
            phone = context.get('loginPhone', '')
            channel = context.get('otpChannelId')
            if not all(isinstance(value, str) for value in (account, password, phone)):
                raise ValueError()
            if channel is not None and not isinstance(channel, str):
                raise ValueError()
            if method == 'PASSWORD' and (not account.strip() or not password):
                raise ValueError()
            return ShopAccount(
                origin_type=origin,
                shop_name=str(spec.get('shopName') or ''),
                platform=str(spec.get('platform') or ''),
                login_method=method,
                login_account=account,
                password=password,
                login_phone=phone,
                otp_channel_id=channel,
            )
        except ShopAccountError:
            raise
        except (OSError, ValueError, UnicodeError, TypeError):
            raise ShopAccountError('SHOP_LOGIN_CONTEXT_INVALID') from None
        finally:
            path.unlink(missing_ok=True)
    except profiles.ProfileError as error:
        raise ShopAccountError(error.code) from None
