"""Provider-neutral LLM contract (docs/spec.md 5.1, adjusted by docs/open_questions.md Q-012).

Differences with the spec sketch, all from Q-012:
- ``LLMRequest.temperature`` is optional: Claude 5 models reject sampling parameters, so a
  provider only sends it when it is set and the model accepts it.
- ``ContentBlock`` has an opaque ``reasoning`` block that is stored and sent back unchanged.
- ``stop_reason`` has a ``refusal`` value for safety refusals.
"""

from typing import Annotated, Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TextBlock(_Block):
    type: Literal["text"] = "text"
    text: str


class ToolUseBlock(_Block):
    type: Literal["tool_use"] = "tool_use"
    id: str
    name: str
    input: dict[str, Any] = Field(default_factory=dict)


class ToolResultBlock(_Block):
    type: Literal["tool_result"] = "tool_result"
    tool_use_id: str
    content: str
    """The tool output, usually JSON text."""
    is_error: bool = False


class ReasoningBlock(_Block):
    """Model reasoning, kept only to be replayed byte for byte (never shown to the guest).

    ``text`` may be empty (Claude 5 omits it by default) and must still be sent back.
    ``redacted`` holds base64 of an encrypted block when the provider redacted it.
    """

    type: Literal["reasoning"] = "reasoning"
    text: str = ""
    signature: str | None = None
    redacted: str | None = None


ContentBlock = Annotated[
    TextBlock | ToolUseBlock | ToolResultBlock | ReasoningBlock, Field(discriminator="type")
]

StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "other"]


class ToolSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    description: str
    input_schema: dict[str, Any]
    """JSON Schema of the tool input."""


class LLMMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: list[ContentBlock]


class LLMRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: str
    messages: list[LLMMessage]
    tools: list[ToolSpec] = Field(default_factory=list)
    max_tokens: int = Field(default=700, gt=0)
    temperature: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    """trace_id, prompt_version... Not sent to the model and not part of the cassette hash."""


class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class LLMResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: list[ContentBlock]
    stop_reason: StopReason
    usage: Usage
    latency_ms: int = Field(ge=0)
    model_id: str

    @property
    def text(self) -> str:
        """Visible text of the answer: text blocks only, reasoning and tool calls left out."""
        return "".join(block.text for block in self.content if isinstance(block, TextBlock))

    @property
    def tool_calls(self) -> list[ToolUseBlock]:
        return [block for block in self.content if isinstance(block, ToolUseBlock)]


class LLMError(RuntimeError):
    """The provider could not produce a response. ``retryable`` hints a later retry may work."""

    def __init__(self, message: str, *, provider: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.provider = provider
        self.retryable = retryable


class LLMThrottledError(LLMError):
    """The provider kept throttling the request after every retry."""

    def __init__(self, message: str, *, provider: str) -> None:
        super().__init__(message, provider=provider, retryable=True)


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    model_id: str

    def generate(self, request: LLMRequest) -> LLMResponse: ...
