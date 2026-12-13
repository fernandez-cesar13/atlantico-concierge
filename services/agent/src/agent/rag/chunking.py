"""Split corpus documents into chunks by Markdown ``##`` sections (docs/spec.md section 5.2).

Each ``##`` section is one chunk, prefixed with ``<title> > <section>`` so that the chunk is
understandable on its own. Text before the first ``##`` (after the ``#`` title) joins the first
section, but is left out of what gets embedded: it is generic and blurs the vector (Q-041). A
section longer than ``max_tokens`` is split by words with ``overlap_tokens`` of overlap. Sections
are not merged, so short sections give short chunks (Q-019).
"""

import math
import re

from agent.rag.corpus import CorpusDocument
from agent.rag.models import Chunk

MAX_TOKENS = 400
OVERLAP_TOKENS = 40
CHARS_PER_TOKEN = 4

_SECTION = re.compile(r"^## +(.+?)\s*$")
_TITLE = re.compile(r"^# +.+$")


def approx_tokens(text: str) -> int:
    """Rough token count: one token every four characters, rounded up."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def _sections(document: CorpusDocument) -> tuple[str, list[tuple[str, str]]]:
    """The introduction and the (heading, text) of every section."""
    preamble: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    for line in document.body.splitlines():
        if match := _SECTION.match(line):
            sections.append((match.group(1), []))
        elif sections:
            sections[-1][1].append(line)
        elif not _TITLE.match(line):
            preamble.append(line)
    intro = "\n".join(preamble).strip()
    if not sections:
        return "", [(document.title, intro)]
    return intro, [(heading, "\n".join(lines).strip()) for heading, lines in sections]


def _split(text: str, budget: int, overlap: int) -> list[str]:
    if approx_tokens(text) <= budget:
        return [text]
    words = text.split()
    pieces: list[str] = []
    start = 0
    while start < len(words):
        end = start + 1
        while end < len(words) and approx_tokens(" ".join(words[start : end + 1])) <= budget:
            end += 1
        pieces.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        next_start = end
        while next_start - 1 > start and (
            approx_tokens(" ".join(words[next_start - 1 : end])) <= overlap
        ):
            next_start -= 1
        start = next_start
    return pieces


def chunk_document(
    document: CorpusDocument,
    max_tokens: int = MAX_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    intro, sections = _sections(document)
    for index, (heading, section) in enumerate(sections):
        header = f"{document.title} > {heading}"
        budget = max_tokens - approx_tokens(header + "\n\n")
        # The blank lines match the chunks indexed before Q-041: the model reads the same text.
        text = f"{intro}\n\n\n{section}".strip() if index == 0 else section
        pieces = _split(text, budget, overlap_tokens)
        # A first section that has to be split is embedded as it is, introduction included.
        without_intro = index == 0 and bool(intro and section) and len(pieces) == 1
        for piece in pieces:
            content = f"{header}\n\n{piece}".strip()
            chunks.append(
                Chunk(
                    chunk_id=f"{document.doc_id}#{len(chunks) + 1}",
                    doc_id=document.doc_id,
                    title=document.title,
                    section=heading,
                    lang=document.lang,
                    doc_type=document.doc_type,
                    text=content,
                    approx_tokens=approx_tokens(content),
                    search_text=f"{header}\n\n{section}" if without_intro else None,
                )
            )
    return chunks


def chunk_documents(documents: list[CorpusDocument]) -> list[Chunk]:
    return [chunk for document in documents for chunk in chunk_document(document)]
