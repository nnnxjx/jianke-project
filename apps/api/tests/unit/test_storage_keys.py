from app.rpa_platform.storage import CosObjectKeyBuilder, _cos_endpoint_config


def test_cos_prefixes_scope_artifacts_and_execution_files():
    builder = CosObjectKeyBuilder("rpa/artifacts/", "rpa/executions/")
    assert builder.artifact_key(process_id="p1", version="1.0.0", sha256="a" * 64) == "rpa/artifacts/p1/1.0.0/" + "a" * 64 + "/package.zip"
    assert builder.execution_key(execution_id="e1", artifact_type="SCREENSHOT", filename="1.png") == "rpa/executions/e1/SCREENSHOT/1.png"


def test_prefix_slashes_are_normalized():
    builder = CosObjectKeyBuilder("/artifacts", "/executions/")
    assert builder.artifact_key(process_id="p", version="v", sha256="h") == "artifacts/p/v/h/package.zip"


def test_desktop_agent_packages_share_artifact_prefix_in_separate_release_tree():
    builder = CosObjectKeyBuilder("rpa/artifacts/", "rpa/executions/")
    assert builder.desktop_agent_prefix() == "rpa/artifacts/desktop-agent/"
    assert builder.desktop_agent_package_key(version="0.2.0", sha256="a" * 64, filename="RPA Agent.exe") == "rpa/artifacts/desktop-agent/0.2.0/" + "a" * 64 + "/RPA Agent.exe"
    assert builder.desktop_agent_latest_key() == "rpa/artifacts/desktop-agent/latest.json"


def test_android_otp_packages_share_artifact_prefix_in_separate_release_tree():
    builder = CosObjectKeyBuilder("rpa/artifacts/", "rpa/executions/")
    assert builder.android_otp_prefix() == "rpa/artifacts/android-otp/"
    assert builder.android_otp_package_key(version="0.3.1", sha256="b" * 64, filename="jk-message.apk") == "rpa/artifacts/android-otp/0.3.1/" + "b" * 64 + "/jk-message.apk"
    assert builder.android_otp_latest_key() == "rpa/artifacts/android-otp/latest.json"


def test_cos_endpoint_url_is_split_for_qcloud_sdk():
    assert _cos_endpoint_config("https://cos.ap-guangzhou.myqcloud.com/", "rpa-platform-test-123") == {
        "Endpoint": "cos.ap-guangzhou.myqcloud.com",
        "Scheme": "https",
    }


def test_bucket_domain_is_not_prefixed_with_bucket_again():
    assert _cos_endpoint_config(
        "https://rpa-platform-test-123.cos.ap-guangzhou.myqcloud.com",
        "rpa-platform-test-123",
    ) == {
        "Domain": "rpa-platform-test-123.cos.ap-guangzhou.myqcloud.com",
        "Scheme": "https",
    }


def test_custom_cos_cname_is_passed_to_sdk_as_domain():
    assert _cos_endpoint_config("https://apk-download.example.com", "rpa-platform-test-123") == {
        "Domain": "apk-download.example.com",
        "Scheme": "https",
    }


