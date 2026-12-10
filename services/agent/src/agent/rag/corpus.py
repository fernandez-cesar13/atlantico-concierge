"""Corpus documents: Markdown files with a YAML front matter (docs/spec.md section 5.2)."""

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Language = Literal["es", "en", "gl"]
DocType = Literal[
    "policy", "rates", "services", "restaurant", "guide", "faq", "contact", "internal"
]

FRONT_MATTER_DELIMITER = "---"


class CorpusError(ValueError):
    """A corpus file is malformed."""


class CorpusDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str = Field(min_length=1)
    lang: Language
    doc_type: DocType
    updated: date
    body: str
    source: Path


def split_front_matter(text: str) -> tuple[dict[str, object], str]:
    """Split ``---``-delimited YAML front matter from the Markdown body."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != FRONT_MATTER_DELIMITER:
        raise CorpusError("missing front matter")
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == FRONT_MATTER_DELIMITER:
            meta = yaml.safe_load("\n".join(lines[1:index])) or {}
            if not isinstance(meta, dict):
                raise CorpusError("front matter is not a mapping")
            return meta, "\n".join(lines[index + 1 :]).strip() + "\n"
    raise CorpusError("unterminated front matter")


def parse_document(path: Path) -> CorpusDocument:
    try:
        meta, body = split_front_matter(path.read_text(encoding="utf-8"))
    except CorpusError as error:
        raise CorpusError(f"{path}: {error}") from error
    return CorpusDocument.model_validate({**meta, "body": body, "source": path})


def load_corpus(directory: Path) -> list[CorpusDocument]:
    """Load every ``*.md`` document of a directory, sorted by file name."""
    documents = [parse_document(path) for path in sorted(directory.glob("*.md"))]
    seen: set[str] = set()
    for document in documents:
        if document.doc_id in seen:
            raise CorpusError(f"duplicated doc_id {document.doc_id!r}")
        seen.add(document.doc_id)
    return documents
