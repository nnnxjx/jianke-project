from app.config import Settings


def test_mysql_url_escapes_credentials(monkeypatch) -> None:
    monkeypatch.setenv("RPA_MYSQL_HOST", "172.17.250.112")
    monkeypatch.setenv("RPA_MYSQL_PORT", "3306")
    monkeypatch.setenv("RPA_MYSQL_DATABASE", "develop")
    monkeypatch.setenv("RPA_MYSQL_USER", "develop")
    monkeypatch.setenv("RPA_MYSQL_PASSWORD", "password@123")

    settings = Settings.from_env()

    assert settings.database_url == (
        "mysql+pymysql://develop:password%40123@172.17.250.112:3306/develop?charset=utf8mb4"
    )
