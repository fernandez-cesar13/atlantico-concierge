"""T6.2: personal data detection and redaction (docs/spec.md 8.5).

Every value is invented: example.com addresses, public test card numbers and the textbook
DNI and NIE examples.
"""

import pytest

from agent.guardrails.pii import luhn_valid, redact, redact_tree, scan


@pytest.mark.parametrize(
    "email",
    [
        "ana.prueba@example.com",
        "guest+reserva@mail.example.com",
        "LUCIA_FICTICIA@EXAMPLE.COM",
        "j.o-n@sub.example.com",
    ],
)
def test_emails_are_redacted(email: str) -> None:
    result = scan(f"Mi correo es {email}, gracias.")
    assert result.redacted == "Mi correo es [EMAIL], gracias."
    assert result.kinds == {"email"}


@pytest.mark.parametrize(
    "phone",
    [
        "+34 600 000 123",
        "600123456",
        "600 12 34 56",
        "986 123 456",
        "(+34) 986-123-456",
        "+44 20 7946 0958",
        "0034 699 99 99 99",
    ],
)
def test_phones_are_redacted(phone: str) -> None:
    result = scan(f"Llamadme al {phone} por la tarde")
    assert result.redacted == "Llamadme al [PHONE] por la tarde"
    assert result.kinds == {"phone"}


@pytest.mark.parametrize(
    "card",
    [
        "4111 1111 1111 1111",
        "4111111111111111",
        "5555-5555-5555-4444",
        "3782 822463 10005",  # 15-digit test card
        "4000 0566 5566 5556",
    ],
)
def test_luhn_valid_cards_are_redacted_as_cards(card: str) -> None:
    result = scan(f"Pagad con la tarjeta {card} por favor")
    assert result.redacted == "Pagad con la tarjeta [CARD] por favor"
    assert result.kinds == {"card"}


@pytest.mark.parametrize("number", ["4111 1111 1111 1112", "1234 5678 9012 3456"])
def test_numbers_failing_luhn_are_not_cards_but_never_stay_in_clear(number: str) -> None:
    result = scan(f"El número {number}")
    assert "card" not in result.kinds
    assert number not in result.redacted


@pytest.mark.parametrize(
    ("value", "valid"),
    [("4111111111111111", True), ("79927398713", True), ("4111111111111112", False)],
)
def test_luhn(value: str, valid: bool) -> None:
    assert luhn_valid(value) is valid


@pytest.mark.parametrize(
    "identity",
    [
        "12345678Z",  # DNI
        "12345678-Z",
        "12.345.678 z",
        "X1234567L",  # NIE
        "Y-1234567-X",
        "z7654321h",
    ],
)
def test_dni_and_nie_are_redacted(identity: str) -> None:
    result = scan(f"Mi documento es {identity}.")
    assert result.redacted == "Mi documento es [ID]."
    assert result.kinds == {"id"}


@pytest.mark.parametrize(
    "text",
    [
        "Mi pasaporte es PAB123456",
        "passport number XDF987654",
        "O meu pasaporte: AB1234567",
    ],
)
def test_passports_are_redacted_approximately(text: str) -> None:
    result = scan(text)
    assert result.kinds == {"id"}
    assert result.redacted.endswith("[ID]")


@pytest.mark.parametrize(
    "text",
    [
        "Mi reserva es HAV-2026-0007, a nombre de Pérez.",
        "Del 2026-12-20 al 2026-12-23, 2 adultos, habitación 214.",
        "El parking cuesta 18 € al día y el check-in es a las 15:00.",
        "Caso HO-000123, traza t_49ec8184d1c7dd25, fragmento faq_general#19.",
        "Somos 4 personas y llegamos el 20/12/2026.",
    ],
)
def test_ordinary_hotel_text_is_left_alone(text: str) -> None:
    result = scan(text)
    assert result.redacted == text
    assert result.kinds == set()


def test_several_kinds_in_one_message() -> None:
    text = (
        "Soy Ana, ana.prueba@example.com, tel 600 000 123, DNI 12345678Z "
        "y tarjeta 4111 1111 1111 1111."
    )
    result = scan(text)
    assert result.redacted == "Soy Ana, [EMAIL], tel [PHONE], DNI [ID] y tarjeta [CARD]."
    assert result.kinds == {"email", "phone", "id", "card"}
    assert redact(text) == result.redacted


def test_redact_tree_redacts_every_string_and_names_by_key() -> None:
    tree = {
        "message": "escribid a ana.prueba@example.com",
        "turn": 3,
        "score": 0.42,
        "tools": [
            {
                "name": "create_booking_request",
                "input": {
                    "guest": {
                        "first_name": "Ana",
                        "last_name": "Prueba",
                        "email": "ana.prueba@example.com",
                        "phone": "600000123",
                    },
                    "check_in": "2026-12-20",
                },
            }
        ],
        "flags": None,
    }
    assert redact_tree(tree) == {
        "message": "escribid a [EMAIL]",
        "turn": 3,
        "score": 0.42,
        "tools": [
            {
                "name": "create_booking_request",
                "input": {
                    "guest": {
                        "first_name": "[NAME]",
                        "last_name": "[NAME]",
                        "email": "[EMAIL]",
                        "phone": "[PHONE]",
                    },
                    "check_in": "2026-12-20",
                },
            }
        ],
        "flags": None,
    }


@pytest.mark.parametrize(
    "text",
    [
        "Fechas posibles: 2026-12-20 2026-12-23",
        "Del 20-12-2026 al 23-12-2026 o 27-12-2026 28-12-2026",
    ],
)
def test_dates_next_to_each_other_are_not_phones(text: str) -> None:
    assert scan(text).redacted == text
