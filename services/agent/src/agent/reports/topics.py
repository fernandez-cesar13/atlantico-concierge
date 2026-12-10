"""Topic of a conversation by keyword rules (docs/spec.md 9.2): cheap and deterministic.

Each topic has keywords in Spanish, English and Galician, matched on whole words after
lowercasing and removing accents. The topic with most hits wins; ties go to the topic listed
first, and a conversation without hits is ``other``.
"""

import re
import unicodedata
from collections.abc import Iterable

OTHER = "other"

# Order matters on ties: specific topics go before the general ones they overlap with
# ("late check-out" also mentions "check-out").
TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "complaint": (
        "queja", "reclamacion", "ruido", "molestia", "sucio", "sucia", "complaint", "noise",
        "noisy", "dirty", "queixa", "barullo",
    ),
    "late_checkout": (
        "late check-out", "late checkout", "salida tardia", "salir mas tarde", "saida tardia",
        "sair mais tarde", "later check-out", "check out later",
    ),
    "parking": ("parking", "aparcamiento", "aparcar", "garaje", "aparcadoiro", "car park"),
    "breakfast": ("desayuno", "breakfast", "almorzo"),
    "booking": (
        "reserva", "reservar", "disponibilidad", "booking", "book", "availability", "reservation",
        "dispoñibilidade",
    ),
    "cancellation": ("cancelar", "cancelacion", "cancel", "cancellation", "anular"),
    "prices": ("precio", "precios", "tarifa", "cuesta", "price", "rate", "cost", "prezo"),
    "check_in_out": (
        "check-in", "check in", "checkin", "check-out", "check out", "checkout", "entrada",
        "salida", "llegada", "arrival", "saida", "chegada",
    ),
    "pets": (
        "mascota", "mascotas", "perro", "perros", "gato", "gatos", "pet", "pets", "dog", "dogs",
        "animal", "animales",
    ),
    "wifi": ("wifi", "wi-fi", "internet"),
    "spa_gym": ("spa", "piscina", "gimnasio", "pool", "gym", "ximnasio"),
    "restaurant_bar": ("restaurante", "cena", "comida", "bar", "restaurant", "dinner", "lunch"),
    "airport_transfer": ("aeropuerto", "traslado", "airport", "transfer", "taxi", "aeroporto"),
    "luggage": ("equipaje", "maleta", "maletas", "consigna", "luggage", "bags", "equipaxe"),
}  # fmt: skip


TOPIC_LABELS_ES: dict[str, str] = {
    "complaint": "quejas",
    "late_checkout": "salida tardía",
    "parking": "aparcamiento",
    "breakfast": "desayuno",
    "booking": "reservas",
    "cancellation": "cancelaciones",
    "prices": "precios",
    "check_in_out": "entrada y salida",
    "pets": "mascotas",
    "wifi": "wifi",
    "spa_gym": "spa y gimnasio",
    "restaurant_bar": "restaurante y bar",
    "airport_transfer": "traslados",
    "luggage": "equipaje",
    OTHER: "otros temas",
}
"""Spanish names of the topics, for the manager's template narrative."""


def normalize(text: str) -> str:
    """Lowercase without accents, so "Cancelación" and "cancelacion" match."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


_PATTERNS: dict[str, re.Pattern[str]] = {
    topic: re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(normalize(word)) for word in words) + r")(?!\w)"
    )
    for topic, words in TOPIC_KEYWORDS.items()
}


def classify_topic(messages: Iterable[str]) -> str:
    """The topic of a conversation from the guest's messages."""
    text = normalize("\n".join(messages))
    best, best_hits = OTHER, 0
    for topic, pattern in _PATTERNS.items():
        hits = len(pattern.findall(text))
        if hits > best_hits:
            best, best_hits = topic, hits
    return best
