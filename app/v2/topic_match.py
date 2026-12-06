"""Model check of which shortlisted books are really about a shopper's topic.

Embeddings shortlist books close in meaning to a topic no book names in words
("stress" when the books say "căng thẳng"); on short Vietnamese topics they
also rank unrelated books high, so a model keeps only the books that fit.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

from pydantic import Field

from app.shared import ModelRuntime
from app.shared.model_runtime import ReasoningEffort
from app.v2.contracts import V2Contract

# (product id, title, category) of each shortlisted book.
ShortlistedBook = tuple[int, str, str]
CatalogTopicJudge = Callable[
    [str, tuple[ShortlistedBook, ...]], Awaitable[tuple[int, ...]]
]

MAX_SHORTLIST = 15


class TopicMatches(V2Contract):
    product_ids: tuple[int, ...] = Field(default=(), max_length=MAX_SHORTLIST)


_INSTRUCTIONS = """\
You help a Vietnamese book shop find books for a shopper's topic. You get the \
topic and a short list of books (id, title, category). Return the ids of the \
books that are about the topic or would clearly help a reader who asks for it, \
best first. A book that only shares a word with the topic does not fit. \
Return an empty list when no book fits. Use only ids from the list.\
"""


def model_topic_judge(
    runtime: ModelRuntime,
    *,
    model: str,
    reasoning_effort: ReasoningEffort = "none",
) -> CatalogTopicJudge:
    async def judge(topic: str, books: tuple[ShortlistedBook, ...]) -> tuple[int, ...]:
        payload = {
            "topic": topic[:300],
            "books": [
                {"id": book_id, "title": title[:200], "category": category[:120]}
                for book_id, title, category in books[:MAX_SHORTLIST]
            ],
        }
        result = await runtime.generate_structured(
            stage="v2_catalog_topic_match",
            agent_id="product",
            model=model,
            instructions=_INSTRUCTIONS,
            input_text=json.dumps(payload, ensure_ascii=False),
            schema=TopicMatches,
            max_output_tokens=300,
            reasoning_effort=reasoning_effort,
        )
        allowed = {book_id for book_id, _title, _category in books}
        return tuple(
            dict.fromkeys(
                book_id for book_id in result.value.product_ids if book_id in allowed
            )
        )

    return judge
