"""Live PostgreSQL + pgvector + real-model verification for WS-08 (Tasks 8.5, 8.7, 8.8).

Runs inside ONE transaction per check block that is ROLLED BACK, leaving the database unchanged.
Usage (inside AI_Retrieval Docker container or with live DB + sentence-transformers):
  python -m tools.verify_ws08_live
"""
from __future__ import annotations

import json
import sys
from contextlib import contextmanager

import psycopg

from retrieval import ingest
from retrieval.config import load_settings
from retrieval.consistency import run_consistency_check
from retrieval.db import connect, tenant_connection
from retrieval.embedder import EmbeddingService, to_pgvector_literal
from retrieval.embedding_config import EmbeddingSettings, load_embedding_settings
from retrieval.errors import DimensionMismatchError, MockEmbeddingError
from retrieval.provenance_report import audit_provenance
from retrieval.repository import PostgresRepository
from retrieval.search import search_similar_cases
from tests.fakes import HashingBackend

ORG_B = "c3b8edf8-c550-4492-cb4c-c631a3d99d3f"


@contextmanager
def _superuser_tx(db_settings):
    """Connect as postgres superuser in a single rolled-back transaction (for constraint tests only)."""
    import os
    pg_user = os.getenv("POSTGRES_USER", "postgres")
    pg_pwd = os.getenv("POSTGRES_PASSWORD", "postgres")
    conn = psycopg.connect(
        host=db_settings.host,
        port=db_settings.port,
        dbname=db_settings.dbname,
        user=pg_user,
        password=pg_pwd,
        autocommit=False,
    )
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


def main() -> int:
    db_settings = load_settings()
    emb_settings = load_embedding_settings()
    real_svc = EmbeddingService(emb_settings)
    results: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'} | {name}" + (f" | {detail}" if detail else ""))

    # 1. Task 8.7: Real model + DB consistency
    with tenant_connection(db_settings) as conn:
        repo = PostgresRepository(conn, db_settings.org_id)
        cons = run_consistency_check(real_svc, repo=repo, require_real_model=True)
        check("8.7 real model + DB schema consistency", cons.ok, f"model={cons.model}, dim={cons.dimension}, errors={cons.errors}")
        check("8.7 DB column dimension == 384", repo.get_embedding_column_dimension() == 384)
        check("8.7 embedding_model_revision column present (PR #98 mig 021)",
              repo._has_model_revision_column() and bool(emb_settings.model_revision),
              f"revision={emb_settings.model_revision}")

    # 2. Task 8.8: RLS + eligibility + revocation + soft-delete (rolled back)
    conn_no_tenant = connect(db_settings)
    try:
        visible_no_ctx = conn_no_tenant.execute("SELECT count(*) FROM operational_case").fetchone()[0]
        hist_no_ctx = conn_no_tenant.execute("SELECT count(*) FROM historical_case").fetchone()[0]
        check("8.8 RLS fail-closed without app.current_org_id", visible_no_ctx == 0 and hist_no_ctx == 0)
    finally:
        conn_no_tenant.close()

    with psycopg.connect(
        host=db_settings.host,
        port=db_settings.port,
        dbname=db_settings.dbname,
        user=db_settings.user,
        password=db_settings.password,
        autocommit=False,
    ) as conn:
        conn.execute("SELECT set_config('app.current_org_id', %s, true)", (ORG_B,))
        repo_b = PostgresRepository(conn, ORG_B)
        b_summary = ingest.run_ingestion(repo_b, real_svc, include_demo=False)
        b_search = search_similar_cases(repo_b, real_svc, "pump bearing overheating", include_demo=False)
        b_revs = {
            r[0] for r in conn.execute(
                "SELECT DISTINCT embedding_model_revision FROM historical_case WHERE embedding IS NOT NULL"
            ).fetchall()
        }
        check("8.8 Org B embeds its own verified cases and searches within Org B",
              b_summary.embedded > 0 and len(b_search.results) > 0,
              f"org_b_embedded={b_summary.embedded}")
        check("8.6 Org B stores pinned embedding_model_revision",
              b_revs == {emb_settings.model_revision},
              f"revisions={sorted(str(x) for x in b_revs)}")
        conn.rollback()

    with psycopg.connect(
        host=db_settings.host,
        port=db_settings.port,
        dbname=db_settings.dbname,
        user=db_settings.user,
        password=db_settings.password,
        autocommit=False,
    ) as conn:
        conn.execute("SELECT set_config('app.current_org_id', %s, true)", (db_settings.org_id,))
        repo = PostgresRepository(conn, db_settings.org_id)

        # Pick top search hit, then soft-delete it in rolled-back tx
        top_before = search_similar_cases(repo, real_svc, "pump bearing overheating grinding noise", equipment_class_id="EQ-PUMP")
        target_id = top_before.results[0].case_id
        target_ref = top_before.results[0].case_reference

        conn.execute(
            "UPDATE operational_case SET deleted_at = now() WHERE case_id = %s",
            (target_id,),
        )
        top_after_del = search_similar_cases(repo, real_svc, "pump bearing overheating grinding noise", equipment_class_id="EQ-PUMP")
        check("8.8 soft-deleted case immediately excluded from search",
              target_ref not in [r.case_reference for r in top_after_del.results],
              f"excluded={target_ref}")

        withdrawn = repo.withdraw_ineligible(include_demo=False)
        cleared_rev = conn.execute(
            "SELECT embedding_model_revision FROM historical_case WHERE case_id = %s",
            (target_id,),
        ).fetchone()[0]
        check("8.8 withdraw_ineligible clears soft-deleted vector and revision",
              withdrawn == 1 and cleared_rev is None,
              f"withdrawn={withdrawn}, embedding_model_revision={cleared_rev}")
        conn.rollback()

    # 3. Task 8.5: NULL, wrong model, wrong dimension, stale text hash, mock protection
    with psycopg.connect(
        host=db_settings.host,
        port=db_settings.port,
        dbname=db_settings.dbname,
        user=db_settings.user,
        password=db_settings.password,
        autocommit=False,
    ) as conn:
        conn.execute("SELECT set_config('app.current_org_id', %s, true)", (db_settings.org_id,))
        repo = PostgresRepository(conn, db_settings.org_id)

        # 8.5a: Mock vectors refused by PostgresRepository
        mock_svc = EmbeddingService(
            EmbeddingSettings(provider="fake", model="fake-hashing-384", dimension=384),
            backend=HashingBackend(384),
        )
        try:
            ingest.run_ingestion(repo, mock_svc)
            check("8.5 mock vectors refused by PostgresRepository", False)
        except MockEmbeddingError:
            check("8.5 mock vectors refused by PostgresRepository", True)

        # 8.5b: Dimension mismatch refused before DB query/write
        wrong_dim_svc = EmbeddingService(
            EmbeddingSettings(provider="sentence-transformers", model="other/256", dimension=256),
            backend=HashingBackend(256),
        )
        wrong_dim_svc.backend.is_mock = False
        try:
            search_similar_cases(repo, wrong_dim_svc, "pump bearing hot")
            check("8.5 DimensionMismatchError raised on wrong dimension", False)
        except DimensionMismatchError:
            check("8.5 DimensionMismatchError raised on wrong dimension", True)

        # Pick 4 verified cases to simulate NULL, wrong model, stale text hash, and mismatched revision inside rolled-back tx
        sample_rows = conn.execute(
            "SELECT case_id, case_reference FROM operational_case "
            "WHERE case_status = 'VERIFIED' AND retrieval_eligibility = 'eligible' AND deleted_at IS NULL "
            "ORDER BY case_reference LIMIT 4"
        ).fetchall()
        id_null, ref_null = str(sample_rows[0][0]), sample_rows[0][1]
        id_model, ref_model = str(sample_rows[1][0]), sample_rows[1][1]
        id_hash, ref_hash = str(sample_rows[2][0]), sample_rows[2][1]
        id_rev, ref_rev = str(sample_rows[3][0]), sample_rows[3][1]

        # NULL embedding
        conn.execute(
            "UPDATE historical_case SET embedding = NULL, embedding_model = NULL, embedding_model_revision = NULL, "
            "embedding_dimension = NULL, embedding_text_sha256 = NULL, embedding_text_version = NULL, embedded_at = NULL "
            "WHERE case_id = %s",
            (id_null,),
        )
        # Wrong model
        conn.execute(
            "UPDATE historical_case SET embedding_model = 'legacy/other-model-v1' WHERE case_id = %s",
            (id_model,),
        )
        # Stale text hash + old text version
        conn.execute(
            "UPDATE historical_case SET embedding_text_sha256 = 'stale-hash-0000', embedding_text_version = 'symptom-side-v1' "
            "WHERE case_id = %s",
            (id_hash,),
        )
        # Mismatched model revision SHA
        conn.execute(
            "UPDATE historical_case SET embedding_model_revision = '0000000000000000000000000000000000000000' "
            "WHERE case_id = %s",
            (id_rev,),
        )

        # Audit detects all anomalies
        audit = audit_provenance(repo, emb_settings, organization_id=db_settings.org_id)
        check("8.5 audit detects NULL + wrong_model + stale_hash + wrong_revision",
              audit["counts"]["trusted_cases_missing_vector"] == 1
              and audit["anomalies"]["wrong_model"] == [ref_model]
              and audit["anomalies"]["stale_text_hash"] == [ref_hash]
              and audit["anomalies"]["stale_text_version"] == [ref_hash]
              and audit["anomalies"]["missing_or_mismatched_revision"] == [ref_rev],
              f"missing={audit['counts']['trusted_cases_missing_vector']}, wrong_model={audit['anomalies']['wrong_model']}, "
              f"stale={audit['anomalies']['stale_text_hash']}, wrong_rev={audit['anomalies']['missing_or_mismatched_revision']}")

        # Search excludes wrong_model and NULL
        found_refs = {
            r["case_reference"]
            for r in repo.search(
                to_pgvector_literal(real_svc.embed_query("pump")),
                include_demo=False,
                limit=100,
                embedding_model=real_svc.model_name,
                embedding_dimension=real_svc.dimension,
            )
        }
        check("8.5 search excludes NULL and wrong-model vectors",
              ref_null not in found_refs and ref_model not in found_refs)

        # Re-ingestion repairs all 4 (2 stale_replaced: wrong_model + stale_hash; revision updated on re-upsert)
        repair = ingest.run_ingestion(repo, real_svc, withdraw_ineligible=True)
        repaired_rev = conn.execute(
            "SELECT embedding_model_revision FROM historical_case WHERE case_id = %s",
            (id_rev,),
        ).fetchone()[0]
        check("8.5 re-ingestion repairs NULL, wrong_model, stale_hash, and wrong_revision",
              repair.embedded == 57 and repair.stale_replaced == 2 and repaired_rev == emb_settings.model_revision,
              f"embedded={repair.embedded}, stale_replaced={repair.stale_replaced}, repaired_rev={repaired_rev}")
        conn.rollback()

    # 4. DB constraint checks (chk_embedding_not_mock, vector(384), chk_embedding_has_provenance)
    with _superuser_tx(db_settings) as sconn:
        cid = sconn.execute("SELECT case_id FROM operational_case ORDER BY case_reference LIMIT 1").fetchone()[0]
        vec384 = "[" + ",".join(["0.05"] * 384) + "]"
        vec256 = "[" + ",".join(["0.05"] * 256) + "]"

        def _fails_with(sql: str, params: tuple, needle: str) -> bool:
            sconn.execute("SAVEPOINT sp")
            try:
                sconn.execute(sql, params)
                sconn.execute("ROLLBACK TO sp")
                return False
            except psycopg.Error as exc:
                sconn.execute("ROLLBACK TO sp")
                return needle.lower() in str(exc).lower()

        check("8.5 DB constraint chk_embedding_not_mock rejects mock model",
              _fails_with(
                  "UPDATE historical_case SET embedding_model = %s WHERE case_id = %s",
                  ("fake-hashing-384", cid),
                  "chk_embedding_not_mock",
              ))
        check("8.5 DB column vector(384) rejects 256-d vector",
              _fails_with(
                  "UPDATE historical_case SET embedding = %s::vector, embedding_dimension = 256 WHERE case_id = %s",
                  (vec256, cid),
                  "384",
              ))
        check("8.5 DB constraint chk_embedding_has_provenance rejects mismatched embedding_dimension",
              _fails_with(
                  "UPDATE historical_case SET embedding = %s::vector, embedding_dimension = 256 WHERE case_id = %s",
                  (vec384, cid),
                  "chk_embedding_has_provenance",
              ))

    all_pass = all(r["result"] == "PASS" for r in results)
    print(json.dumps({"all_pass": all_pass, "passed": sum(r["result"] == "PASS" for r in results), "total": len(results)}, indent=2))
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
