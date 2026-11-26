from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, StrictBool, field_validator

from .schemas import Id64, RpaId


@dataclass(frozen=True)
class GatewayPrincipal:
    """Verified write context supplied by a trusted adapter, never by request fields."""

    write_source: str | None = None
    link_process_ids: frozenset[str] = frozenset()
    source_ip: IPv4Address | IPv6Address | None = None
    source_ip_origin: str | None = None
    link_all_processes: bool = False


class GatewayWriteSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_system: Id64
    trusted_peer_ips: frozenset[IPvAnyAddress] = Field(min_length=1)
    link_process_ids: frozenset[RpaId] = frozenset()
    link_all_processes: StrictBool = False

    @field_validator("trusted_peer_ips", mode="before")
    @classmethod
    def require_literal_addresses(cls, values):
        if not isinstance(values, list) or any(not isinstance(value, str) or "%" in value for value in values):
            raise ValueError("expected a list of literal IP addresses")
        return values

    @field_validator("trusted_peer_ips")
    @classmethod
    def require_unicast_addresses(cls, addresses):
        for address in addresses:
            if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
                address = address.ipv4_mapped
            if address.is_unspecified or address.is_multicast or str(address) == "255.255.255.255":
                raise ValueError("expected concrete unicast Gateway addresses")
        return addresses


async def gateway_principal(request: Request) -> GatewayPrincipal | None:
    state = request.app.state
    policy = getattr(state, "agent_log_gateway_write", None)
    # Uvicorn 解析代理头时可能改写 scope.client，只接受明确关闭该功能的服务入口。
    if policy is None or not getattr(state, "agent_log_raw_peer", False) or request.client is None:
        return None
    try:
        peer = ip_address(request.client.host)
    except ValueError:
        return None
    if peer not in policy.trusted_peer_ips:
        return None
    return GatewayPrincipal(
        write_source=policy.source_system,
        link_process_ids=policy.link_process_ids,
        source_ip=peer,
        source_ip_origin="tcp-peer",
        link_all_processes=policy.link_all_processes,
    )
