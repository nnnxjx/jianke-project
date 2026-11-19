import hashlib
import importlib.util
import json
from pathlib import Path

from app.rpa_platform.storage import CosObjectKeyBuilder, ObjectStorage
from test_rpa_api import make_client


def test_latest_release_metadata_and_download_use_shared_private_artifact_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("RPA_OBJECT_STORAGE_ROOT", str(tmp_path))
    client = make_client()
    storage = ObjectStorage(tmp_path)
    keys = CosObjectKeyBuilder("artifacts/", "executions/")
    exe = b"nsis-installer-fixture"
    msi = b"windows-installer-fixture"
    packages = {}
    for package_format, filename, content in (("nsis", "RPA Agent.exe", exe), ("msi", "RPA Agent.msi", msi)):
        digest = hashlib.sha256(content).hexdigest()
        key = keys.desktop_agent_package_key(version="0.2.1", sha256=digest, filename=filename)
        storage.put(key, content)
        packages[package_format] = {"fileName": filename, "objectKey": key, "sha256": digest, "sizeBytes": len(content)}
    storage.put(keys.desktop_agent_latest_key(), json.dumps({"version": "0.2.1", "publishedAt": "2026-11-13T00:00:00Z", "packages": packages}).encode())

    metadata = client.get("/api/v1/desktop-agent/releases/latest")
    assert metadata.status_code == 200
    assert metadata.json()["version"] == "0.2.1"
    assert "objectKey" not in metadata.text
    download = client.get("/api/v1/desktop-agent/releases/latest/nsis")
    assert download.status_code == 200
    assert download.content == exe
    assert download.headers["etag"] == f'"{packages["nsis"]["sha256"]}"'
    assert client.get("/api/v1/desktop-agent/releases/latest/zip").json()["code"] == "DESKTOP_AGENT_PACKAGE_FORMAT_INVALID"


def test_release_manifest_cannot_point_outside_its_version_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("RPA_OBJECT_STORAGE_ROOT", str(tmp_path))
    client = make_client()
    keys = CosObjectKeyBuilder("artifacts/", "executions/")
    digest = hashlib.sha256(b"fixture").hexdigest()
    storage = ObjectStorage(tmp_path)
    storage.put(keys.desktop_agent_package_key(version="9.9.9", sha256=digest, filename="agent.exe"), b"fixture")
    storage.put(keys.desktop_agent_latest_key(), json.dumps({
        "version": "1.0.0",
        "packages": {"nsis": {"fileName": "agent.exe", "objectKey": keys.desktop_agent_package_key(version="9.9.9", sha256=digest, filename="agent.exe"), "sha256": digest, "sizeBytes": 7}},
    }).encode())
    response = client.get("/api/v1/desktop-agent/releases/latest")
    assert response.status_code == 500
    assert response.json()["code"] == "DESKTOP_AGENT_RELEASE_INVALID"


def test_publish_script_uploads_both_formats_and_latest_manifest_last(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[3] / "desktop-agent" / "scripts" / "publish-cos.py"
    spec = importlib.util.spec_from_file_location("desktop_agent_publish", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    bundle = tmp_path / "bundle"
    (bundle / "nsis").mkdir(parents=True)
    (bundle / "msi").mkdir(parents=True)
    (bundle / "nsis" / "RPA Agent.exe").write_bytes(b"exe")
    (bundle / "msi" / "RPA Agent.msi").write_bytes(b"msi")

    class FakeStorage:
        def __init__(self, **kwargs): self.objects = {}; self.put_order = []; module.test_storage = self
        def put(self, key, content): self.put_order.append(key); self.objects[key] = content; return key

    class FakeSettings:
        storage_provider = "cos"
        storage_secret_id = "live-id"
        storage_secret_key = "live-secret"
        storage_region = "ap-guangzhou"
        storage_bucket = "rpa-test"
        storage_endpoint = "https://cos.example.test"
        storage_artifact_prefix = "artifacts/"
        storage_execution_prefix = "executions/"

    monkeypatch.setattr(module, "load_settings", lambda: FakeSettings())
    monkeypatch.setattr(module, "CosObjectStorage", FakeStorage)
    report = module.publish(bundle, "0.2.1")
    assert report["artifactPrefix"] == "artifacts/desktop-agent/"
    assert report["manifestKey"] == "artifacts/desktop-agent/latest.json"
    assert module.test_storage.put_order[-1] == report["manifestKey"]
    manifest = json.loads(module.test_storage.objects[report["manifestKey"]])
    assert set(manifest["packages"]) == {"nsis", "msi"}
    assert all(item["objectKey"].startswith("artifacts/desktop-agent/0.2.1/") for item in manifest["packages"].values())


def test_publish_script_can_publish_only_nsis_exe(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[3] / "desktop-agent" / "scripts" / "publish-cos.py"
    spec = importlib.util.spec_from_file_location("desktop_agent_publish_nsis", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    bundle = tmp_path / "bundle"
    (bundle / "nsis").mkdir(parents=True)
    (bundle / "nsis" / "RPA Agent.exe").write_bytes(b"exe")

    class FakeStorage:
        def __init__(self, **kwargs): self.objects = {}; self.put_order = []; module.test_storage = self
        def put(self, key, content): self.put_order.append(key); self.objects[key] = content

    class FakeSettings:
        storage_provider = "cos"
        storage_secret_id = "live-id"
        storage_secret_key = "live-secret"
        storage_region = "ap-guangzhou"
        storage_bucket = "rpa-test"
        storage_endpoint = "https://cos.example.test"
        storage_artifact_prefix = "artifacts/"
        storage_execution_prefix = "executions/"

    monkeypatch.setattr(module, "load_settings", lambda: FakeSettings())
    monkeypatch.setattr(module, "CosObjectStorage", FakeStorage)
    report = module.publish(bundle, "0.2.1", ("nsis",))
    manifest = json.loads(module.test_storage.objects[report["manifestKey"]])
    assert set(manifest["packages"]) == {"nsis"}
    assert module.test_storage.put_order[-1] == report["manifestKey"]


def test_android_otp_release_metadata_and_download_validate_private_cos_artifact(tmp_path, monkeypatch):
    monkeypatch.setenv("RPA_OBJECT_STORAGE_ROOT", str(tmp_path))
    client = make_client()
    storage = ObjectStorage(tmp_path)
    keys = CosObjectKeyBuilder("artifacts/", "executions/")
    apk = b"android-otp-apk-fixture"
    digest = hashlib.sha256(apk).hexdigest()
    filename = "jk-message-0.3.1.apk"
    key = keys.android_otp_package_key(version="0.3.1", sha256=digest, filename=filename)
    storage.put(key, apk)
    storage.put(keys.android_otp_latest_key(), json.dumps({
        "version": "0.3.1",
        "publishedAt": "2026-11-19T00:00:00Z",
        "package": {"fileName": filename, "objectKey": key, "sha256": digest, "sizeBytes": len(apk)},
    }).encode())

    metadata = client.get("/api/v1/android-otp/releases/latest")
    assert metadata.status_code == 200
    assert metadata.json()["package"]["downloadUrl"] == "/api/v1/android-otp/releases/latest/apk"
    assert "objectKey" not in metadata.text
    response = client.get(metadata.json()["package"]["downloadUrl"])
    assert response.status_code == 200
    assert response.content == apk
    assert response.headers["content-type"] == "application/vnd.android.package-archive"
    assert response.headers["etag"] == f'"{digest}"'


def test_android_otp_release_rejects_invalid_manifest_and_detects_corrupt_package(tmp_path, monkeypatch):
    monkeypatch.setenv("RPA_OBJECT_STORAGE_ROOT", str(tmp_path))
    client = make_client()
    storage = ObjectStorage(tmp_path)
    keys = CosObjectKeyBuilder("artifacts/", "executions/")
    digest = hashlib.sha256(b"apk").hexdigest()
    key = keys.android_otp_package_key(version="0.3.1", sha256=digest, filename="otp.apk")
    storage.put(key, b"bad")
    storage.put(keys.android_otp_latest_key(), json.dumps({
        "version": "0.3.1", "package": {"fileName": "otp.apk", "objectKey": key, "sha256": digest, "sizeBytes": 3},
    }).encode())
    response = client.get("/api/v1/android-otp/releases/latest/apk")
    assert response.status_code == 500
    assert response.json()["code"] == "ANDROID_OTP_PACKAGE_INTEGRITY_FAILED"

    storage.put(keys.android_otp_latest_key(), json.dumps({
        "version": "0.3.1", "package": {"fileName": "otp.exe", "objectKey": key, "sha256": digest, "sizeBytes": 3},
    }).encode())
    response = client.get("/api/v1/android-otp/releases/latest")
    assert response.status_code == 500
    assert response.json()["code"] == "ANDROID_OTP_RELEASE_INVALID"


def test_android_otp_publish_script_writes_package_then_latest_manifest(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[3] / "android-otp" / "scripts" / "publish-cos.py"
    spec = importlib.util.spec_from_file_location("android_otp_publish", script)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    apk = tmp_path / "jk-message-0.3.1.apk"
    apk.write_bytes(b"apk-fixture")

    class FakeStorage:
        def __init__(self, **kwargs): self.objects = {}; self.put_order = []; module.test_storage = self
        def put(self, key, content): self.put_order.append(key); self.objects[key] = content

    class FakeSettings:
        storage_provider = "cos"
        storage_secret_id = "live-id"
        storage_secret_key = "live-secret"
        storage_region = "ap-guangzhou"
        storage_bucket = "rpa-test"
        storage_endpoint = "https://cos.example.test"
        storage_artifact_prefix = "artifacts/"
        storage_execution_prefix = "executions/"

    monkeypatch.setattr(module, "load_settings", lambda: FakeSettings())
    monkeypatch.setattr(module, "CosObjectStorage", FakeStorage)
    report = module.publish(apk, "0.3.1")
    assert report["artifactPrefix"] == "artifacts/android-otp/"
    assert report["manifestKey"] == "artifacts/android-otp/latest.json"
    assert module.test_storage.put_order[-1] == report["manifestKey"]
    manifest = json.loads(module.test_storage.objects[report["manifestKey"]])
    assert manifest["package"]["objectKey"].startswith("artifacts/android-otp/0.3.1/")
    assert module.read_version() == "0.3.1"
