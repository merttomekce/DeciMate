"""SSRF guard for user-supplied URLs (LLM endpoints and pages to fetch)."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from ..services.errors import DomainError


def check_url(url: str, allow_private: bool) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise DomainError("URL must be http(s) with a host.", 422, "invalid_url")
    if allow_private:
        return url
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise DomainError(f"Cannot resolve host '{parsed.hostname}'.", 422, "unresolvable_host") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise DomainError("Private, loopback and link-local addresses are not allowed on this deployment.", 422, "private_address_blocked")
    return url
