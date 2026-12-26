"""Internal HTTP bridge for Sprint 3/4 hybrid retrieval, single-case embedding, and guided next-check.

Run from ``services/AI_Retrieval``::

    python -m retrieval.server

Uses only Python's standard library HTTP server (mirroring ``services/ai-engine/app/transcription/server.py``):
* ``GET  /health``                         -> 200 readiness/model status (never eagerly loads the model)
* ``POST /internal/retrieval/search``      -> Stage 1 RLS+ISO14224+Quarantine filter + Stage 2 vector/FTS ranking
* ``POST /internal/retrieval/embed-case``  -> Embeds one verified case into ``historical_case``
* ``POST /internal/retrieval/next-check``  -> Suggests one Tier 1->2->3 falsification check

Security:
* Optional ``RETRIEVAL_INTERNAL_TOKEN`` verified in constant time via ``X-Internal-Token``.
* Every DB call opens a transaction-local RLS context for the validated ``organization_id`` UUID.
* Never exposes stack traces, credentials, SQL text, or diagnostic probability percentages.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import threading
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping, Optional, Sequence

from . import eligibility
from .config import ServerSettings, Settings, load_server_settings
from .db import tenant_connection
from .embedder import EmbeddingService, to_pgvector_literal, validate_query
from .embedding_config import EmbeddingSettings, load_embedding_settings
from .errors import RetrievalError
from .ingest import embed_single_case
from .next_check import suggest_next_check
from .ranking import rank_eligible_candidates
from .relaxed_lane import decide_relaxed_lane
from .repository import PostgresRepository

logger = logging.getLogger("retrieval.server")

MAX_BODY_BYTES = 128 * 1024
SAFETY_NOTICE = (
    "Similarity ≠ Diagnosis. These verified historical cases resemble your observation "
    "on available signals. Perform physical checks to confirm."
)

_STRENGTH_ORDER = {"Strong": 3, "Moderate": 2, "Limited": 1, "No evidence": 0}


def compute_evidence_strength(confirmed_count: int, rejected_count: int) -> str:
    total = confirmed_count + rejected_count
    ratio = (confirmed_count / total) if total > 0 else 0.0
    if confirmed_count >= 15 and ratio >= 0.80:
        return "Strong"
    if confirmed_count >= 7 and ratio >= 0.70:
        return "Moderate"
    if confirmed_count >= 1:
        return "Limited"
    return "No evidence"


def detect_collision(cases: Sequence[Mapping[str, Any]]) -> bool:
    if len(cases) < 2:
        return False
    causes: set[str] = set()
    clusters: dict[str, int] = {}
    for c in cases:
        cause = str(c.get("confirmed_cause") or c.get("primary_suspected_cause") or "").strip().lower()
        if cause:
            causes.add(cause)
        cid = c.get("collision_cluster_id")
        if cid:
            key = str(cid)
            clusters[key] = clusters.get(key, 0) + 1
    return len(causes) >= 2 or any(cnt >= 2 for cnt in clusters.values())


def _parse_uuid(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field_name} must be a valid UUID")
    try:
        return str(uuid.UUID(raw.strip()))
    except ValueError:
        raise ValueError(f"{field_name} must be a valid UUID") from None


def _default_repo_factory(db_settings: Settings) -> Callable[[str], Any]:
    @contextmanager
    def _open_repo(org_id: str):
        with tenant_connection(db_settings, org_id=org_id) as conn:
            yield PostgresRepository(conn, org_id)

    return _open_repo


class RetrievalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        db_settings: Optional[Settings] = None,
        emb_settings: Optional[EmbeddingSettings] = None,
        internal_token: Optional[str] = None,
        embedding_service: Optional[EmbeddingService] = None,
        repo_factory: Optional[Callable[[str], Any]] = None,
    ) -> None:
        self.db_settings = db_settings
        self.emb_settings = emb_settings or load_embedding_settings(load_env_file=False)
        self.internal_token = internal_token or None
        self._service = embedding_service
        self._repo_factory = repo_factory or (_default_repo_factory(db_settings) if db_settings else None)
        self.model_lock = threading.Lock()
        super().__init__(address, _Handler)

    def is_model_loaded(self) -> bool:
        if self._service is None:
            return False
        backend = self._service.backend
        if hasattr(backend, "_model"):
            return getattr(backend, "_model") is not None
        return True

    def get_service(self) -> EmbeddingService:
        if self._service is None:
            with self.model_lock:
                if self._service is None:
                    self._service = EmbeddingService(self.emb_settings)
        return self._service

    @contextmanager
    def open_repo(self, org_id: str):
        if self._repo_factory is None:
            raise RuntimeError("Database repository is not configured.")
        with self._repo_factory(org_id) as repo:
            yield repo


class _Handler(BaseHTTPRequestHandler):
    server: RetrievalHTTPServer
    protocol_version = "HTTP/1.1"
    server_version = "opsense-retrieval"
    sys_version = ""

    def _send(self, status: int, payload: dict, *, close: bool = False) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if close:
            self.close_connection = True
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, code: str, message: str, *, close: bool = False) -> None:
        self._send(status, {"error": {"code": code, "message": message}}, close=close)

    def _drain_small_body(self, cap: int = 65536) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        if 0 < length <= cap:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.debug("%s %s", self.command, self.path.split("?")[0])

    def _read_json_body(self) -> Optional[dict]:
        token = self.server.internal_token
        if token and not hmac.compare_digest(self.headers.get("X-Internal-Token", ""), token):
            self._drain_small_body()
            self._error(401, "UNAUTHORIZED", "Missing or invalid internal token", close=True)
            return None

        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._error(411, "LENGTH_REQUIRED", "Content-Length is required", close=True)
            return None
        if length < 0 or length > MAX_BODY_BYTES:
            self._drain_small_body()
            self._error(413, "PAYLOAD_TOO_LARGE", "Request body is too large", close=True)
            return None
        try:
            body = json.loads(self.rfile.read(length) or b"null")
        except (ValueError, UnicodeDecodeError):
            self._error(400, "INVALID_JSON", "Body must be valid JSON")
            return None
        if not isinstance(body, dict):
            self._error(400, "INVALID_BODY", "Body must be a JSON object")
            return None
        return body

    def do_GET(self) -> None:  # noqa: N802
        route = self.path.split("?")[0]
        if route == "/health":
            self._send(
                200,
                {
                    "status": "ok",
                    "service": "operational-sense-retrieval",
                    "embedding_model": self.server.emb_settings.model,
                    "dimension": self.server.emb_settings.dimension,
                    "model_loaded": self.server.is_model_loaded(),
                },
            )
        else:
            self._error(404, "NOT_FOUND", "No such route")

    def do_POST(self) -> None:  # noqa: N802
        route = self.path.split("?")[0]
        if route not in (
            "/internal/retrieval/search",
            "/internal/retrieval/embed-case",
            "/internal/retrieval/next-check",
        ):
            self._drain_small_body()
            self._error(404, "NOT_FOUND", "No such route", close=True)
            return

        body = self._read_json_body()
        if body is None:
            return

        try:
            org_id = _parse_uuid(body.get("organization_id"), "organization_id")
        except ValueError as exc:
            self._error(400, "INVALID_BODY", str(exc))
            return

        try:
            if route == "/internal/retrieval/search":
                self._handle_search(org_id, body)
            elif route == "/internal/retrieval/embed-case":
                self._handle_embed_case(org_id, body)
            else:
                self._handle_next_check(org_id, body)
        except ValueError as exc:
            self._error(400, "INVALID_BODY", str(exc))
        except RetrievalError as exc:
            self._error(400, "RETRIEVAL_ERROR", str(exc))
        except Exception:
            logger.exception("internal retrieval handler failed")
            self._error(500, "INTERNAL_ERROR", "Retrieval operation failed")

    # -- route handlers -----------------------------------------------------------------------------
    def _handle_search(self, org_id: str, body: dict) -> None:
        raw_query = body.get("query")
        if not isinstance(raw_query, str) or not raw_query.strip():
            raise ValueError("query is required and must be a non-empty string")

        equipment_class_id = body.get("equipment_class_id")
        if equipment_class_id is not None:
            if not isinstance(equipment_class_id, str) or not equipment_class_id.strip():
                raise ValueError("equipment_class_id must be a non-empty string")
            equipment_class_id = equipment_class_id.strip()

        subsystem_id = body.get("subsystem_id")
        if subsystem_id is not None:
            if isinstance(subsystem_id, bool) or not isinstance(subsystem_id, int) or subsystem_id < 1:
                raise ValueError("subsystem_id must be a positive integer")

        equipment_model_id = body.get("equipment_model_id")
        if equipment_model_id is not None:
            equipment_model_id = _parse_uuid(equipment_model_id, "equipment_model_id")

        top_k = body.get("top_k", 3)
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        top_k = min(top_k, 10)

        include_relaxed = bool(body.get("include_relaxed", True))
        include_steps = bool(body.get("include_steps", False))
        mode = str(body.get("mode") or "hybrid").strip().lower()
        if mode not in ("hybrid", "keyword_baseline"):
            raise ValueError("mode must be 'hybrid' or 'keyword_baseline'")

        service = None if mode == "keyword_baseline" else self.server.get_service()
        cleaned = validate_query(raw_query, self.server.emb_settings.max_query_chars)

        with self.server.open_repo(org_id) as repo:
            if mode == "keyword_baseline":
                raw_strict = repo.search_keyword_fts(
                    cleaned,
                    include_demo=False,
                    limit=top_k,
                    equipment_class_id=equipment_class_id,
                    subsystem_id=subsystem_id,
                    equipment_model_id=equipment_model_id,
                )
            else:
                assert service is not None
                if service.is_mock and not getattr(repo, "ALLOWS_MOCK_VECTORS", False):
                    service.require_real("searching a real database")
                query_lit = to_pgvector_literal(service.embed_query(cleaned))
                raw_strict = repo.search(
                    query_lit,
                    include_demo=False,
                    limit=top_k,
                    equipment_class_id=equipment_class_id,
                    subsystem_id=subsystem_id,
                    equipment_model_id=equipment_model_id,
                    embedding_model=service.model_name,
                    embedding_dimension=service.dimension,
                )

            min_sim = None if mode == "keyword_baseline" else self.server.emb_settings.min_similarity
            strict_eligible = [
                r
                for r in raw_strict
                if eligibility.evidence_level(r.get("case_status"), r.get("retrieval_eligibility"), include_demo=False)
                == eligibility.TRUSTED
                and (min_sim is None or float(r.get("similarity") or 0.0) >= min_sim)
            ]
            strict_ranked = rank_eligible_candidates(strict_eligible)[:top_k]

            strict_for_gate = min(len(strict_ranked), 3)
            lane = decide_relaxed_lane(
                strict_count=strict_for_gate,
                equipment_present=bool(equipment_class_id),
                subsystem_present=(subsystem_id is not None),
                same_tenant=True,
                verified=True,
                revoked=False,
            )

            relaxed_ranked: list[dict[str, Any]] = []
            if include_relaxed and lane.enabled and len(strict_ranked) < top_k and subsystem_id is not None:
                seen_ids = {str(r["case_id"]) for r in strict_ranked}
                if mode == "keyword_baseline":
                    raw_relaxed = repo.search_keyword_fts(
                        cleaned,
                        include_demo=False,
                        limit=top_k,
                        equipment_class_id=equipment_class_id,
                        subsystem_id=None,
                        equipment_model_id=equipment_model_id,
                    )
                else:
                    assert service is not None
                    raw_relaxed = repo.search(
                        query_lit,
                        include_demo=False,
                        limit=top_k,
                        equipment_class_id=equipment_class_id,
                        subsystem_id=None,
                        equipment_model_id=equipment_model_id,
                        embedding_model=service.model_name,
                        embedding_dimension=service.dimension,
                    )
                relaxed_eligible = [
                    r
                    for r in raw_relaxed
                    if str(r["case_id"]) not in seen_ids
                    and eligibility.evidence_level(
                        r.get("case_status"), r.get("retrieval_eligibility"), include_demo=False
                    )
                    == eligibility.TRUSTED
                    and (min_sim is None or float(r.get("similarity") or 0.0) >= min_sim)
                ]
                relaxed_ranked = rank_eligible_candidates(relaxed_eligible)[: max(0, top_k - len(strict_ranked))]

            steps_map: dict[str, list[dict]] = {}
            combined = [(r, False) for r in strict_ranked] + [(r, True) for r in relaxed_ranked]
            if include_steps and combined:
                steps_map = repo.fetch_steps([r["case_id"] for r, _ in combined])

        matches: list[dict[str, Any]] = []
        best_strength = "No evidence"
        for idx, (row, is_relaxed) in enumerate(combined, start=1):
            confirmed = int(row.get("confirmed_count") or 0)
            rejected = int(row.get("rejected_count") or 0)
            strength = compute_evidence_strength(confirmed, rejected)
            if _STRENGTH_ORDER[strength] > _STRENGTH_ORDER[best_strength]:
                best_strength = strength
            entry: dict[str, Any] = {
                "rank": idx,
                "case_id": str(row["case_id"]),
                "case_reference": row.get("case_reference"),
                "similarity_score": round(float(row.get("similarity") or 0.0), 6),
                "equipment_class_id": row.get("equipment_class_id"),
                "subsystem_id": row.get("subsystem_id"),
                "model_designation": row.get("model_designation"),
                "component_name": row.get("component_name"),
                "symptom_text": row.get("symptom_text"),
                "primary_suspected_cause": row.get("primary_suspected_cause"),
                "confirmed_cause": row.get("confirmed_cause"),
                "corrective_action_text": row.get("corrective_action_text"),
                "confirmed_count": confirmed,
                "rejected_count": rejected,
                "collision_cluster_id": row.get("collision_cluster_id"),
                "evidence_strength": strength,
                "relaxed": is_relaxed,
                "informational_only": is_relaxed and lane.informational_only,
            }
            if include_steps:
                entry["diagnostic_steps"] = steps_map.get(str(row["case_id"]), [])
            matches.append(entry)

        self._send(
            200,
            {
                "matches": matches,
                "strict_count": len(strict_ranked),
                "relaxed": len(relaxed_ranked) > 0,
                "relaxed_enabled": lane.enabled,
                "relaxed_warning_required": lane.warning_required,
                "no_evidence": len(matches) == 0,
                "evidence_strength": best_strength,
                "collision_detected": detect_collision([r for r, _ in combined]),
                "mode": mode,
                "notice": SAFETY_NOTICE,
            },
        )

    def _handle_embed_case(self, org_id: str, body: dict) -> None:
        case_id = _parse_uuid(body.get("case_id"), "case_id")
        service = self.server.get_service()
        with self.server.open_repo(org_id) as repo:
            result = embed_single_case(repo, service, case_id)
        self._send(200, result)

    def _handle_next_check(self, org_id: str, body: dict) -> None:
        raw_ids = body.get("matched_case_ids")
        if raw_ids is None and body.get("case_id") is not None:
            raw_ids = [body.get("case_id")]
        if raw_ids is None:
            raw_ids = []
        if not isinstance(raw_ids, list):
            raise ValueError("matched_case_ids must be a list of UUIDs")
        case_ids = [_parse_uuid(cid, "matched_case_ids[]") for cid in raw_ids]

        completed_steps = body.get("completed_steps")
        if completed_steps is None:
            completed_steps = body.get("prior_steps", [])
        if not isinstance(completed_steps, list):
            raise ValueError("completed_steps must be a list")

        with self.server.open_repo(org_id) as repo:
            matched_cases = repo.fetch_cases_by_ids(case_ids, include_demo=False) if case_ids else []
            steps_by_case = repo.fetch_steps([c["case_id"] for c in matched_cases]) if matched_cases else {}

        # Preserve caller rank ordering
        by_id = {str(c["case_id"]): c for c in matched_cases}
        ordered_cases = [by_id[cid] for cid in case_ids if cid in by_id]

        # If caller supplied Backend-style candidate_checks when matched_cases had no DB steps yet
        if ordered_cases and isinstance(body.get("candidate_checks"), list):
            for cid in case_ids:
                if cid in by_id and not steps_by_case.get(cid):
                    steps_by_case[cid] = body["candidate_checks"]

        proposal = suggest_next_check(ordered_cases, steps_by_case, completed_steps)
        self._send(200, proposal)


def make_server(host: str, port: int, **kwargs: Any) -> RetrievalHTTPServer:
    return RetrievalHTTPServer((host, port), **kwargs)


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    cfg: ServerSettings = load_server_settings()
    emb_cfg: EmbeddingSettings = load_embedding_settings(load_env_file=False)
    if not cfg.internal_token and cfg.host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning("listening on %s without RETRIEVAL_INTERNAL_TOKEN", cfg.host)

    srv = make_server(
        cfg.host,
        cfg.port,
        db_settings=cfg.db,
        emb_settings=emb_cfg,
        internal_token=cfg.internal_token,
    )
    logger.info(
        "retrieval service listening on %s:%s (model=%s, dim=%s, auth=%s)",
        cfg.host,
        cfg.port,
        emb_cfg.model,
        emb_cfg.dimension,
        "enabled" if cfg.internal_token else "disabled",
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
