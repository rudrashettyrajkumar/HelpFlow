"""Optional open-source rerank stage — FlashRank cross-encoder, degrade-to-noop.

Ported near-verbatim from DocChat v3 `backend/llm/reranker.py` (ARCHITECTURE
§4.6, spec E4 Req 1 deliverable). RRF fusion ranks by agreement across query
variants; a cross-encoder then re-scores each candidate against the ORIGINAL
question, which is much better at kicking out topically-adjacent-but-useless
chunks. FlashRank's default model (`ms-marco-TinyBERT-L-2-v2`, ~4 MB ONNX,
CPU) keeps the container far from anything torch-sized.

Everything degrades: flashrank not installed, model download blocked, scoring
crash — all fall back to the RRF order (logged once), because a slightly
worse ranking beats a broken chat turn (`RERANK_ENABLED=false` also disables
it outright). Scoring is sync CPU work, so it runs in a worker thread off the
event loop.

Chunks are re-numbered after reranking so citation `[n]` stays 1..k in rank
order — the answerer prompt and the `sources` SSE event key off `chunk.n`.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from backend.utils.config import get_settings

if TYPE_CHECKING:
    from backend.agents.retrieval_agent import RetrievedChunk

_log = logging.getLogger("helpflow.reranker")

_ranker: Any = None
_ranker_failed = False  # remember a failed init; don't retry every turn
_load_lock = threading.Lock()


def _one_thread_session(ranker: Any) -> Any:
    """ONNX starts a thread per CPU core, and they busy-wait for work. On a small
    container that burned about 18 times the CPU of one thread and was no faster
    (15 passages: 1.8 against 0.1-0.2 CPU seconds)."""
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    model = next(ranker.model_dir.glob("*.onnx"))
    return onnxruntime.InferenceSession(
        str(model), options, providers=["CPUExecutionProvider"]
    )


def _get_ranker() -> Any:
    """Build the FlashRank ranker once; None when unavailable (degrade).

    Blocking: it reads the model, and downloads it if it is not on disk. Call it
    from a worker thread.
    """
    global _ranker, _ranker_failed
    with _load_lock:
        if _ranker is not None or _ranker_failed:
            return _ranker
        try:
            from flashrank import Ranker

            ranker = Ranker(max_length=512, cache_dir=get_settings().RERANK_CACHE_DIR)
            ranker.session = _one_thread_session(ranker)
            _ranker = ranker
        except Exception as exc:  # noqa: BLE001 — missing dep/model is a degrade, not a break
            _ranker_failed = True
            _log.warning(f"flashrank unavailable; rerank disabled: {exc!r}")
        return _ranker


async def warm_up() -> None:
    """Load the model at startup, so no visitor waits for it."""
    if get_settings().RERANK_ENABLED:
        await asyncio.to_thread(_get_ranker)


def _score(question: str, chunks: list[RetrievedChunk]) -> list[tuple[int, float]]:
    """Sync FlashRank scoring → [(chunk_list_index, score)], best first."""
    from flashrank import RerankRequest

    passages = [{"id": i, "text": chunk.text} for i, chunk in enumerate(chunks)]
    results = _ranker.rerank(RerankRequest(query=question, passages=passages))
    return [(int(r["id"]), float(r["score"])) for r in results]


def _renumber(ordered: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Re-assign citation numbers 1..k in the new rank order."""
    return [replace(chunk, n=i) for i, chunk in enumerate(ordered, start=1)]


async def rerank(question: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Cross-encoder-ordered chunks for `question` (spec Req 1, ARCHITECTURE §3.2).

    Never raises. Disabled/unavailable reranker → the RRF order, unchanged.
    """
    settings = get_settings()
    if not chunks:
        return chunks
    if not settings.RERANK_ENABLED or await asyncio.to_thread(_get_ranker) is None:
        return chunks
    try:
        scored = await asyncio.to_thread(_score, question, chunks)
    except Exception as exc:  # noqa: BLE001 — scoring failure degrades to RRF order
        _log.warning("rerank failed; keeping RRF order", extra={"error": repr(exc)})
        return chunks
    ordered = [chunks[i] for i, _ in scored]
    return _renumber(ordered)
