"""店铺配置、缓存目录与锁的纯逻辑测试。"""

import json
import os
import time
from pathlib import Path

import pytest

from kuaishou_sale import shops


def test_safe_dir_name_is_ascii_phone_plus_hash():
    name = shops.safe_dir_name("健客方舟大药房旗舰店", "13800138000")
    assert name == "ks_13800138000_353c24a2"
    assert name.isascii()
    assert shops.safe_dir_name("", "13800138000") == "ks_13800138000_default"
    assert shops.safe_dir_name("店铺", "+86 138-0013-8000") == (
        "ks_8613800138000_" + shops.shop_dir_key("店铺")
    )


def test_shop_dir_key_is_stable_and_distinct():
    assert shops.shop_dir_key("A店") == shops.shop_dir_key(" A店 ")
    assert shops.shop_dir_key("A店") != shops.shop_dir_key("B店")
    assert len(shops.shop_dir_key("A店")) == 8
    assert shops.shop_dir_key("") == "default"


def test_safe_dir_name_falls_back_to_hash_for_long_names():
    name = "店" * 60
    assert shops.safe_dir_name(name, "13800000000") == (
        "ks_13800000000_" + shops.shop_dir_key(name)
    )


def test_profile_root_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("RPA_KS_PROFILE_ROOT", str(tmp_path / "profiles"))
    assert shops.profile_root() == str(tmp_path / "profiles")


def test_profile_root_defaults_under_local_appdata(monkeypatch):
    monkeypatch.delenv("RPA_KS_PROFILE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\tester\AppData\Local")
    assert shops.profile_root().endswith(os.path.join("RpaKuaishou", "profiles"))


def _config(shop_entries, default=None):
    return {"shops": shop_entries, "default": default, "source": "test"}


def test_resolve_shop_uses_configured_phone(tmp_path):
    config = _config({"健客方舟大药房旗舰店": {"phone": "138 0013 8000", "role": "staff"}})
    profile = shops.resolve_shop("健客方舟大药房旗舰店", config, root=str(tmp_path))
    assert profile.phone == "13800138000"
    assert profile.role == "staff"
    assert profile.profile_dir == str(tmp_path / "ks_13800138000_353c24a2")
    assert profile.phone_masked == "138****8000"


def test_resolve_shop_rejects_unconfigured_shop(tmp_path):
    config = _config({"A店": {"phone": "18600000000"}})
    with pytest.raises(shops.ShopConfigError) as info:
        shops.resolve_shop("B店", config, root=str(tmp_path))
    assert info.value.code == "SHOP_NOT_CONFIGURED"


def test_resolve_shop_requires_shop_name_when_config_exists(tmp_path):
    config = _config({"A店": {"phone": "18600000000"}})
    with pytest.raises(shops.ShopConfigError) as info:
        shops.resolve_shop("", config, root=str(tmp_path))
    assert info.value.code == "SHOP_REQUIRED"


def test_resolve_shop_uses_default_entry(tmp_path):
    config = _config({"A店": {"phone": "18600000000"}}, default={"phone": "13900000000"})
    profile = shops.resolve_shop("", config, root=str(tmp_path))
    assert profile.phone == "13900000000"
    assert profile.profile_dir == str(tmp_path / "ks_13900000000_default")


def test_resolve_shop_without_config_falls_back_to_env_phone(tmp_path):
    profile = shops.resolve_shop("任意店", _config({}), phone_fallback="18600000000", root=str(tmp_path))
    assert profile.phone == "18600000000"
    assert profile.role == "staff"


def test_resolve_shop_rejects_bad_role(tmp_path):
    config = _config({"A店": {"phone": "18600000000", "role": "boss"}})
    with pytest.raises(shops.ShopConfigError) as info:
        shops.resolve_shop("A店", config, root=str(tmp_path))
    assert info.value.code == "SHOP_CONFIG_INVALID"


def test_load_shop_config_reads_file(tmp_path):
    path = tmp_path / "shops.json"
    path.write_text(json.dumps({"shops": {"A店": {"phone": "18600000000"}}}), encoding="utf-8")
    config = shops.load_shop_config(str(path))
    assert config["shops"]["A店"]["phone"] == "18600000000"
    assert config["source"] == str(path)


def test_load_shop_config_missing_file_returns_empty(tmp_path):
    config = shops.load_shop_config(str(tmp_path / "none.json"))
    assert config["shops"] == {}
    assert config["source"] is None


def test_prepare_profile_dir_creates_index(tmp_path):
    profile = shops.resolve_shop("A店", _config({"A店": {"phone": "18600000000"}}), root=str(tmp_path))
    shops.prepare_profile_dir(profile)
    assert Path(profile.profile_dir).is_dir()
    index = json.loads((tmp_path / "profiles.json").read_text(encoding="utf-8"))
    assert index[shops.safe_dir_name("A店", "18600000000")]["shopName"] == "A店"


def test_profile_lock_blocks_second_holder(tmp_path):
    profile_dir = tmp_path / "ks_A店"
    profile_dir.mkdir()
    with shops.profile_lock(str(profile_dir)):
        with pytest.raises(shops.ShopConfigError) as info:
            with shops.profile_lock(str(profile_dir)):
                pass
    assert info.value.code == "PROFILE_BUSY"


def test_cleanup_backups_removes_old_dirs(tmp_path, monkeypatch):
    old = tmp_path / "ks_A店.bak-20200101000000"
    old.mkdir()
    old_ts = time.time() - 30 * 86400
    os.utime(old, (old_ts, old_ts))
    fresh = tmp_path / "ks_A店.bak-29990101000000"
    fresh.mkdir()
    removed = shops.cleanup_backups(str(tmp_path))
    assert removed == 1
    assert not old.exists()
    assert fresh.exists()


def test_platform_phone_overrides_shop_config(tmp_path):
    config = _config({"A店": {"phone": "18600000000", "role": "staff"}})
    profile = shops.resolve_shop("A店", config, phone="13911112222", root=str(tmp_path))
    assert profile.phone == "13911112222"
    assert profile.profile_dir == str(tmp_path / ("ks_13911112222_" + shops.shop_dir_key("A店")))


def test_same_shop_different_phone_uses_separate_cache(tmp_path):
    config = _config({
        "A店": {"phone": "18600000000"},
    })
    first = shops.resolve_shop("A店", config, phone="18600000000", root=str(tmp_path))
    second = shops.resolve_shop("A店", config, phone="13911112222", root=str(tmp_path))
    assert first.profile_dir != second.profile_dir


def test_profile_override_wins(tmp_path):
    config = _config({"A店": {"phone": "18600000000", "profile": "ks_jkfz"}})
    profile = shops.resolve_shop("A店", config, root=str(tmp_path))
    assert profile.profile_dir == str(tmp_path / "ks_jkfz")
