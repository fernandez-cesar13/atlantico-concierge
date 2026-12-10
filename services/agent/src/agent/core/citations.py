"""Citation check of the model reply (docs/spec.md 5.2).

Every ``[fuente: doc_id#n]`` must name a chunk retrieved for this turn. Invented ones are
removed from the reply and reported (``guardrail.invalid_citation``). The labels ``source``
and ``fonte`` are accepted too, and several ids in one bracket are split.
"""

import re

from pydantic import BaseModel, ConfigDict

from agent.rag.models import ScoredChunk

SNIPPET_CHARS = 160

_BRACKET = re.compile(r"\[\s*(?:fuente|fonte|source)\s*:\s*([^\]]+)\]", flags=re.IGNORECASE)
_SEPARATOR = re.compile(r"[,;]\s*|\s+")


class Citation(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: str
    title: str
    snippet: str


class CheckedReply(BaseModel):
    reply: str
    citations: list[Citation]
    invalid: list[str]


def _snippet(scored: ScoredChunk) -> str:
    body = " ".join(scored.chunk.text.split("\n\n", 1)[-1].split())
    return body if len(body) <= SNIPPET_CHARS else body[: SNIPPET_CHARS - 1].rstrip() + "…"


def check_citations(reply: str, chunks: list[ScoredChunk]) -> CheckedReply:
    by_id = {scored.chunk.chunk_id: scored for scored in chunks}
    cited: list[str] = []
    invalid: list[str] = []

    def rewrite(match: re.Match[str]) -> str:
        ids = [part for part in _SEPARATOR.split(match.group(1).strip()) if part]
        kept = []
        for chunk_id in ids:
            if chunk_id in by_id:
                kept.append(f"[fuente: {chunk_id}]")
                if chunk_id not in cited:
                    cited.append(chunk_id)
            elif chunk_id not in invalid:
                invalid.append(chunk_id)
        return " ".join(kept)

    cleaned = _BRACKET.sub(rewrite, reply)
    # Tidy the spaces and empty lines left where invalid citations were removed.
    cleaned = "\n".join(re.sub(r"[ \t]{2,}", " ", line).rstrip() for line in cleaned.splitlines())
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return CheckedReply(
        reply=cleaned,
        citations=[
            Citation(
                chunk_id=chunk_id,
                title=by_id[chunk_id].chunk.title,
                snippet=_snippet(by_id[chunk_id]),
            )
            for chunk_id in cited
        ],
        invalid=invalid,
    )
