"""Query and document embedding consistency checks (Sprint 4 — Task 8.7).

Verifies that query embeddings and document embeddings share a single,
consistent configuration and invariant contract across:
  1. Model identity (configured model, YAML spec, non-mock check when real)
  2. Asymmetric prefixes (E5 ``query: `` vs ``passage: ``)
  3. Vector dimension (config, known-model registry, DB column, runtime output)
  4. L2 unit-norm normalization (cosine distance <=> == dot product)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .embedder import EmbeddingService
from .embedding_config import (
    DEFAULT_DIMENSION,
    DEFAULT_DOCUMENT_PREFIX,
    DEFAULT_MODEL,
    DEFAULT_QUERY_PREFIX,
    E5_FAMILY_HINT,
    EmbeddingSettings,
    KNOWN_MODEL_DIMENSIONS,
)
from .errors import DimensionMismatchError, EmbeddingUnavailableError
from .text_builder import TEXT_BUILDER_VERSION, build_case_text, text_sha256

_MOCK_MODEL_RE = re.compile(r"(mock|fake|hashing|test-only)", re.IGNORECASE)
_NORM_TOLERANCE = 1e-6


@dataclass(frozen=True)
class ConsistencyReport:
    ok: bool
    model: str
    dimension: int
    query_prefix: str
    document_prefix: str
    text_builder_version: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def is_e5_model(model_name: str) -> bool:
    return E5_FAMILY_HINT in (model_name or "").lower()


def check_l2_unit_norm(vector: list[float], *, tolerance: float = _NORM_TOLERANCE) -> float:
    """Return the Euclidean norm if finite and unit-length, else raise EmbeddingUnavailableError."""
    if not vector:
        raise EmbeddingUnavailableError("Embedding vector is empty.")
    if any(not math.isfinite(float(x)) for x in vector):
        raise EmbeddingUnavailableError("Embedding vector contains NaN or infinite values.")
    norm = math.sqrt(sum(float(x) * float(x) for x in vector))
    if abs(norm - 1.0) > tolerance:
        raise EmbeddingUnavailableError(
            f"Embedding vector is not L2-normalized (norm={norm:.8f}, expected 1.0 +/- {tolerance})."
        )
    return norm


def verify_settings_consistency(
    settings: EmbeddingSettings,
    *,
    require_real_model: bool = False,
    require_e5_prefixes: bool = True,
    repo: Optional[Any] = None,
) -> list[str]:
    """Return a list of consistency error messages (empty list means all checks passed)."""
    errors: list[str] = []

    if not settings.model or not settings.model.strip():
        errors.append("Embedding model name must not be empty.")
    if require_real_model and _MOCK_MODEL_RE.search(settings.model or ""):
        errors.append(f"Mock/test-only model '{settings.model}' is forbidden in real mode.")

    if settings.dimension <= 0:
        errors.append(f"Embedding dimension must be positive, got {settings.dimension}.")
    known_dim = KNOWN_MODEL_DIMENSIONS.get(settings.model)
    if known_dim is not None and known_dim != settings.dimension:
        errors.append(
            f"Configured dimension {settings.dimension} contradicts known dimension {known_dim} "
            f"for '{settings.model}'."
        )

    if require_e5_prefixes and is_e5_model(settings.model):
        if settings.query_prefix != DEFAULT_QUERY_PREFIX:
            errors.append(
                f"E5 model '{settings.model}' requires query_prefix={DEFAULT_QUERY_PREFIX!r}, "
                f"got {settings.query_prefix!r}."
            )
        if settings.document_prefix != DEFAULT_DOCUMENT_PREFIX:
            errors.append(
                f"E5 model '{settings.model}' requires document_prefix={DEFAULT_DOCUMENT_PREFIX!r}, "
                f"got {settings.document_prefix!r}."
            )
        if settings.query_prefix == settings.document_prefix:
            errors.append("Query and document prefixes must remain distinct for E5 asymmetric retrieval.")

    if repo is not None and hasattr(repo, "get_embedding_column_dimension"):
        col_dim = repo.get_embedding_column_dimension()
        if col_dim is not None and col_dim != settings.dimension:
            errors.append(
                f"Database column historical_case.embedding is vector({col_dim}), "
                f"which differs from configured dimension {settings.dimension}."
            )

    return errors


def verify_repo_yaml_and_sql_alignment(ai_root: Path, database_dir: Path) -> list[str]:
    """Cross-check code defaults against embedding_config.yaml and migration 006."""
    errors: list[str] = []
    yaml_path = ai_root / "embedding_strategy" / "embedding_config.yaml"
    mig_006 = database_dir / "migrations" / "006_historical_case_vector.sql"

    if yaml_path.is_file():
        y_text = yaml_path.read_text(encoding="utf-8")
        if DEFAULT_MODEL not in y_text:
            errors.append(f"embedding_config.yaml missing DEFAULT_MODEL '{DEFAULT_MODEL}'.")
        if f"dimension: {DEFAULT_DIMENSION}" not in y_text:
            errors.append(f"embedding_config.yaml missing 'dimension: {DEFAULT_DIMENSION}'.")
        if f"text_builder_version: {TEXT_BUILDER_VERSION}" not in y_text:
            errors.append(f"embedding_config.yaml missing 'text_builder_version: {TEXT_BUILDER_VERSION}'.")
    else:
        errors.append(f"Missing {yaml_path}.")

    if mig_006.is_file():
        sql_text = mig_006.read_text(encoding="utf-8")
        if f"vector({DEFAULT_DIMENSION})" not in sql_text:
            errors.append(f"006_historical_case_vector.sql missing vector({DEFAULT_DIMENSION}).")
    else:
        errors.append(f"Missing {mig_006}.")

    return errors


def run_consistency_check(
    service: EmbeddingService,
    *,
    sample_case: Optional[dict[str, Any]] = None,
    sample_query: str = "pump bearing overheating and grinding noise",
    repo: Optional[Any] = None,
    require_real_model: bool = False,
) -> ConsistencyReport:
    """Run end-to-end query + document consistency checks against an EmbeddingService."""
    checks: list[dict[str, Any]] = []
    errors = verify_settings_consistency(
        service.settings,
        require_real_model=require_real_model,
        require_e5_prefixes=True,
        repo=repo,
    )
    checks.append({"check": "settings_and_schema_alignment", "ok": not errors})

    if not service.is_mock:
        try:
            service.verify_model_dimension()
            checks.append({"check": "backend_reported_dimension", "ok": True})
        except DimensionMismatchError as exc:
            errors.append(str(exc))
            checks.append({"check": "backend_reported_dimension", "ok": False})

    case_payload = sample_case or {
        "symptom_text": "pump bearing overheating and grinding noise",
        "equipment_class_id": "EQ-PUMP",
        "subsystem_source_label": "Bearing Assembly",
        "component_name": "Rolling Element Bearing",
    }
    doc_text = build_case_text(case_payload)
    if not doc_text:
        errors.append("Sample case yielded empty build_case_text().")
        checks.append({"check": "document_text_builder", "ok": False})
        return ConsistencyReport(
            ok=False,
            model=service.model_name,
            dimension=service.dimension,
            query_prefix=service.settings.query_prefix,
            document_prefix=service.settings.document_prefix,
            text_builder_version=TEXT_BUILDER_VERSION,
            checks=checks,
            errors=errors,
        )

    doc_hash_1 = text_sha256(doc_text)
    doc_hash_2 = text_sha256(build_case_text(dict(case_payload)) or "")
    if doc_hash_1 != doc_hash_2:
        errors.append("build_case_text() / text_sha256() is non-deterministic.")
    checks.append({"check": "document_text_deterministic", "ok": doc_hash_1 == doc_hash_2})

    doc_vec = service.embed_documents([doc_text])[0]
    qry_vec = service.embed_query(sample_query)

    dim_ok = len(doc_vec) == service.dimension and len(qry_vec) == service.dimension
    if not dim_ok:
        errors.append(
            f"Vector lengths doc={len(doc_vec)}, query={len(qry_vec)} do not match expected {service.dimension}."
        )
    checks.append({"check": "query_and_doc_dimensions_match", "ok": dim_ok})

    try:
        doc_norm = check_l2_unit_norm(doc_vec)
        qry_norm = check_l2_unit_norm(qry_vec)
        checks.append({
            "check": "query_and_doc_l2_normalized",
            "ok": True,
            "doc_norm": round(doc_norm, 8),
            "query_norm": round(qry_norm, 8),
        })
    except EmbeddingUnavailableError as exc:
        errors.append(str(exc))
        checks.append({"check": "query_and_doc_l2_normalized", "ok": False})

    # Verify cosine similarity equals dot product for unit vectors
    dot = sum(a * b for a, b in zip(doc_vec, qry_vec))
    norm_prod = math.sqrt(sum(a * a for a in doc_vec)) * math.sqrt(sum(b * b for b in qry_vec))
    cos = dot / norm_prod if norm_prod else 0.0
    cos_ok = abs(dot - cos) <= _NORM_TOLERANCE and -1.0 - _NORM_TOLERANCE <= cos <= 1.0 + _NORM_TOLERANCE
    if not cos_ok:
        errors.append(f"Dot product ({dot}) diverges from cosine similarity ({cos}).")
    checks.append({"check": "cosine_dot_product_equivalence", "ok": cos_ok})

    return ConsistencyReport(
        ok=not errors,
        model=service.model_name,
        dimension=service.dimension,
        query_prefix=service.settings.query_prefix,
        document_prefix=service.settings.document_prefix,
        text_builder_version=TEXT_BUILDER_VERSION,
        checks=checks,
        errors=errors,
    )
