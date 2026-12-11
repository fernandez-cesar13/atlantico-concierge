"""Versioned prompts (docs/spec.md 8.1): ``prompts/<version>/`` chosen by ``active.yaml``.

``PROMPT_VERSION`` overrides ``active.yaml`` when set. Rendering is strict: every
``{{placeholder}}`` in a template must be known and given, so a typo fails loudly instead of
reaching the model.

The system prompt is rendered once per conversation and stored with it (Q-012, Q-021): the
values that change per turn travel in the user message, never in the system prompt.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from agent.guardrails.pii import scan

SYSTEM_FILE = "system.md"
REFUSALS_FILE = "refusal_templates.md"
TOOLS_FILE = "tools.md"
TEMPLATES_FILE = "templates.yaml"
DAILY_SUMMARY_FILE = "daily_summary.md"
QUERY_TRANSLATION_FILE = "query_translation.md"
ACTIVE_FILE = "active.yaml"
FALLBACK_LANGUAGE = "en"

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
"""English names, independent of the system locale."""

LANGUAGE_NAMES = {"es": "Spanish (es)", "en": "English (en)", "gl": "Galician (gl)"}

_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
_SECTION = re.compile(r"^## ([a-z]{2})\s*$", flags=re.MULTILINE)
_TOOL_SECTION = re.compile(r"^## ([a-z_]+)\s*$", flags=re.MULTILINE)


class PromptError(ValueError):
    """A prompt version, file or placeholder is missing or invalid."""


def render(template: str, values: dict[str, str]) -> str:
    """Fill ``{{name}}`` placeholders; unknown or missing names raise PromptError."""
    names = set(_PLACEHOLDER.findall(template))
    unknown = sorted(names - values.keys())
    if unknown:
        raise PromptError(f"unknown placeholders in prompt: {', '.join(unknown)}")
    return _PLACEHOLDER.sub(lambda match: values[match.group(1)], template)


def _parse_sections(text: str, pattern: re.Pattern[str] = _SECTION) -> dict[str, str]:
    matches = list(pattern.finditer(text))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group(1)] = text[match.end() : end].strip()
    return sections


@dataclass(frozen=True)
class PromptSet:
    version: str
    system_template: str
    refusals: dict[str, str]
    tools: dict[str, str] = field(default_factory=dict)
    """Tool descriptions from ``tools.md`` (``## tool_name`` sections), spec 8.1."""
    templates: dict[str, dict[str, str]] = field(default_factory=dict)
    """Replies the system writes without the model, by key and language (``templates.yaml``)."""
    daily_summary: str = ""
    """System prompt of the manager's daily narrative (``daily_summary.md``, spec 9.2)."""
    query_translation: str = ""
    """System prompt that turns a guest question into a Spanish search query (D-024)."""

    def render_system(self, *, hotel_name: str, today: date, language: str) -> str:
        return render(
            self.system_template,
            {
                "hotel_name": hotel_name,
                # With the weekday, so the model can resolve "this weekend" (T4.4).
                "today": f"{today.isoformat()} ({WEEKDAYS[today.weekday()]})",
                "language": LANGUAGE_NAMES.get(language, language),
            },
        ).strip()

    def refusal(self, language: str) -> str:
        """Fixed "I don't know" reply; English when the language has no template."""
        return self.refusals.get(language) or self.refusals[FALLBACK_LANGUAGE]

    def template(self, key: str, language: str, **values: str) -> str:
        """A system reply from ``templates.yaml``; English when the language is missing."""
        texts = self.templates.get(key)
        if not texts:
            raise PromptError(f"prompt version {self.version!r} has no template {key!r}")
        text = texts.get(language) or texts[FALLBACK_LANGUAGE]
        return render(text, values).strip()


class PromptManager:
    def __init__(self, prompts_dir: Path, version_override: str | None = None) -> None:
        self.prompts_dir = prompts_dir
        self.version_override = version_override

    def active_version(self) -> str:
        if self.version_override:
            return self.version_override
        path = self.prompts_dir / ACTIVE_FILE
        try:
            data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise PromptError(f"missing {path}") from error
        version = data.get("prompt_version") if isinstance(data, dict) else None
        if not isinstance(version, str) or not version:
            raise PromptError(f"{path} must define prompt_version")
        return version

    def load(self, version: str | None = None) -> PromptSet:
        """The prompts of ``version`` (default: the active one), read from disk every time."""
        chosen = version or self.active_version()
        folder = self.prompts_dir / chosen
        if not (folder / SYSTEM_FILE).is_file():
            raise PromptError(f"prompt version {chosen!r} not found in {self.prompts_dir}")
        refusals = _parse_sections((folder / REFUSALS_FILE).read_text(encoding="utf-8"))
        if FALLBACK_LANGUAGE not in refusals:
            raise PromptError(f"{folder / REFUSALS_FILE} needs a '## {FALLBACK_LANGUAGE}' section")
        tools_path = folder / TOOLS_FILE
        tools = (
            _parse_sections(tools_path.read_text(encoding="utf-8"), _TOOL_SECTION)
            if tools_path.is_file()
            else {}
        )
        summary_path = folder / DAILY_SUMMARY_FILE
        translation_path = folder / QUERY_TRANSLATION_FILE
        return PromptSet(
            version=chosen,
            system_template=(folder / SYSTEM_FILE).read_text(encoding="utf-8"),
            refusals=refusals,
            tools=tools,
            templates=_load_templates(folder / TEMPLATES_FILE),
            daily_summary=(
                summary_path.read_text(encoding="utf-8") if summary_path.is_file() else ""
            ),
            query_translation=(
                translation_path.read_text(encoding="utf-8") if translation_path.is_file() else ""
            ),
        )


def _load_templates(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    valid = isinstance(data, dict) and all(
        isinstance(texts, dict)
        and FALLBACK_LANGUAGE in texts
        and all(isinstance(text, str) for text in texts.values())
        for texts in data.values()
    )
    if not valid:
        raise PromptError(f"{path}: every template needs a text per language, at least 'en'")
    return {
        str(key): {str(lang): text for lang, text in texts.items()} for key, texts in data.items()
    }


def hotel_name_from_facts(facts_path: Path) -> str:
    """The hotel name from data/hotel_facts.yaml (the single source of truth)."""
    data: Any = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
    name = data.get("hotel", {}).get("name") if isinstance(data, dict) else None
    if not isinstance(name, str) or not name:
        raise PromptError(f"{facts_path} has no hotel.name")
    return name


def public_contacts_from_facts(facts_path: Path) -> tuple[str, ...]:
    """The hotel's own emails and phones in data/hotel_facts.yaml: the reply may give them."""
    return tuple(value for _, value in scan(facts_path.read_text(encoding="utf-8")).values)
