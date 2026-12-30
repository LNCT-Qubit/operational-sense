# Embedding Strategy

Embed approved, normalized text chunks (`symptom-side-v2`) with source metadata and stable identifiers. Avoid including raw criticality scores or diagnostic causes/actions in embedding text by default; expose structured attributes as metadata filters instead.

**Approved Model Decision (Sprint 4 — Task 8.2, ADR-AI-001):**
- **Provider:** `sentence-transformers`
- **Model:** `intfloat/multilingual-e5-small`
- **Model Revision (HF Commit SHA / OD-09):** `614241f622f53c4eeff9890bdc4f31cfecc418b3`
- **Dimension:** `384` (matches `historical_case.embedding vector(384)` in `006_historical_case_vector.sql`)
- **Prefixes:** `"query: "` for search queries, `"passage: "` for stored case documents
- **Normalization & Similarity:** L2-normalised unit vectors; pgvector cosine distance (`<=>`), similarity score `1 - (embedding <=> query)`
- **Provenance:** Model name, `embedding_model_revision` (PR #98 migration `021_sprint4_tier3_approval_and_provenance.sql`), dimension, `embedding_text_sha256`, `embedding_text_version` (`symptom-side-v2`), and `embedded_at` are recorded per row (`014_embedding_metadata.sql`). See `services/AI_Retrieval/embedding_strategy/EMBEDDING_STRATEGY.md` for full details.
