from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass

import yaml

from .config import Settings

DEFAULT_NACOS_SERVER_ADDRESSES = "http://172.24.30.15:8848"
DEFAULT_NACOS_NAMESPACE = "22e429e7-4764-4f69-89ab-e597da783169"
DEFAULT_NACOS_GROUP = "jk-mall"
DEFAULT_NACOS_DATA_ID = "rpa-platform-api"


@dataclass(frozen=True)
class NacosBootstrapSettings:
    server_addresses: str
    namespace: str
    group: str
    data_id: str
    username: str | None = None
    password: str | None = None

    @classmethod
    def from_env(cls) -> "NacosBootstrapSettings":
        return cls(
            server_addresses=os.environ["NACOS_SERVER_ADDRESSES"],
            namespace=os.environ["NACOS_NAMESPACE"],
            group=os.environ["NACOS_GROUP"],
            data_id=os.environ["NACOS_DATA_ID"],
            username=os.environ.get("NACOS_USERNAME"),
            password=os.environ.get("NACOS_PASSWORD"),
        )

    @classmethod
    def from_env_or_defaults(cls) -> "NacosBootstrapSettings":
        return cls(
            server_addresses=os.environ.get(
                "NACOS_SERVER_ADDRESSES", DEFAULT_NACOS_SERVER_ADDRESSES
            ),
            namespace=os.environ.get("NACOS_NAMESPACE", DEFAULT_NACOS_NAMESPACE),
            group=os.environ.get("NACOS_GROUP", DEFAULT_NACOS_GROUP),
            data_id=os.environ.get("NACOS_DATA_ID", DEFAULT_NACOS_DATA_ID),
            username=os.environ.get("NACOS_USERNAME"),
            password=os.environ.get("NACOS_PASSWORD"),
        )


def build_config_url(bootstrap: NacosBootstrapSettings) -> str:
    query: dict[str, str] = {
        "dataId": bootstrap.data_id,
        "group": bootstrap.group,
        "tenant": bootstrap.namespace,
    }
    if bootstrap.username and bootstrap.password:
        query["username"] = bootstrap.username
        query["password"] = bootstrap.password
    return (
        f"{bootstrap.server_addresses.rstrip('/')}/nacos/v1/cs/configs?"
        f"{urllib.parse.urlencode(query)}"
    )


def load_settings_from_content(content: str) -> Settings:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        data = yaml.safe_load(content)
    if not isinstance(data, dict):
        raise ValueError("Nacos configuration must be a JSON/YAML mapping")
    return Settings.from_mapping(data)


class NacosSettingsClient:
    def __init__(self, bootstrap: NacosBootstrapSettings):
        self._bootstrap = bootstrap

    def fetch_settings(self) -> Settings:
        request = urllib.request.Request(build_config_url(self._bootstrap))
        with urllib.request.urlopen(request, timeout=10) as response:
            content = response.read().decode("utf-8")
        if not content.strip():
            raise RuntimeError("Nacos configuration is empty")
        return load_settings_from_content(content)
