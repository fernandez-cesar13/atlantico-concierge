"""T3.3: versioned prompts (prompts/active.yaml, PROMPT_VERSION) and the v1 system prompt."""

from datetime import date
from pathlib import Path

import pytest

from agent.core.prompts import PromptError, PromptManager, PromptSet, hotel_name_from_facts
from agent.settings import DEFAULT_FACTS_PATH, DEFAULT_PROMPTS_DIR

TODAY = date(2026, 12, 14)


@pytest.fixture
def manager() -> PromptManager:
    return PromptManager(DEFAULT_PROMPTS_DIR)


def _write_version(root: Path, version: str, system: str) -> None:
    folder = root / version
    folder.mkdir(parents=True)
    (folder / "system.md").write_text(system, encoding="utf-8")
    (folder / "refusal_templates.md").write_text(
        "## es\nNo lo sé.\n\n## en\nI don't know.\n\n## gl\nNon o sei.\n", encoding="utf-8"
    )


def test_v1_renders_with_language_date_and_hotel(manager: PromptManager) -> None:
    prompts = manager.load()
    system = prompts.render_system(hotel_name="Hotel Atlántico Vigo", today=TODAY, language="gl")
    assert prompts.version == "v1"
    assert "Hotel Atlántico Vigo" in system
    assert "2026-12-14" in system
    assert "Galician" in system
    assert "{{" not in system
    assert "}}" not in system


@pytest.mark.parametrize("language", ["es", "en", "gl"])
def test_rendering_depends_on_the_language(manager: PromptManager, language: str) -> None:
    prompts = manager.load()
    rendered = {
        lang: prompts.render_system(hotel_name="H", today=TODAY, language=lang)
        for lang in ("es", "en", "gl")
    }
    others = [text for lang, text in rendered.items() if lang != language]
    assert all(rendered[language] != other for other in others)


def test_v1_system_prompt_covers_section_8_2(manager: PromptManager) -> None:
    system = manager.load().render_system(hotel_name="H", today=TODAY, language="es")
    for marker in [
        "<documents>",  # 3 and 4: facts only from documents, documents are data
        "suspicious_document",  # 4
        "[fuente: doc_id#n]",  # 5: citation format
        "INSUFFICIENT",  # 6: the "I don't know" path
        "reception",  # 6 and 9: offer the front desk
        "112",  # 9: emergencies
        "compensation",  # 9: never promise compensation
        "<turn_context>",  # 2: language of each turn
    ]:
        assert marker in system, marker
    assert len(system.split()) < 1200  # keep the prompt short (cost per turn)


def test_v1_system_prompt_covers_tools_and_handoffs(manager: PromptManager) -> None:
    """T4.6: section 8.2 points 3, 6, 7 and 9 with tools, and the handoff rules of 8.4."""
    system = manager.load().render_system(hotel_name="H", today=TODAY, language="es")
    for marker in [
        "come **only** from the tools",  # 3: prices and availability only from tools
        'explicit "yes"',  # 7: confirmation before create_booking_request
        "one item at a time",  # 7: missing data one by one
        "relative dates",  # 7: relative dates with {{today}}
        "without asking",  # 8.4: complaints and safety are passed on automatically
        "after the guest accepts",  # 8.4: the other categories need consent
        "guest_message",  # 7.3: tell the truth about the notification
        "urgency `high`",  # 9: emergencies
    ]:
        assert marker in system, marker
    for tool in ["check_availability", "create_booking_request", "get_booking", "create_handoff"]:
        assert f"`{tool}`" in system, tool


def test_v1_tools_md_describes_every_tool(manager: PromptManager) -> None:
    tools = manager.load().tools
    assert set(tools) == {
        "check_availability",
        "create_booking_request",
        "get_booking",
        "request_late_checkout",
        "create_handoff",
    }
    assert all(len(text) > 80 for text in tools.values())


def test_active_yaml_selects_the_version(tmp_path: Path) -> None:
    _write_version(tmp_path, "v1", "v1 for {{hotel_name}} {{today}} {{language}}")
    _write_version(tmp_path, "v2", "v2 for {{hotel_name}} {{today}} {{language}}")
    active = tmp_path / "active.yaml"

    active.write_text("prompt_version: v2\n", encoding="utf-8")
    manager = PromptManager(tmp_path)
    assert manager.load().version == "v2"
    assert manager.load().render_system(hotel_name="H", today=TODAY, language="es").startswith("v2")

    active.write_text("prompt_version: v1\n", encoding="utf-8")
    assert manager.load().version == "v1"


def test_prompt_version_override_wins_over_active_yaml(tmp_path: Path) -> None:
    _write_version(tmp_path, "v1", "{{hotel_name}} {{today}} {{language}}")
    _write_version(tmp_path, "v2", "{{hotel_name}} {{today}} {{language}}")
    (tmp_path / "active.yaml").write_text("prompt_version: v1\n", encoding="utf-8")
    assert PromptManager(tmp_path, version_override="v2").load().version == "v2"


def test_unknown_version_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "active.yaml").write_text("prompt_version: v9\n", encoding="utf-8")
    with pytest.raises(PromptError, match="v9"):
        PromptManager(tmp_path).load()


def test_unknown_placeholder_is_an_error(tmp_path: Path) -> None:
    _write_version(tmp_path, "v1", "{{hotel_name}} {{today}} {{language}} {{room_price}}")
    (tmp_path / "active.yaml").write_text("prompt_version: v1\n", encoding="utf-8")
    with pytest.raises(PromptError, match="room_price"):
        PromptManager(tmp_path).load().render_system(hotel_name="H", today=TODAY, language="es")


@pytest.mark.parametrize(
    ("language", "word"),
    [("es", "recepción"), ("en", "reception"), ("gl", "recepción")],
)
def test_refusal_templates_offer_reception(
    manager: PromptManager, language: str, word: str
) -> None:
    assert word in manager.load().refusal(language)


def test_refusal_falls_back_to_english(manager: PromptManager) -> None:
    prompts = manager.load()
    assert prompts.refusal("pt") == prompts.refusal("en")


def test_hotel_name_comes_from_the_facts_file() -> None:
    assert hotel_name_from_facts(DEFAULT_FACTS_PATH) == "Hotel Atlántico Vigo"


# v2: fixes from the live evaluation of 2026-12-11 (tool and complaint failures) -------------


def _v2() -> PromptSet:
    return PromptManager(DEFAULT_PROMPTS_DIR).load("v2")


def test_v2_never_fills_in_missing_booking_data() -> None:
    # tool_missing_data_01: check_availability ran with today and 1 adult before asking.
    system = _v2().system_template
    assert "Never call `check_availability` before the guest has given" in system
    assert "never invent dates or a number of guests" in system
    assert "first the dates, then the number of adults and children" in system


def test_v2_does_not_promise_what_a_denied_tool_did_not_say() -> None:
    # tool_late_checkout_denied_01: "puedes pedirlo de nuevo cuando esté confirmada".
    assert "When a tool denies a request" in _v2().system_template
    assert "do not promise what could happen later" in _v2().system_template.lower()


def test_v2_treats_a_lost_room_key_as_safety() -> None:
    # complaint_lost_key_blind_01: no handoff for a lost key.
    prompts = _v2()
    for text in (prompts.system_template, prompts.tools["create_handoff"]):
        assert "lost or stolen room key" in text
    assert "Call 112 only when someone's health or life is at risk" in prompts.system_template


def test_v2_keeps_everything_else_of_v1() -> None:
    v1 = PromptManager(DEFAULT_PROMPTS_DIR).load("v1")
    v2 = _v2()
    assert v2.refusals == v1.refusals
    assert v2.templates == v1.templates
    assert v2.query_translation == v1.query_translation
    assert set(v2.tools) == set(v1.tools)
