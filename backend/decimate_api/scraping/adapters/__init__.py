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
from .eveshop import EveShopAdapter
from .fiyatgetir import FiyatgetirAdapter
from .generic import GenericAdapter
from .gratis import GratisAdapter
from .rossmann import RossmannAdapter
from .sephora_tr import SephoraTrAdapter

register_adapter(AkakceAdapter())
register_adapter(FiyatgetirAdapter())
register_adapter(CimriAdapter())
register_adapter(AmazonTrAdapter())
register_adapter(GratisAdapter())
register_adapter(RossmannAdapter())
register_adapter(SephoraTrAdapter())
register_adapter(EveShopAdapter())
register_adapter(GenericAdapter())

__all__ = [
    "ADAPTER_REGISTRY",
    "AdapterMetadata",
    "AkakceAdapter",
    "AmazonTrAdapter",
    "CimriAdapter",
    "EveShopAdapter",
    "FiyatgetirAdapter",
    "GenericAdapter",
    "GratisAdapter",
    "RossmannAdapter",
    "SephoraTrAdapter",
    "SourceAdapter",
    "SourceConfigRecord",
    "get_adapter",
    "list_adapters",
    "register_adapter",
]
