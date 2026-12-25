"""Identifiers for the ten optional synthetic voices. Safe to import without audio dependencies."""
from __future__ import annotations

REVISION = "aafc6e32416a594460b32413efc49d7fe4ce6d46"
SOURCE = "https://huggingface.co/supertone-oss-archive/supertonic-3"
LICENSE_URL = f"{SOURCE}/blob/{REVISION}/LICENSE"
# These are short local labels for presets, not the names of speakers.
PRESETS = {
    "F1": "Alva", "F2": "Juna", "F3": "Livia", "F4": "Nele", "F5": "Mira",
    "M1": "Mats", "M2": "Finn", "M3": "Theo", "M4": "Elias", "M5": "Noah",
}
NAMES = {"Supertonic 3 " + key: key for key in PRESETS}


def alias(name: str) -> str:
    return PRESETS.get(NAMES.get(name), "")


def supported(language: str) -> bool:
    # Offer the intersection of SkyUse reply languages and the fixed voice pack.
    return language in ("de", "en", "es", "fr", "it", "nl", "pl", "pt")
