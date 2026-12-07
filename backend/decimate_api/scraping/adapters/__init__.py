"""Registered website adapters."""

from __future__ import annotations

from .akakce import AkakceAdapter
from .amazon_tr import AmazonTrAdapter
from .base import (
    ADAPTER_REGISTRY,
    AdapterMetadata,
    SourceAdapter,
    SourceConfigRecord,
    get_adapter,
    list_adapters,
    register_adapter,
)
from .cimri import CimriAdapter
from .generic import GenericAdapter
from .sikayetvar import SikayetvarAdapter
from .site_specific import SiteSpecificFilterAdapter

register_adapter(SikayetvarAdapter())
register_adapter(AkakceAdapter())
register_adapter(CimriAdapter())
register_adapter(AmazonTrAdapter())
register_adapter(GenericAdapter())
register_adapter(SiteSpecificFilterAdapter())

__all__ = [
    "ADAPTER_REGISTRY",
    "AdapterMetadata",
    "AkakceAdapter",
    "AmazonTrAdapter",
    "CimriAdapter",
    "GenericAdapter",
    "SiteSpecificFilterAdapter",
    "SourceAdapter",
    "SourceConfigRecord",
    "get_adapter",
    "list_adapters",
    "register_adapter",
]
