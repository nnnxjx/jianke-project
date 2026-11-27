from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]


def test_dockerfile_runs_api_and_exposes_healthcheck() -> None:
    dockerfile = (ROOT / "apps" / "api" / "Dockerfile").read_text(encoding="utf-8")

    assert "COPY requirements.txt" in dockerfile
    assert "COPY app ./app" in dockerfile
    assert 'CMD ["python", "-m", "app.server"]' in dockerfile
    assert "http://localhost:8000/health" in dockerfile


def test_jenkinsfile_uses_shared_multi_image_cd_pipeline() -> None:
    jenkinsfile = (ROOT / "Jenkinsfile").read_text(encoding="utf-8")

    assert "jianke-library@master" in jenkinsfile
    assert "kubernetes/*.yaml" in jenkinsfile
    assert "multiImageCD map" in jenkinsfile
    assert "rpa-platform-api" in jenkinsfile
    assert "rpa-platform-web" in jenkinsfile
    assert "context: 'apps/api'" in jenkinsfile
    assert "context: 'apps/api'" in jenkinsfile
    assert "dockerfile: 'apps/api/Dockerfile'" in jenkinsfile
    assert "apps/web/Dockerfile" in jenkinsfile


def test_kubernetes_manifest_only_bootstraps_nacos() -> None:
    manifest = (ROOT / "kubernetes" / "rpa-platform-api.yaml").read_text(encoding="utf-8")

    assert "kind: Deployment" in manifest
    assert "kind: Service" in manifest
    assert "kind: Ingress" in manifest
    assert "RPA_CONFIG_SOURCE" in manifest
    assert "NACOS_SERVER_ADDRESSES" in manifest
    assert "RPA_MYSQL_PASSWORD" not in manifest


def test_web_deployment_assets_are_complete() -> None:
    dockerfile = (ROOT / "apps" / "web" / "Dockerfile").read_text(encoding="utf-8")
    nginx_template = (ROOT / "apps" / "web" / "nginx.template").read_text(encoding="utf-8")
    manifest = (ROOT / "kubernetes" / "rpa-platform-web.yaml").read_text(encoding="utf-8")

    assert "bun install --frozen-lockfile" in dockerfile
    assert "COPY nginx.template /etc/nginx/conf.d/nginx.template" in dockerfile
    assert "envsubst '$RPA_PLATFORM_API'" in dockerfile
    assert "proxy_set_header Host $RPA_PLATFORM_API;" in nginx_template
    assert "proxy_pass http://$RPA_PLATFORM_API/api/;" in nginx_template
    assert "name: RPA_PLATFORM_API" in manifest
    assert "value: 'rpa-platform-api.dev.jianke.com'" in manifest
    assert "kind: Deployment" in manifest
    assert "kind: Service" in manifest
    assert "kind: Ingress" in manifest
    assert "registry.jianke.com/library/rpa-platform-web:$IMAGE_TAG" in manifest
