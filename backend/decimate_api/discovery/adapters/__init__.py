"""Built-in website source adapters."""

from __future__ import annotations

from .akakce import AkakceAdapter
from .amazon_tr import AmazonTrAdapter
from .base import (
    ADAPTERS,
    AdapterMeta,
    CredentialsMissing,
    SourceAdapter,
    get_adapter,
    list_adapters,
    register_adapter,
)
from .cimri import CimriAdapter
from .generic import GenericStructuredAdapter

register_adapter(AkakceAdapter())
register_adapter(CimriAdapter())
register_adapter(AmazonTrAdapter())
register_adapter(GenericStructuredAdapter())

__all__ = [
    "ADAPTERS",
    "AdapterMeta",
    "AkakceAdapter",
    "AmazonTrAdapter",
    "CimriAdapter",
    "CredentialsMissing",
    "GenericStructuredAdapter",
    "SourceAdapter",
    "get_adapter",
    "list_adapters",
    "register_adapter",
]
