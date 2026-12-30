"""Sprint 4 WS-10.7 Gate G3 freeze readiness validator & manifest builder.

Enforces ``Master Plan v3.1`` §13 (Gate G3, p. 13), ``EV-01``/``EV-05`` (p. 18), and
``WS-10.1`` §16:
  * Captures exact SHA-256 hashes of protocol, query bank, corpus snapshot, adjudicated labels,
    scoring code, retrieval config, and ordered SQL migrations (addressing DR-09 / F-10).
  * Strictly REFUSES to create an official ``G3_FROZEN`` manifest if any approval (``OD-05``,
    ``OD-06``, ``OD-07``, ``OD-17``), shared ``WS-03`` DB verification, or dual-labeller +
    third-reviewer adjudication is missing or still marked DRAFT/PROVISIONAL.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .embedding_config import DEFAULT_DIMENSION, DEFAULT_MODEL
from .errors import RetrievalError
from .text_builder import TEXT_BUILDER_VERSION
from .ws10_4a_labeling import (
    AI_RETRIEVAL_ROOT,
    DEFAULT_CORPUS_SNAPSHOT_PATH,
    DEFAULT_LABELS_PATH,
    DEFAULT_QUERY_BANK_PATH,
    DEFAULT_WS10_1_DOC,
    LabelingValidationError,
    REPO_ROOT,
    canonical_sha256,
    sha256_file,
    validate_corpus_snapshot,
)
from .ws10_5_adjudication import AdjudicationError, validate_adjudicated_bundle
from .ws10_query_bank_audit import audit_query_bank


class FreezeGateError(RetrievalError, ValueError):
    """Raised when Gate G3 freeze preconditions are unsatisfied."""


def _git_head_sha(repo_root: Path = REPO_ROOT) -> Optional[str]:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except OSError:
        pass
    return None


def collect_ordered_migration_hashes(migrations_dir: Optional[Path] = None) -> list[dict[str, str]]:
    """Return ordered list + SHA-256 of top-level SQL migrations (addresses DR-09 / F-10)."""
    mdir = migrations_dir or (REPO_ROOT / "database" / "migrations")
    if not mdir.is_dir():
        return []
    out: list[dict[str, str]] = []
    for p in sorted(mdir.glob("*.sql")):
        out.append({
            "filename": p.name,
            "sha256": sha256_file(p),
        })
    return out


def _is_draft_status(val: object) -> bool:
    s = str(val or "").upper()
    return (not s) or ("DRAFT" in s) or ("PROVISIONAL" in s) or ("NOT_FROZEN" in s) or ("PENDING" in s)


_UNPINNED_REVISIONS = frozenset({"unpinned", "unknown", "tbd", "none", "pending", "latest", "main", "master"})


def _normalize_model_revision(rev: Optional[str]) -> Optional[str]:
    if rev is None or not isinstance(rev, str):
        return None
    cleaned = rev.strip()
    if not cleaned or cleaned.lower() in _UNPINNED_REVISIONS:
        return None
    return cleaned


def check_g3_readiness(
    *,
    protocol_path: Path = DEFAULT_WS10_1_DOC,
    query_bank_path: Path = DEFAULT_QUERY_BANK_PATH,
    corpus_snapshot_path: Path = DEFAULT_CORPUS_SNAPSHOT_PATH,
    adjudicated_labels_path: Optional[Path] = None,
    scoring_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "sprint4_scoring.py",
    adapter_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_6_runner_adapter.py",
    labeling_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_4a_labeling.py",
    adjudication_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_5_adjudication.py",
    query_bank_audit_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_query_bank_audit.py",
    approvals: Optional[Mapping[str, bool]] = None,
    shared_ws03_verified: bool = False,
    baseline_sql_locked: bool = False,
    baseline_sql_path: Optional[Path] = None,
    embedding_model_revision: Optional[str] = None,
    primary_mrr_k: int = 3,
    tie_break_rule: str = "case_reference",
    top_k_depth: int = 10,
    protocol_status_override: Optional[str] = None,
    migrations_dir: Optional[Path] = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    """Evaluate Gate G3 preconditions without mutating any state or fabricating approvals."""
    approvals = dict(approvals or {})
    blockers: list[str] = []

    required_ods = ("OD-05", "OD-06", "OD-07", "OD-17")
    for od in required_ods:
        if not approvals.get(od, False):
            blockers.append(f"Open decision {od} is not formally approved.")

    pinned_rev = _normalize_model_revision(embedding_model_revision)
    if pinned_rev is None:
        blockers.append(
            "OD-09 / EV-05 embedding model revision is not pinned to a concrete revision hash (obtain actual HF revision from Udit / WS-08 provenance)."
        )

    if not shared_ws03_verified:
        blockers.append("Shared WS-03 primary database & WS-08 vector parity not verified.")
    if not baseline_sql_locked:
        blockers.append("WS-11.1 FTS baseline SQL (OD-05) not locked.")
    if baseline_sql_path is not None and not Path(baseline_sql_path).is_file():
        blockers.append(f"Missing baseline SQL artifact 'baseline_sql': {baseline_sql_path}")
    if primary_mrr_k not in (3, 10):
        blockers.append(f"Unsupported primary_mrr_k={primary_mrr_k!r}; expected 3 or 10.")
    min_k_depth = primary_mrr_k if primary_mrr_k in (3, 10) else 1
    if isinstance(top_k_depth, bool) or not isinstance(top_k_depth, int) or top_k_depth < min_k_depth:
        blockers.append(
            f"Unsupported top_k_depth={top_k_depth!r}; expected integer >= primary_mrr_k ({min_k_depth})."
        )
    if tie_break_rule not in ("case_reference", "case_id"):
        blockers.append(f"Unsupported tie_break_rule={tie_break_rule!r}; expected 'case_reference' or 'case_id'.")

    artifacts: dict[str, Any] = {}
    for name, path in (
        ("protocol_doc", protocol_path),
        ("query_bank", query_bank_path),
        ("corpus_snapshot", corpus_snapshot_path),
        ("query_bank_audit_module", query_bank_audit_path),
        ("labeling_module", labeling_path),
        ("adjudication_module", adjudication_path),
        ("scoring_module", scoring_path),
        ("scoring_adapter", adapter_path),
    ):
        p = Path(path)
        if not p.is_file():
            blockers.append(f"Missing required artifact '{name}': {p}")
        else:
            artifacts[name] = {"path": str(p), "sha256": sha256_file(p)}

    if baseline_sql_path is not None and Path(baseline_sql_path).is_file():
        bp = Path(baseline_sql_path)
        artifacts["baseline_sql"] = {"path": str(bp), "sha256": sha256_file(bp)}
        sql_hdr = bp.read_text(encoding="utf-8")[:1500].upper()
        if any(tok in sql_hdr for tok in ("DRAFT", "NOT FROZEN", "NOT YET RATIFIED", "PROPOSED FOR OD-05", "PROPOSED_PENDING_OD05")):
            blockers.append(f"Baseline SQL artifact '{bp.name}' is still marked DRAFT / PROPOSED / NOT YET RATIFIED.")

    # Check protocol draft marker
    if Path(protocol_path).is_file():
        if protocol_status_override is not None:
            if _is_draft_status(protocol_status_override):
                blockers.append(f"Protocol status is non-final: {protocol_status_override!r}.")
        else:
            proto_txt = Path(protocol_path).read_text(encoding="utf-8")
            if "DRAFT" in proto_txt[:1200].upper() or "NOT FROZEN" in proto_txt[:1200].upper():
                blockers.append("WS-10.1_Evaluation_Protocol.md is still marked DRAFT / NOT FROZEN.")

    # Check query bank & corpus snapshot status
    qb_data = None
    if Path(query_bank_path).is_file():
        qb_data = json.loads(Path(query_bank_path).read_text(encoding="utf-8"))
        if _is_draft_status(qb_data.get("approval_status")):
            blockers.append(f"Query bank approval_status is {qb_data.get('approval_status')!r}.")

    cs_data = None
    if Path(corpus_snapshot_path).is_file():
        cs_data = json.loads(Path(corpus_snapshot_path).read_text(encoding="utf-8"))
        if _is_draft_status(cs_data.get("approval_status")):
            blockers.append(f"Corpus snapshot approval_status is {cs_data.get('approval_status')!r}.")
        try:
            validate_corpus_snapshot(cs_data, require_domain4_metadata=True)
        except LabelingValidationError as exc:
            blockers.append(f"Corpus snapshot failed Domain 4 WS-06 lifecycle/provenance check: {exc}")

    if qb_data and cs_data:
        qb_audit = audit_query_bank(qb_data, cs_data)
        if not qb_audit["clean_for_od07_review"]:
            blockers.append("Query bank failed structural/leakage audit (clean_for_od07_review=False).")

    # Check adjudicated labels (WS-10.5)
    adj_data = None
    if adjudicated_labels_path is None or not Path(adjudicated_labels_path).is_file():
        blockers.append("WS-10.5 adjudicated labels artifact is missing (requires WS-10.4a + WS-10.4b + third reviewer).")
    else:
        adj_p = Path(adjudicated_labels_path)
        adj_data = json.loads(adj_p.read_text(encoding="utf-8"))
        artifacts["adjudicated_labels"] = {"path": str(adj_p), "sha256": sha256_file(adj_p)}
        if not adj_data.get("ready_for_g3_freeze"):
            blockers.append("WS-10.5 adjudicated labels report ready_for_g3_freeze=False.")
        if _is_draft_status(adj_data.get("approval_status")):
            blockers.append(f"Adjudicated labels approval_status is {adj_data.get('approval_status')!r}.")
        if qb_data and cs_data:
            try:
                validate_adjudicated_bundle(
                    adj_data,
                    query_bank=qb_data,
                    corpus_snapshot=cs_data,
                    require_ready_for_g3=True,
                )
            except AdjudicationError as exc:
                blockers.append(f"WS-10.5 adjudicated labels validation failed: {exc}")

    return {
        "g3_ready": len(blockers) == 0,
        "blockers": blockers,
        "approvals": {od: bool(approvals.get(od, False)) for od in required_ods},
        "od09_revision_pinned": pinned_rev is not None,
        "shared_ws03_verified": shared_ws03_verified,
        "baseline_sql_locked": baseline_sql_locked,
        "environment": {
            "git_commit_sha": _git_head_sha(repo_root),
            "embedding_model": DEFAULT_MODEL,
            "embedding_model_revision": pinned_rev,
            "embedding_dimension": DEFAULT_DIMENSION,
            "text_builder_version": TEXT_BUILDER_VERSION,
            "primary_mrr_k": primary_mrr_k,
            "tie_break_rule": tie_break_rule,
            "top_k_depth": max(top_k_depth, primary_mrr_k),
            "ordered_migrations": collect_ordered_migration_hashes(migrations_dir),
        },
        "artifacts": artifacts,
    }


def build_g3_freeze_manifest(
    *,
    protocol_path: Path = DEFAULT_WS10_1_DOC,
    query_bank_path: Path = DEFAULT_QUERY_BANK_PATH,
    corpus_snapshot_path: Path = DEFAULT_CORPUS_SNAPSHOT_PATH,
    adjudicated_labels_path: Optional[Path] = None,
    scoring_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "sprint4_scoring.py",
    adapter_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_6_runner_adapter.py",
    labeling_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_4a_labeling.py",
    adjudication_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_5_adjudication.py",
    query_bank_audit_path: Path = AI_RETRIEVAL_ROOT / "retrieval" / "ws10_query_bank_audit.py",
    approvals: Optional[Mapping[str, bool]] = None,
    shared_ws03_verified: bool = False,
    baseline_sql_locked: bool = False,
    baseline_sql_path: Optional[Path] = None,
    embedding_model_revision: Optional[str] = None,
    primary_mrr_k: int = 3,
    tie_break_rule: str = "case_reference",
    top_k_depth: int = 10,
    protocol_status_override: Optional[str] = None,
    migrations_dir: Optional[Path] = None,
    repo_root: Path = REPO_ROOT,
    timestamp_utc: Optional[str] = None,
) -> dict[str, Any]:
    """Produce a Gate G3 freeze manifest ONLY when every prerequisite passes."""
    readiness = check_g3_readiness(
        protocol_path=protocol_path,
        query_bank_path=query_bank_path,
        corpus_snapshot_path=corpus_snapshot_path,
        adjudicated_labels_path=adjudicated_labels_path,
        scoring_path=scoring_path,
        adapter_path=adapter_path,
        labeling_path=labeling_path,
        adjudication_path=adjudication_path,
        query_bank_audit_path=query_bank_audit_path,
        approvals=approvals,
        shared_ws03_verified=shared_ws03_verified,
        baseline_sql_locked=baseline_sql_locked,
        baseline_sql_path=baseline_sql_path,
        embedding_model_revision=embedding_model_revision,
        primary_mrr_k=primary_mrr_k,
        tie_break_rule=tie_break_rule,
        top_k_depth=top_k_depth,
        protocol_status_override=protocol_status_override,
        migrations_dir=migrations_dir,
        repo_root=repo_root,
    )
    if not readiness["g3_ready"]:
        raise FreezeGateError(
            "Gate G3 freeze refused — unmet prerequisites:\n- " + "\n- ".join(readiness["blockers"])
        )

    ts = timestamp_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    core = {
        "freeze_status": "G3_FROZEN",
        "approvals": readiness["approvals"],
        "artifacts": readiness["artifacts"],
        "environment": readiness["environment"],
    }
    return {
        **core,
        "frozen_at_utc": ts,
        "freeze_bundle_sha256": canonical_sha256(core),
    }


def verify_g3_freeze_manifest(
    manifest_path: Path,
    *,
    verify_artifact_files: bool = True,
) -> dict[str, Any]:
    """Verify Gate G3 freeze manifest integrity, approvals, model pin, and SHA-256 digests."""
    mp = Path(manifest_path)
    if not mp.is_file():
        raise FreezeGateError(f"Freeze manifest not found: {mp}")
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FreezeGateError(f"Failed to read freeze manifest {mp}: {exc}") from exc
    if not isinstance(manifest, Mapping):
        raise FreezeGateError(f"Freeze manifest must be a JSON object: {mp}")
    if manifest.get("freeze_status") != "G3_FROZEN":
        raise FreezeGateError(f"Manifest freeze_status is not 'G3_FROZEN': {manifest.get('freeze_status')!r}")

    approvals = manifest.get("approvals")
    if not isinstance(approvals, Mapping):
        raise FreezeGateError("Manifest missing 'approvals' mapping.")
    for od in ("OD-05", "OD-06", "OD-07", "OD-17"):
        if approvals.get(od) is not True:
            raise FreezeGateError(f"Frozen manifest lacks approved {od}=True.")

    env = manifest.get("environment")
    artifacts = manifest.get("artifacts")
    if not isinstance(env, Mapping) or not isinstance(artifacts, Mapping):
        raise FreezeGateError("Manifest missing 'environment' or 'artifacts'.")
    if _normalize_model_revision(env.get("embedding_model_revision")) is None:
        raise FreezeGateError("Frozen manifest missing pinned embedding_model_revision.")

    core = {
        "freeze_status": manifest["freeze_status"],
        "approvals": approvals,
        "artifacts": artifacts,
        "environment": env,
    }
    expected_sha = canonical_sha256(core)
    if manifest.get("freeze_bundle_sha256") != expected_sha:
        raise FreezeGateError(
            f"Freeze bundle SHA-256 mismatch: expected {expected_sha}, got {manifest.get('freeze_bundle_sha256')!r}."
        )

    verified_files: list[str] = []
    if verify_artifact_files:
        for key, rec in artifacts.items():
            if not isinstance(rec, Mapping) or not rec.get("path") or not rec.get("sha256"):
                raise FreezeGateError(f"Manifest artifact '{key}' is missing 'path' or 'sha256'.")
            ap = Path(str(rec["path"]))
            if not ap.is_file():
                raise FreezeGateError(f"Frozen artifact '{key}' missing on disk: {ap}")
            actual_sha = sha256_file(ap)
            if actual_sha != rec["sha256"]:
                raise FreezeGateError(
                    f"Frozen artifact '{key}' SHA-256 changed since freeze ({ap}): "
                    f"expected {rec['sha256']}, got {actual_sha}."
                )
            verified_files.append(key)

    return {
        "valid": True,
        "freeze_status": manifest["freeze_status"],
        "freeze_bundle_sha256": expected_sha,
        "verified_artifact_count": len(artifacts),
        "verified_artifact_files": sorted(verified_files),
    }


def _add_gate_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--protocol", type=Path, default=DEFAULT_WS10_1_DOC)
    parser.add_argument("--query-bank", type=Path, default=DEFAULT_QUERY_BANK_PATH)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_SNAPSHOT_PATH)
    parser.add_argument("--adjudicated-labels", type=Path, default=None)
    parser.add_argument("--approve-od", action="append", default=[], choices=("OD-05", "OD-06", "OD-07", "OD-17"))
    parser.add_argument("--shared-ws03-verified", action="store_true")
    parser.add_argument("--baseline-sql-locked", action="store_true")
    parser.add_argument("--baseline-sql", type=Path, default=None)
    parser.add_argument("--model-revision", default=None, help="Actual pinned HF embedding model revision hash (OD-09 / EV-05)")
    parser.add_argument("--primary-mrr-k", type=int, default=3, choices=(3, 10))
    parser.add_argument("--tie-break", default="case_reference", choices=("case_reference", "case_id"))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_chk = sub.add_parser("check-readiness", help="Report honest Gate G3 readiness against current repository state")
    _add_gate_args(p_chk)

    p_frz = sub.add_parser("freeze", help="Generate Gate G3 freeze manifest (refuses unless all G3 preconditions pass)")
    _add_gate_args(p_frz)
    p_frz.add_argument("--out", type=Path, required=True)

    p_ver = sub.add_parser("verify-manifest", help="Verify an existing Gate G3 freeze manifest and artifact hashes")
    p_ver.add_argument("--manifest", type=Path, required=True)
    p_ver.add_argument("--skip-file-check", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "check-readiness":
        approvals = {od: (od in args.approve_od) for od in ("OD-05", "OD-06", "OD-07", "OD-17")}
        rep = check_g3_readiness(
            protocol_path=args.protocol,
            query_bank_path=args.query_bank,
            corpus_snapshot_path=args.corpus,
            adjudicated_labels_path=args.adjudicated_labels,
            approvals=approvals,
            shared_ws03_verified=args.shared_ws03_verified,
            baseline_sql_locked=args.baseline_sql_locked,
            baseline_sql_path=args.baseline_sql,
            embedding_model_revision=args.model_revision,
            primary_mrr_k=args.primary_mrr_k,
            tie_break_rule=args.tie_break,
        )
        summary = {
            "g3_ready": rep["g3_ready"],
            "blockers": rep["blockers"],
            "approvals": rep["approvals"],
            "od09_revision_pinned": rep["od09_revision_pinned"],
            "git_commit_sha": rep["environment"]["git_commit_sha"],
            "embedding_model_revision": rep["environment"]["embedding_model_revision"],
            "primary_mrr_k": rep["environment"]["primary_mrr_k"],
            "tie_break_rule": rep["environment"]["tie_break_rule"],
            "migration_count": len(rep["environment"]["ordered_migrations"]),
            "artifact_keys": sorted(rep["artifacts"].keys()),
        }
        print(json.dumps(summary, indent=2))
        return 0 if rep["g3_ready"] else 1

    if args.command == "freeze":
        approvals = {od: (od in args.approve_od) for od in ("OD-05", "OD-06", "OD-07", "OD-17")}
        try:
            if args.out.exists():
                existing = json.loads(args.out.read_text(encoding="utf-8"))
                if isinstance(existing, Mapping) and existing.get("freeze_status") == "G3_FROZEN":
                    raise FreezeGateError(
                        f"Refusing to overwrite existing frozen G3 manifest at {args.out}; write to a new versioned path if re-freezing."
                    )
            manifest = build_g3_freeze_manifest(
                protocol_path=args.protocol,
                query_bank_path=args.query_bank,
                corpus_snapshot_path=args.corpus,
                adjudicated_labels_path=args.adjudicated_labels,
                approvals=approvals,
                shared_ws03_verified=args.shared_ws03_verified,
                baseline_sql_locked=args.baseline_sql_locked,
                baseline_sql_path=args.baseline_sql,
                embedding_model_revision=args.model_revision,
                primary_mrr_k=args.primary_mrr_k,
                tie_break_rule=args.tie_break,
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, FreezeGateError) as exc:
            print(json.dumps({"frozen": False, "error": str(exc)}, indent=2))
            return 1
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({"frozen": True, "out": str(args.out), "freeze_bundle_sha256": manifest["freeze_bundle_sha256"]}, indent=2))
        return 0

    if args.command == "verify-manifest":
        try:
            res = verify_g3_freeze_manifest(
                args.manifest,
                verify_artifact_files=not args.skip_file_check,
            )
        except FreezeGateError as exc:
            print(json.dumps({"valid": False, "error": str(exc)}, indent=2))
            return 1
        print(json.dumps(res, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
