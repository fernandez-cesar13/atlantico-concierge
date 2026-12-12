"""T6.1: the demo page served at ``GET /`` (docs/spec.md 5.6).

The browser behaviour is checked by hand in Chrome and Firefox (docs/manual_checks.md); these
tests pin what can be checked on the HTML itself: one self-contained file with no external
resources, the parts the spec asks for, and the accessibility basics.
"""

import re
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.main import create_app
from agent.providers.fake import scripted_text, scripted_tool_use
from agent.settings import Settings


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, {name: value or "" for name, value in attrs}))

    def find(self, tag: str, **attrs: str) -> list[dict[str, str]]:
        """Tags with these attributes; ``for_`` means ``for`` and ``_`` means ``-``."""
        wanted = {k.rstrip("_").replace("_", "-"): v for k, v in attrs.items()}
        return [
            found
            for name, found in self.tags
            if name == tag and all(found.get(k) == v for k, v in wanted.items())
        ]


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    # The page needs no chat service: a placeholder keeps the lifespan from building one.
    with TestClient(create_app(Settings(), service=object())) as client:  # type: ignore[arg-type]
        yield client


@pytest.fixture(scope="module")
def html(client: TestClient) -> str:
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    return response.text


@pytest.fixture(scope="module")
def page(html: str) -> _Page:
    parser = _Page()
    parser.feed(html)
    return parser


def test_no_external_resources_or_cdn(html: str, page: _Page) -> None:
    assert not re.search(r"(?:src|href)\s*=\s*[\"']?(?:https?:)?//", html)
    assert not re.search(r"""url\(\s*['"]?(?:https?:)?//""", html)
    assert not re.search(r"@import", html)
    assert not page.find("link", rel="stylesheet")
    assert all(not script.get("src") for script in page.find("script"))
    # The page only talks to its own origin.
    assert not re.search(r"fetch\(\s*['\"`]https?:", html)


def test_header_has_the_hotel_and_the_fictitious_data_notice(html: str) -> None:
    assert "Hotel Atlántico Vigo" in html
    assert "Demo con datos ficticios" in html


def test_mobile_viewport_and_language(html: str, page: _Page) -> None:
    (viewport,) = page.find("meta", name="viewport")
    assert "width=device-width" in viewport["content"]
    (root,) = page.find("html")
    assert root["lang"] == "es"


def test_three_example_buttons_one_per_language(page: _Page) -> None:
    examples = [b for _, b in page.tags if "data-example" in b]
    assert sorted(b["lang"] for b in examples) == ["en", "es", "gl"]
    assert all(b["data-example"].strip() for b in examples)


def test_examples_belong_to_the_welcome_screen(html: str) -> None:
    # Q-040: they leave with the welcome when the conversation starts.
    (welcome,) = re.findall(r'<section id="welcome".*?</section>', html, re.S)
    assert welcome.count("data-example") == 3


def test_chat_form_is_labelled(page: _Page) -> None:
    (field,) = page.find("textarea", id="message")
    assert field.get("maxlength") == "1000"
    assert field["rows"] == "1"  # grows with the text
    assert field["placeholder"] == "Tu mensaje"
    assert page.find("label", for_="message")
    (send,) = page.find("button", type="submit")
    assert send["aria-label"] == "Enviar"  # icon button
    assert "disabled" in send  # nothing to send yet
    (log,) = page.find("main", id="messages")
    assert log["role"] == "log"
    assert log["aria-live"] == "polite"


def test_typing_indicator_and_handoff_banner(page: _Page) -> None:
    assert page.find("div", id="typing")
    (banner,) = page.find("div", id="handoff-banner")
    assert banner["role"] == "status"


def test_trace_panel_starts_closed_and_opens_from_a_labelled_button(page: _Page) -> None:
    # Q-040: a side panel, so opening the trace never squeezes the conversation.
    (panel,) = page.find("aside", id="trace-panel")
    assert "hidden" in panel
    assert panel["aria-labelledby"]
    (toggle,) = page.find("button", aria_controls="trace-panel", aria_expanded="false")
    assert toggle["type"] == "button"
    assert page.find("button", id="trace-close")


def test_app_fills_the_window_so_only_the_conversation_scrolls(html: str, page: _Page) -> None:
    # Regression: with min-height the page grew with each message and pushed the input down.
    (rule,) = re.findall(r"\n  \.app \{([^}]*)\}", html)
    assert re.search(r"(?<!-)height: 100dvh", rule)
    assert "min-height" not in rule
    (log,) = page.find("main", id="messages")
    assert log["tabindex"] == "0"  # a scroll area must be reachable with the keyboard
    (jump,) = page.find("button", id="scroll-end")
    assert "hidden" in jump


def test_citation_chips_expand_the_snippet(html: str) -> None:
    # Chips are buttons that toggle the cited fragment (aria-expanded) below the reply.
    assert "aria-expanded" in html
    assert "citation-chip" in html


def test_trace_panel_shows_tools_arguments_latency_tokens_and_cost(html: str) -> None:
    for field in ("tools", "latency_ms", "tokens_in", "tokens_out", "cost_usd"):
        assert field in html


def test_trace_names_the_key_figures_for_non_technical_readers(html: str) -> None:
    # Spec 5.6: the panel must tell someone who is not technical what the agent did.
    for label in ("Tiempo de respuesta", "Tokens", "Coste", "Herramientas", "Detalles técnicos"):
        assert f'"{label}"' in html


def test_page_posts_to_chat_and_renders_text_safely(html: str) -> None:
    assert re.search(r"fetch\(\s*['\"]/chat['\"]", html)
    assert "innerHTML" not in html  # replies and snippets are text, never markup


def test_debug_lists_each_tool_call_with_its_arguments(make_service: Callable[..., Any]) -> None:
    stay = {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2}
    service, _ = make_service(
        [scripted_tool_use(("check_availability", stay)), scripted_text("Hay habitaciones.")]
    )
    with TestClient(create_app(Settings(debug_trace=True), service)) as chat:
        body = chat.post("/chat", json={"message": "¿Hay sitio del 20 al 23 de diciembre?"}).json()

    (call,) = body["debug"]["tools"]
    assert call["name"] == "check_availability"
    assert call["input"] == stay
    assert call["is_error"] is False
    assert call["latency_ms"] >= 0
    assert body["debug"]["tools_called"] == ["check_availability"]
