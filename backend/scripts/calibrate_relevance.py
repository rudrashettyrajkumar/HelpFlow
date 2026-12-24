"""Score distributions of the local embedding model, to choose LOCAL_RELEVANCE_THRESHOLD.

Offline and without keys: embeds the demo shop's pages and the questions in
`eval_shop_questions.json` (questions the pages answer, and questions they do not).
With --tutorial it also downloads the Python tutorial and uses `eval_questions.json`.

    python -m backend.scripts.calibrate_relevance [--tutorial]
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import httpx

from backend.ingestion.chunker import chunk_page
from backend.ingestion.extractor import _trafilatura_extract
from backend.utils import local_embeddings
from backend.utils.config import get_settings

_HERE = Path(__file__).resolve().parent
_SHOP = _HERE.parents[1] / "widget" / "public" / "demo-shop"
_TUTORIAL = "https://docs.python.org/3/tutorial/"
_TUTORIAL_PAGES = (
    "interpreter introduction controlflow datastructures modules inputoutput errors "
    "classes stdlib stdlib2 venv whatnow floatingpoint"
).split()


async def _score(pages: dict[str, str], questions: list[str]) -> list[tuple[float, list[str]]]:
    """Per question: the best cosine score, and the names of the three best pages."""
    folder = get_settings().LOCAL_MODEL_DIR
    chunks = []
    for name, html in pages.items():
        page = _trafilatura_extract(html, name)
        if page:
            chunks += chunk_page(source_url=name, page_title=page.title, text=page.text)
    vectors = await local_embeddings.embed([c.text for c in chunks], folder=folder)
    results = []
    for question in await local_embeddings.embed(questions, folder=folder, query=True):
        scored = sorted(
            (
                (sum(x * y for x, y in zip(question, v, strict=True)), c.source_url)
                for v, c in zip(vectors, chunks, strict=True)
            ),
            reverse=True,
        )
        results.append((scored[0][0], [url for _, url in scored[:3]]))
    return results


def _report(name: str, answerable: list[tuple[str, str]], other: list[str], scores: list) -> None:
    threshold = get_settings().LOCAL_RELEVANCE_THRESHOLD
    known, unknown = scores[: len(answerable)], scores[len(answerable) :]
    found = sum(any(page in url for url in urls) for (_, page), (_, urls) in
                zip(answerable, known, strict=True))  # fmt: skip
    print(f"\n{name}: right page in the top 3 for {found} of {len(answerable)}")
    for label, questions, part in (
        ("answerable", [q for q, _ in answerable], known),
        ("not answerable", other, unknown),
    ):
        ordered = sorted(zip((s for s, _ in part), questions, strict=True))
        above = sum(s >= threshold for s, _ in ordered)
        print(f"  {label}: {above} of {len(ordered)} score {threshold} or more")
        print("    " + "\n    ".join(f"{s:.3f} {q}" for s, q in ordered))


async def main(tutorial: bool) -> None:
    shop = json.loads((_HERE / "eval_shop_questions.json").read_text(encoding="utf-8"))
    pages = {
        path.parent.name: path.read_text(encoding="utf-8") for path in _SHOP.rglob("index.html")
    }
    answerable = [(q, page) for q, page in shop["answerable"]]
    other = shop["unanswerable"]
    _report("Demo shop", answerable, other,
            await _score(pages, [q for q, _ in answerable] + other))  # fmt: skip
    if not tutorial:
        return
    async with httpx.AsyncClient(timeout=30) as http:
        pages = {n: (await http.get(f"{_TUTORIAL}{n}.html")).text for n in _TUTORIAL_PAGES}
    rows = json.loads((_HERE / "eval_questions.json").read_text(encoding="utf-8"))
    answerable = [
        (r["question"], r["expected_source_url_substring"].removesuffix(".html"))
        for r in rows
        if r["expected_source_url_substring"]
    ]
    other = [r["question"] for r in rows if not r["expected_source_url_substring"]]
    other += [q for q, _ in shop["answerable"][:8]]
    _report("Python tutorial", answerable, other,
            await _score(pages, [q for q, _ in answerable] + other))  # fmt: skip


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tutorial", action="store_true")
    asyncio.run(main(parser.parse_args().tutorial))
