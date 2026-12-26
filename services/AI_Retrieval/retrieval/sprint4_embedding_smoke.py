
"""Sprint 4 Task 8.3: Real embedding model smoke test.

Checks the approved multilingual-e5-small model, its 384-dimensional
output, E5 prefixes, and normalized query/document embeddings.

This script does not connect to PostgreSQL or store any vectors.
"""

from __future__ import annotations

import math
import sys

from .embedding_config import load_embedding_settings
from .embedder import EmbeddingService


EXPECTED_MODEL = "intfloat/multilingual-e5-small"
EXPECTED_DIMENSION = 384
EXPECTED_QUERY_PREFIX = "query: "
EXPECTED_DOCUMENT_PREFIX = "passage: "

SAMPLE_QUERY = "Pump bearing temperature is increasing."
SAMPLE_DOCUMENT = (
    "A historical pump case reported increasing bearing temperature "
    "caused by insufficient lubrication."
)


def verify_vector(name: str, vector: list[float]) -> None:
    """Validate vector dimension, finite values, and unit length."""

    if len(vector) != EXPECTED_DIMENSION:
        raise AssertionError(
            f"{name}: expected {EXPECTED_DIMENSION} dimensions, "
            f"received {len(vector)}."
        )

    if not all(math.isfinite(value) for value in vector):
        raise AssertionError(
            f"{name}: vector contains NaN or infinite values."
        )

    norm = math.sqrt(sum(value * value for value in vector))

    if not math.isclose(norm, 1.0, rel_tol=1e-5, abs_tol=1e-5):
        raise AssertionError(
            f"{name}: expected L2-normalized vector, "
            f"received norm {norm:.8f}."
        )


def main() -> int:
    print("Sprint 4 - Task 8.3: Embedding Smoke Test")
    print("-" * 48)

    try:
        settings = load_embedding_settings()

        # Verify the approved Sprint 4 configuration.
        if settings.provider != "sentence-transformers":
            raise AssertionError(
                f"Unexpected provider: {settings.provider}"
            )

        if settings.model != EXPECTED_MODEL:
            raise AssertionError(
                f"Expected model {EXPECTED_MODEL}, received {settings.model}."
            )

        if settings.dimension != EXPECTED_DIMENSION:
            raise AssertionError(
                f"Expected dimension {EXPECTED_DIMENSION}, "
                f"received {settings.dimension}."
            )

        if settings.query_prefix != EXPECTED_QUERY_PREFIX:
            raise AssertionError("Incorrect E5 query prefix.")

        if settings.document_prefix != EXPECTED_DOCUMENT_PREFIX:
            raise AssertionError("Incorrect E5 document prefix.")

        print(f"[PASS] Model configuration: {settings.model}")
        print(f"[PASS] Configured dimension: {settings.dimension}")
        print("[PASS] Query prefix: query: ")
        print("[PASS] Document prefix: passage: ")

        service = EmbeddingService(settings)

        # Mock embeddings must never be accepted for this test.
        service.require_real("Sprint 4 embedding smoke test")

        # Verify the dimension reported by the actual model.
        service.verify_model_dimension()
        print("[PASS] Actual model-reported dimension: 384")

        # Generate and validate a real query embedding.
        query_vector = service.embed_query(SAMPLE_QUERY)
        verify_vector("Query embedding", query_vector)

        print(
            "[PASS] Query embedding: "
            "384 dimensions, finite, normalized"
        )

        # Generate and validate a real document embedding.
        document_vectors = service.embed_documents([SAMPLE_DOCUMENT])

        if len(document_vectors) != 1:
            raise AssertionError(
                "Expected exactly one document embedding."
            )

        document_vector = document_vectors[0]
        verify_vector("Document embedding", document_vector)

        print(
            "[PASS] Document embedding: "
            "384 dimensions, finite, normalized"
        )

        print("-" * 48)
        print("RESULT: ALL SMOKE TEST CHECKS PASSED")
        print("No database connection or data modification was performed.")

        return 0

    except Exception as exc:
        print("-" * 48)
        print(f"RESULT: SMOKE TEST FAILED - {type(exc).__name__}")
        print(f"DETAIL: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
