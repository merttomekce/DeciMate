"""Source classification. A claim's reliability depends on who made it."""

from __future__ import annotations

from urllib.parse import urlparse

from ..domain.enums import SourceType

MANUFACTURERS = {
    "samsung.com", "lg.com", "sony.com", "sony.com.tr", "philips.com", "philips.com.tr", "tcl.com", "hisense.com", "vestel.com.tr", "arcelik.com.tr", "beko.com", "grundig.com",
    "apple.com", "lenovo.com", "asus.com", "hp.com", "dell.com", "acer.com", "msi.com", "huawei.com", "xiaomi.com", "mi.com", "bose.com", "jbl.com", "sennheiser.com", "anker.com",
    "logitech.com", "panasonic.com", "dyson.com.tr", "dyson.com", "bosch-home.com.tr", "razer.com", "corsair.com", "steelseries.com", "nothing.tech", "oneplus.com", "google.com",
}
RETAILERS = {
    "trendyol.com", "hepsiburada.com", "n11.com", "amazon.com.tr", "mediamarkt.com.tr", "teknosa.com", "vatanbilgisayar.com", "incehesap.com", "itopya.com", "gittigidiyor.com",
    "pttavm.com", "ciceksepeti.com", "koctas.com.tr", "bimeks.com.tr", "migros.com.tr", "a101.com.tr", "sinerji.gen.tr", "akakce.com", "cimri.com",
}
REVIEWS = {
    "rtings.com", "notebookcheck.net", "notebookcheck.com", "donanimhaber.com", "technopat.net", "chip.com.tr", "shiftdelete.net", "webtekno.com", "tomsguide.com", "cnet.com",
    "theverge.com", "reddit.com", "youtube.com", "sikayetvar.com", "epey.com", "gsmarena.com", "pcmag.com", "techradar.com", "whathifi.com", "soundguys.com", "tomshardware.com",
}

# default confidence by who is speaking; reviews and unknown sites cannot decide hard constraints on their own
BASE_CONFIDENCE = {
    SourceType.MANUFACTURER: 0.9, SourceType.RETAILER: 0.8, SourceType.USER_PROVIDED: 0.85, SourceType.REVIEW: 0.5, SourceType.OTHER: 0.4,
}


def _domain_match(host: str, domains: set[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def classify_url(url: str, has_offers: bool = False) -> tuple[SourceType, str]:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if _domain_match(host, MANUFACTURERS):
        return SourceType.MANUFACTURER, host
    if _domain_match(host, RETAILERS):
        return SourceType.RETAILER, host
    if _domain_match(host, REVIEWS):
        return SourceType.REVIEW, host
    return (SourceType.RETAILER if has_offers else SourceType.OTHER), host


def confidence_for(source_type: SourceType, aggregator: bool = False) -> float:
    base = BASE_CONFIDENCE[source_type]
    return round(base - 0.1, 2) if aggregator else base


def is_aggregator(host: str) -> bool:
    return host in {"akakce.com", "cimri.com", "epey.com"}
