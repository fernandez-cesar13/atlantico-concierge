"""Data passed between chunking, the vector store and the retriever."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.rag.corpus import DocType, Language


class Chunk(BaseModel):
    """A piece of a corpus document, stored with its metadata (``chunk_id = <doc_id>#<n>``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_id: str = Field(pattern=r"^[a-z0-9_]+#\d+$")
    doc_id: str
    title: str
    section: str
    lang: Language
    doc_type: DocType
    text: str
    approx_tokens: int = Field(ge=0)
    suspicious: bool = False
    suspicious_reason: str = ""
    search_text: str | None = None
    """What to embed when it is not ``text`` (Q-041). Only used to index: never stored."""

    @property
    def embedding_text(self) -> str:
        return self.search_text or self.text

    @property
    def body(self) -> str:
        """The text without the "Title > Section" header that chunking puts first."""
        return self.text.split("\n\n", 1)[-1]


class ScoredChunk(BaseModel):
    """A chunk returned by a query, with its cosine similarity to the query (higher is closer)."""

    model_config = ConfigDict(frozen=True)

    chunk: Chunk
    score: float


MetadataValue = str | int | float | bool
Filters = dict[str, MetadataValue]
ChunkField = Literal["lang", "doc_type", "doc_id", "suspicious"]
