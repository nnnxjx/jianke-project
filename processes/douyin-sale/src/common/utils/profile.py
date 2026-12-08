"""Explicit legacy directory reuse; platform-managed profiles use the SDK.

The original helper is absent from the source baseline, so its path algorithm
cannot be reconstructed reliably. Never silently create a replacement login dir.
"""
import os
from pathlib import Path


def shop_profile_dir(shop_name):
    value = str(shop_name or '').strip()
    explicit = os.getenv('DOUYIN_PROFILE_DIR', '').strip()
    if explicit:
        path=Path(os.path.expandvars(explicit)).expanduser().resolve()
        if not path.is_dir():
            raise RuntimeError('PROFILE_DIRECTORY_NOT_FOUND：请指定已核验的抖音浏览器目录')
        return str(path)
    if value:
        raise RuntimeError('PROFILE_LEGACY_MAPPING_REQUIRED：请设置DOUYIN_PROFILE_DIR复用已有目录，或使用平台共享Profile')
    return None
