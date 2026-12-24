"""gpt-oss sometimes writes citations in wide brackets; the app and the widget need `[n]`."""

import pytest

from backend.agents.answer_agent import _plain_citations


async def _run(*tokens: str) -> list[str]:
    async def source():
        for token in tokens:
            yield token

    return [token async for token in _plain_citations(source())]


@pytest.mark.parametrize(
    ("tokens", "text"),
    [
        (["Ten years", "【1】", "."], "Ten years[1]."),
        (["Ten years【", "1", "†L3-L4", "】【2】."], "Ten years[1][2]."),
        (["Plain [3] stays."], "Plain [3] stays."),
        (["Open 【 and never closed ", "x" * 60], "Open 【 and never closed " + "x" * 60),
        (["ends with 【4"], "ends with 【4"),
    ],
)
async def test_wide_citations_become_plain_ones(tokens, text):
    assert "".join(await _run(*tokens)) == text


async def test_text_without_citations_is_not_held_back():
    assert await _run("Hello", " there") == ["Hello", " there"]
