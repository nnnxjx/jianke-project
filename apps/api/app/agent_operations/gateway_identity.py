from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address

from fastapi import Request
from pydantic import BaseModel, ConfigDict, StrictBool

from .schemas import Id64, RpaId


@dataclass(frozen=True)
class GatewayPrincipal:
    """由服务端配置确定的日志来源、关联权限及可选审计元数据。"""

    write_source: str | None = None
    link_process_ids: frozenset[str] = frozenset()
    source_ip: IPv4Address | IPv6Address | None = None
    source_ip_origin: str | None = None
    link_all_processes: bool = False


class GatewayWriteSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_system: Id64
    post_enabled: StrictBool = False
    link_process_ids: frozenset[RpaId] = frozenset()
    link_all_processes: StrictBool = False


def _raw_peer(request: Request) -> IPv4Address | IPv6Address | None:
    # 代理头可能改写 scope.client；只有禁用该行为的入口才记录对端。
    if not getattr(request.app.state, "agent_log_raw_peer", False) or request.client is None:
        return None
    try:
        return ip_address(request.client.host)
    except ValueError:
        return None


async def gateway_write_principal(request: Request) -> GatewayPrincipal | None:
    policy = getattr(request.app.state, "agent_log_gateway_write", None)
    # 部署方确认写入路径只能由已认证网关访问后，才可启用此配置。
    if policy is None or not policy.post_enabled:
        return None
    peer = _raw_peer(request)
    return GatewayPrincipal(
        write_source=policy.source_system,
        link_process_ids=policy.link_process_ids,
        source_ip=peer,
        source_ip_origin="tcp-peer" if peer is not None else None,
        link_all_processes=policy.link_all_processes,
    )
