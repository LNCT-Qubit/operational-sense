# Decision Log

| ID | Decision / proposal | Status | Notes |
|---|---|---|---|
| ADR-DOM-001 | Criticality is assessed at asset-instance level | Proposed baseline | Reconfirm with domain and backend reviewers |
| ADR-DOM-002 | Case severity is separate from asset criticality | Proposed baseline | Must remain separate in schema and retrieval |
| ADR-DOM-003 | Five-factor weights are 30/25/15/15/15 | Draft, not approved | Site calibration required |
| ADR-DOM-004 | Index = weighted score × 20 | Draft, not approved | Deterministic calculation |
| ADR-DOM-005 | Numeric criticality scores stay out of embedding text by default | Proposed | Use structured metadata filters |
| ADR-AI-001 | Embedding model `intfloat/multilingual-e5-small` (384-d, `sentence-transformers`, `query: `/`passage: ` prefixes, L2-normalised, `symptom-side-v2`, HF revision SHA `614241f622f53c4eeff9890bdc4f31cfecc418b3`) | Approved (Sprint 4, Task 8.2; revision pinned for OD-09) | Confirmed by team lead; matches `historical_case.embedding vector(384)` and PR #98 migration 021 `embedding_model_revision`; live inference verified in Docker (`opsense-ai-retrieval:cpu`) |
