# A4 Controlled Synthetic Retrieval Fixtures (Test-Only)

**Status:** TEST-ONLY / SYNTHETIC — NOT expert-verified operational evidence.  
**Separation rule:** Completely separate from `synthetic_dataset/synthetic_cases.json` (the 50-case `DRAFT` corpus) and `retrieval/evaluation/m08_eval_dataset.json` (17-query evaluation set).

## Files

- `a4_strict_fixtures.json` — Deterministic fixtures for strict retrieval cardinalities (`0`, `1`, `2`, `3`, `5`), deterministic `case_reference` tie-breaking, and all 11 eligibility/exclusion scenarios.
  - Note: Records marked `case_status: "VERIFIED"` and `retrieval_eligibility: "eligible"` inside this test-only file exist **only** in memory during unit test runs to exercise the `include_demo=False` strict retrieval path. They carry `is_synthetic: true` and `test_only_note` and are never written to any operational database or corpus file.
- `a4_demo_queries.json` — Controlled demo queries across `EQ-PUMP`, `EQ-MOTOR`, and `EQ-COMP` with realistic symptom and operating-condition phrasing, plus a provisional relevance-label template (`review_status: "PENDING_EXPERT_REVIEW"`).

## Deterministic Mock Vector Strategy

- Unit tests reuse `tests/fakes.py` (`HashingBackend`, `InMemoryRepository`, `make_case`, `small_settings`, `DIM = 256`) and a test-only `ControlledMockBackend` (implementing `EmbeddingBackend` with `is_mock = True`).
- For exact similarity ordering and tie-breaking, `ControlledMockBackend` maps each fixture's `target_similarity` $s \in (-1, 1)$ to unit-compatible 256-d vector $[s, \sqrt{1 - s^2}, 0, \dots, 0]$ against query vector $[1, 0, \dots, 0]$, so cosine similarity equals $s$ deterministically without randomness or hash collisions.
- `HashingBackend` is also exercised to verify compatibility with existing token-hashing test doubles.
