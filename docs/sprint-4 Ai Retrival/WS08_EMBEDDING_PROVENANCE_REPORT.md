# WS-08 Embedding Provenance Report

- **Generated at:** `2026-12-29T18:07:59.347305+00:00`
- **Execution status:** `OK`
- **Organization ID:** `b2a7dce7-b449-4381-ba3b-b520f2c88c2e`
- **Ready for trusted search:** `True`
- **Holds mock vectors:** `False`

## 1. Expected Configuration

| Setting | Value |
|---|---|
| Model | `intfloat/multilingual-e5-small` |
| Model Revision (HF SHA) | `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| Configured Dimension | `384` |
| DB Column Dimension | `384` |
| Query Prefix | `query: ` |
| Document Prefix | `passage: ` |
| Text Builder Version | `symptom-side-v2` |

## 2. Corpus & Vector Counts

| Metric | Count |
|---|---:|
| `total_cases` | 65 |
| `trusted_eligible_cases` | 57 |
| `demo_eligible_cases` | 8 |
| `soft_deleted_cases` | 0 |
| `ineligible_or_revoked_cases` | 0 |
| `historical_rows_with_vector` | 57 |
| `trusted_cases_with_vector` | 57 |
| `trusted_cases_missing_vector` | 0 |

## 3. Vector Provenance Breakdown

| Model / Provenance Signature | Rows |
|---|---:|
| `intfloat/multilingual-e5-small (rev=614241f622f53c4eeff9890bdc4f31cfecc418b3, dim=384, actual=384, ver=symptom-side-v2)` | 57 |

## 4. Anomaly & Compatibility Checks

| Check | Count | Affected Case References |
|---|---:|---|
| `mock_vectors` | 0 | None |
| `wrong_model` | 0 | None |
| `missing_or_mismatched_revision` | 0 | None |
| `wrong_dimension` | 0 | None |
| `missing_provenance` | 0 | None |
| `stale_text_hash` | 0 | None |
| `stale_text_version` | 0 | None |
| `ineligible_with_vector` | 0 | None |
| `deleted_with_vector` | 0 | None |
| `status_drift` | 0 | None |
