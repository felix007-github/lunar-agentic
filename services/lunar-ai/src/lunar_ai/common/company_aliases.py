"""Explicit company-name equivalences for literal contract retrieval."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping
from types import MappingProxyType


def normalize_company(value: str) -> str:
    """Normalize typography and whitespace without guessing company identities."""
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _configured_name(value: object) -> str:
    if not isinstance(value, str) or not normalize_company(value):
        raise ValueError("DATA_BANK_COMPANY_ALIASES names must be non-empty strings.")
    if any(unicodedata.category(character) in {"Cc", "Cf", "Cs"} for character in value):
        raise ValueError("DATA_BANK_COMPANY_ALIASES names cannot contain control characters.")
    return value.strip()


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DATA_BANK_COMPANY_ALIASES contains duplicate company keys.")
        result[key] = value
    return result


class CompanyAliases:
    """Resolve only configured equivalences; occurrence checks do not prove legal identity.

    Each key is a canonical company name and its value is a JSON-style list of
    aliases. Querying by any member returns the same normalized variants. Names
    in separate groups may not normalize to the same spelling.
    """

    def __init__(self, groups: Mapping[str, list[str]] | None = None):
        if groups is None:
            groups = {}
        if not isinstance(groups, Mapping):
            raise ValueError("DATA_BANK_COMPANY_ALIASES must be a JSON object.")
        variants_by_name = {}
        canonical_by_name = {}
        canonical_names = set()
        for raw_canonical, aliases in groups.items():
            canonical = _configured_name(raw_canonical)
            key = normalize_company(canonical)
            if key in canonical_names:
                raise ValueError("DATA_BANK_COMPANY_ALIASES has equivalent canonical names.")
            canonical_names.add(key)
            if not isinstance(aliases, list):
                raise ValueError("DATA_BANK_COMPANY_ALIASES values must be lists of names.")
            names = [canonical, *(_configured_name(alias) for alias in aliases)]
            variants = tuple(dict.fromkeys(normalize_company(name) for name in names))
            for variant in variants:
                if variant in canonical_by_name:
                    raise ValueError(
                        "DATA_BANK_COMPANY_ALIASES assigns a name to multiple companies."
                    )
            for variant in variants:
                variants_by_name[variant] = variants
                canonical_by_name[variant] = canonical
        self._variants = MappingProxyType(variants_by_name)
        self._canonical = MappingProxyType(canonical_by_name)

    @classmethod
    def from_json(cls, value: str | None) -> CompanyAliases:
        if value is None or isinstance(value, str) and not value.strip():
            return cls()
        if not isinstance(value, str):
            raise ValueError("DATA_BANK_COMPANY_ALIASES must be a JSON object string.")
        try:
            groups = json.loads(value, object_pairs_hook=_unique_object)
        except json.JSONDecodeError as error:
            raise ValueError("DATA_BANK_COMPANY_ALIASES is not valid JSON.") from error
        if not isinstance(groups, Mapping):
            raise ValueError("DATA_BANK_COMPANY_ALIASES must be a JSON object.")
        return cls(groups)

    def as_dict(self) -> dict[str, list[str]]:
        """Return a JSON-safe copy for the internal AI request contract."""
        groups = {}
        for normalized, canonical in self._canonical.items():
            groups.setdefault(canonical, []).append(normalized)
        return groups

    def variants(self, name: str) -> tuple[str, ...]:
        """Return canonical-first normalized spellings, or just the unknown input."""
        normalized = normalize_company(name)
        return self._variants.get(normalized, (normalized,)) if normalized else ()

    def canonical(self, name: str) -> str:
        return self._canonical.get(normalize_company(name), name.strip())

    def contains(self, text: str, name: str) -> bool:
        normalized = normalize_company(text)
        return any(variant in normalized for variant in self.variants(name))
