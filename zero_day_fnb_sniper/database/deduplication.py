"""
Five-layer deduplication engine for ZERO-DAY F&B SNIPER 2.0:
1. URL canonicalization
2. Content SHA-256 fingerprinting
3. Product name similarity (RapidFuzz)
4. Semantic concept similarity (multilingual character n-gram + word TF-IDF cosine)
5. Deterministic culinary signature hash = sha256(base + flavor + technique)
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.models import Discovery, Source, utc_now

_TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "igshid",
    "igsh",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "si",
    "spm",
    "source",
    "feature",
}


def canonicalize_url(url: str) -> str:
    """Normalize URL by removing tracking query params, fragments, www prefix, and trailing slash."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    # Strip default ports
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]

    cleaned_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    cleaned_params.sort()
    query = urlencode(cleaned_params)
    path = re.sub(r"/{2,}", "/", parsed.path or "/").rstrip("/") or "/"
    if path == "/" and not query:
        path = ""
    return urlunparse((scheme, netloc, path, "", query, ""))


def normalize_text(text: str, strip_accents: bool = True) -> str:
    """Lowercase, normalize unicode, optionally remove Latin combining marks, and collapse whitespace."""
    value = (text or "").strip().lower()
    if not value:
        return ""
    value = unicodedata.normalize("NFKD" if strip_accents else "NFKC", value)
    if strip_accents:
        value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"\([^)]*\)", " ", value)
    value = re.sub(r"[^\w\s\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _normalize_component(component: str | Iterable[str]) -> str:
    """Normalize and canonically sort multi-value flavor/technique strings."""
    if isinstance(component, str):
        tokens = re.split(r"[,;/+|]+", component)
    else:
        tokens = [str(item) for item in component]
    cleaned = sorted({normalize_text(tok) for tok in tokens if normalize_text(tok)})
    return " ".join(cleaned)


def compute_content_hash(content: str) -> str:
    """Compute SHA-256 fingerprint of normalized webpage text."""
    normalized = normalize_text(content, strip_accents=False)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_signature_hash(
    base: str,
    flavor: str | Iterable[str],
    technique: str | Iterable[str],
) -> str:
    """
    Compute deterministic signature hash:
      signature_hash = sha256(normalized_base | sorted_normalized_flavor | sorted_normalized_technique)
    """
    b = _normalize_component(base)
    f = _normalize_component(flavor)
    t = _normalize_component(technique)
    payload = f"{b}|{f}|{t}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def product_name_similarity(name_a: str, name_b: str) -> float:
    """Normalized token-sorted RapidFuzz similarity score in [0.0, 1.0]."""
    na = normalize_text(name_a)
    nb = normalize_text(name_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return fuzz.token_sort_ratio(na, nb) / 100.0


def _shingle_vector(text: str) -> Counter[str]:
    norm = normalize_text(text)
    if not norm:
        return Counter()
    words = norm.split()
    grams: list[str] = list(words)
    compact = norm.replace(" ", "_")
    if len(compact) >= 3:
        grams.extend(compact[i : i + 3] for i in range(len(compact) - 2))
    return Counter(grams)


def semantic_concept_similarity(text_a: str, text_b: str) -> float:
    """Cosine similarity over mixed word + character 3-gram features in [0.0, 1.0]."""
    va = _shingle_vector(text_a)
    vb = _shingle_vector(text_b)
    if not va or not vb:
        return 0.0
    dot = sum(va[k] * vb[k] for k in va.keys() & vb.keys())
    norm_a = math.sqrt(sum(v * v for v in va.values()))
    norm_b = math.sqrt(sum(v * v for v in vb.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return min(1.0, dot / (norm_a * norm_b))


@dataclass
class DedupResult:
    is_duplicate: bool
    reason: str
    matched_discovery_id: int | None = None
    matched_source_id: int | None = None
    similarity_score: float = 0.0


class DeduplicationEngine:
    """Checks incoming URLs, content, and candidate concepts against SQLite history."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.settings = get_settings()

    def check_source(self, url: str, raw_content: str) -> DedupResult:
        """Check whether a URL or content fingerprint already exists in `sources`."""
        canon = canonicalize_url(url)
        if canon:
            existing_src = self.session.scalar(
                select(Source).where(Source.canonical_url == canon)
            )
            if existing_src is not None:
                existing_src.last_seen_at = utc_now()
                return DedupResult(
                    is_duplicate=True,
                    reason="Canonical URL already indexed",
                    matched_discovery_id=existing_src.discovery_id,
                    matched_source_id=existing_src.id,
                    similarity_score=1.0,
                )

        if raw_content and len(raw_content.strip()) >= 50:
            chash = compute_content_hash(raw_content)
            existing_content = self.session.scalar(
                select(Source).where(Source.content_hash == chash)
            )
            if existing_content is not None:
                existing_content.last_seen_at = utc_now()
                return DedupResult(
                    is_duplicate=True,
                    reason="Identical content fingerprint already indexed",
                    matched_discovery_id=existing_content.discovery_id,
                    matched_source_id=existing_content.id,
                    similarity_score=1.0,
                )

        return DedupResult(is_duplicate=False, reason="Unique source")

    def check_candidate(
        self,
        product_name: str,
        base: str,
        flavor: str | Iterable[str],
        technique: str | Iterable[str],
        description: str = "",
        source_url: str = "",
    ) -> DedupResult:
        """
        Check candidate across signature_hash, product name similarity,
        and semantic concept similarity against existing discoveries.
        """
        sig = compute_signature_hash(base, flavor, technique)
        exact = self.session.scalar(
            select(Discovery).where(Discovery.signature_hash == sig)
        )
        if exact is not None:
            self._record_reobservation(exact, source_url)
            return DedupResult(
                is_duplicate=True,
                reason=f"Exact culinary signature match (signature_hash={sig[:12]})",
                matched_discovery_id=exact.id,
                similarity_score=1.0,
            )

        candidate_concept = f"{product_name} {base} {' '.join(flavor) if not isinstance(flavor, str) else flavor} {' '.join(technique) if not isinstance(technique, str) else technique} {description}"
        existing_rows = self.session.scalars(
            select(Discovery).where(Discovery.status != "duplicate")
        ).all()

        for row in existing_rows:
            name_sim = product_name_similarity(product_name, row.product_name)
            row_concept = (
                f"{row.product_name} {row.base_component} {row.flavor_summary} "
                f"{row.technique_summary} {row.description}"
            )
            concept_sim = semantic_concept_similarity(candidate_concept, row_concept)
            composite = 0.55 * name_sim + 0.45 * concept_sim

            if name_sim >= self.settings.name_duplicate_threshold:
                self._record_reobservation(row, source_url)
                return DedupResult(
                    is_duplicate=True,
                    reason=f"High product name similarity ({name_sim:.2f}) with '{row.product_name}'",
                    matched_discovery_id=row.id,
                    similarity_score=name_sim,
                )

            if concept_sim >= self.settings.semantic_duplicate_threshold or composite >= 0.85:
                self._record_reobservation(row, source_url)
                return DedupResult(
                    is_duplicate=True,
                    reason=f"High semantic similarity ({max(concept_sim, composite):.2f}) with '{row.product_name}'",
                    matched_discovery_id=row.id,
                    similarity_score=max(concept_sim, composite),
                )

        return DedupResult(is_duplicate=False, reason="Novel candidate signature")

    def _record_reobservation(self, discovery: Discovery, source_url: str) -> None:
        """Update last_seen_at and attach new supporting reference without duplicating discovery."""
        import json

        discovery.last_seen_at = utc_now()
        if source_url:
            try:
                refs = json.loads(discovery.supporting_references_json or "[]")
            except json.JSONDecodeError:
                refs = []
            canon_new = canonicalize_url(source_url)
            existing_canons = {canonicalize_url(u) for u in refs}
            if canon_new and canon_new not in existing_canons:
                refs.append(source_url)
                discovery.supporting_references_json = json.dumps(refs, ensure_ascii=False)
