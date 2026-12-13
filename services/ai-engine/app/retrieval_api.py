"""Internal adapter for the sibling Domain 3 package. No database credentials or case narratives needed."""
from pathlib import Path
import sys
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "AI_Retrieval"))
from retrieval.embedder import EmbeddingService
from retrieval.embedding_config import load_embedding_settings
from retrieval.ranking import rank_eligible_candidates
from retrieval.relaxed_lane import decide_relaxed_lane, evaluate_model_match
from retrieval.text_builder import TEXT_BUILDER_VERSION

_model_lock = Lock()
_service = None


def embed(body):
    query = body.get("query")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 2000:
        raise ValueError("invalid query")
    global _service
    with _model_lock:
        if _service is None:
            _service = EmbeddingService(load_embedding_settings())
        _service.require_real("public retrieval")
        vector = _service.embed_query(query)
        return {"vector": vector, "model": _service.model_name, "text_version": TEXT_BUILDER_VERSION}


def rank(body):
    strict, context = body.get("strict"), body.get("context")
    if not all(isinstance(lane, list) and len(lane) <= 3 for lane in (strict, context)):
        raise ValueError("invalid lane")
    decision = decide_relaxed_lane(len(strict), equipment_present=body["equipment_present"],
                                   subsystem_present=body["subsystem_present"])

    def ordered(lane):
        hits = []
        for row in rank_eligible_candidates(lane):
            model = row.get("model_designation")
            flag = evaluate_model_match(body.get("model_designation"), model)[0] if model else "NOT_RECORDED"
            hits.append({"case_id": row["case_id"], "model_match": flag})
        return hits

    return {"strict": ordered(strict), "context": ordered(context) if decision.enabled else []}
