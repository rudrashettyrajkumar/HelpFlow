"""`llm/reranker.py` — FlashRank rerank, degrade-to-noop (spec E4 Req 1)."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from backend.llm import reranker


@dataclass(frozen=True)
class _Chunk:
    n: int
    text: str


def _chunks():
    return [_Chunk(n=1, text="alpha"), _Chunk(n=2, text="beta"), _Chunk(n=3, text="gamma")]


def _settings(enabled: bool):
    return type("S", (), {"RERANK_ENABLED": enabled})()


async def test_disabled_returns_chunks_unchanged(monkeypatch):
    monkeypatch.setattr(reranker, "get_settings", lambda: _settings(False))
    result = await reranker.rerank("question", _chunks())
    assert result == _chunks()


async def test_empty_chunks_short_circuits():
    result = await reranker.rerank("question", [])
    assert result == []


async def test_ranker_unavailable_degrades_to_original_order(monkeypatch):
    monkeypatch.setattr(reranker, "get_settings", lambda: _settings(True))
    monkeypatch.setattr(reranker, "_get_ranker", lambda: None)
    result = await reranker.rerank("question", _chunks())
    assert result == _chunks()


async def test_scoring_reorders_and_renumbers_by_rank(monkeypatch):
    monkeypatch.setattr(reranker, "get_settings", lambda: _settings(True))
    monkeypatch.setattr(reranker, "_get_ranker", lambda: object())

    def fake_score(question, chunks):
        # Reverse rank order: chunk index 2 (gamma) is the best match.
        return [(2, 0.9), (0, 0.5), (1, 0.1)]

    monkeypatch.setattr(reranker, "_score", fake_score)
    result = await reranker.rerank("question", _chunks())

    assert [c.text for c in result] == ["gamma", "alpha", "beta"]
    assert [c.n for c in result] == [1, 2, 3]  # renumbered 1..k in the NEW order


async def test_scoring_failure_degrades_to_original_order(monkeypatch):
    monkeypatch.setattr(reranker, "get_settings", lambda: _settings(True))
    monkeypatch.setattr(reranker, "_get_ranker", lambda: object())

    def failing_score(question, chunks):
        raise RuntimeError("onnx crashed")

    monkeypatch.setattr(reranker, "_score", failing_score)
    result = await reranker.rerank("question", _chunks())
    assert result == _chunks()


def test_installed_tokenizers_has_the_methods_flashrank_calls():
    """Regression: tokenizers 1.0 dropped them, so reranking was silently off."""
    from tokenizers import Tokenizer

    assert hasattr(Tokenizer, "enable_truncation")
    assert hasattr(Tokenizer, "enable_padding")


async def test_loading_the_model_does_not_block_the_event_loop(monkeypatch):
    """Regression: the first chat downloaded the model on the event loop."""
    threads = []

    def load():
        threads.append(threading.get_ident())

    monkeypatch.setattr(reranker, "get_settings", lambda: _settings(True))
    monkeypatch.setattr(reranker, "_get_ranker", load)
    await reranker.warm_up()
    await reranker.rerank("q", _chunks())
    assert len(threads) == 2
    assert threading.get_ident() not in threads


def test_scoring_uses_one_thread(monkeypatch, tmp_path):
    """Regression: the default of one busy-waiting thread per core made a question
    several times more expensive, which a 0.1 CPU host cannot absorb."""
    import onnxruntime

    (tmp_path / "model.onnx").touch()
    used = {}

    def session(path, options, providers):
        used.update(path=path, threads=options.intra_op_num_threads)
        return "session"

    monkeypatch.setattr(onnxruntime, "InferenceSession", session)
    ranker = type("Ranker", (), {"model_dir": tmp_path})()
    assert reranker._one_thread_session(ranker) == "session"
    assert used == {"path": str(tmp_path / "model.onnx"), "threads": 1}
