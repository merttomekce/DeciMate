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
from .eveshop import EveShopAdapter
from .fiyatgetir import FiyatgetirAdapter
from .generic import GenericAdapter
from .gratis import GratisAdapter
from .rossmann import RossmannAdapter

register_adapter(AkakceAdapter())
register_adapter(FiyatgetirAdapter())
register_adapter(AmazonTrAdapter())
register_adapter(GratisAdapter())
register_adapter(RossmannAdapter())
register_adapter(EveShopAdapter())
register_adapter(GenericAdapter())

__all__ = [
    "ADAPTER_REGISTRY",
    "AdapterMetadata",
    "AkakceAdapter",
    "AmazonTrAdapter",
    "EveShopAdapter",
    "FiyatgetirAdapter",
    "GenericAdapter",
    "GratisAdapter",
    "RossmannAdapter",
    "SourceAdapter",
    "SourceConfigRecord",
    "get_adapter",
    "list_adapters",
    "register_adapter",
]
