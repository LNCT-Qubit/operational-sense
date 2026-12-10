
# AI-Side Revocation Audit

## 1. Findings

### Finding 1: Search eligibility protection
The search query checks the current operational case status, retrieval eligibility and the stored historical status. Cases marked REVOKED are excluded by the eligibility rules.

File: retrieval/repository.py

### Finding 2: Vector cleanup is optional
The withdraw_ineligible() method clears embeddings and related metadata for cases that are no longer eligible. However, this cleanup runs only when ingestion is called with withdraw_ineligible=True.

File: retrieval/ingest.py

### Finding 3: Dry-run skips cleanup
The ingestion process returns before vector withdrawal when dry_run=True.

File: retrieval/ingest.py

### Finding 4: Limited revocation audit details
The ingestion process records an EMBEDDING_RUN entry with summary details. A dedicated revocation event containing the case ID, reason and actor is not implemented in the inspected AI retrieval code.

File: retrieval/repository.py

### Finding 5: No separate cache invalidation found
No dedicated cache invalidation mechanism was found in the inspected AI_Retrieval Python files.

## 2. Proposed Fixes

1. Trigger vector cleanup as part of the revocation workflow instead of relying only on optional ingestion flags.
2. Ensure revoked cases are excluded immediately from strict, relaxed and context retrieval.
3. Record revocation events with case ID, actor, reason and timestamp while preserving audit history.
4. Add tests to verify that revoked cases and their stored vectors cannot reappear in retrieval.
5. Review any future cache or derived-data layer to ensure revocation invalidates stale results.

## 3. Verification Limitation

These findings are based on source-code inspection and existing test references. Live PostgreSQL behaviour and end-to-end immediate revocation have not been independently verified.
