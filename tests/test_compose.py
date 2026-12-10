"""Acceptance tests for T5.1: the Docker Compose stack with n8n, n8n-init and Mailpit.

``make up`` itself needs Docker; these checks read docker-compose.yml so CI can run them.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
N8N_IMAGE = "n8nio/n8n:3.5.4"  # docs/open_questions.md Q-011
N8N_HOME = "/home/node/.n8n"


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    return data


@pytest.fixture(scope="module")
def services(compose: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = compose["services"]
    return result


def _environment(service: dict[str, Any]) -> dict[str, str]:
    env = service.get("environment", {})
    assert isinstance(env, dict), "use the mapping form of environment"
    return {str(key): str(value) for key, value in env.items()}


def test_stack_has_the_milestone_5_services(services: dict[str, Any]) -> None:
    assert {"bookings", "n8n", "n8n-init", "mailpit"} <= services.keys()


@pytest.mark.parametrize("name", ["n8n", "n8n-init"])
def test_n8n_image_is_pinned_to_the_researched_version(services: dict[str, Any], name: str) -> None:
    assert services[name]["image"] == N8N_IMAGE


def test_every_image_has_an_explicit_tag(services: dict[str, Any]) -> None:
    for name, service in services.items():
        image = service.get("image")
        if image is None:
            assert "build" in service, f"{name} needs an image or a build"
            continue
        tag = image.split("@")[0].rpartition(":")[2]
        assert ":" in image, f"{name}: {image} has no tag"
        assert tag not in {"latest", "stable", "beta", "next"}, f"{name}: {image} is not pinned"


def test_published_ports(services: dict[str, Any]) -> None:
    def ports(name: str) -> set[str]:
        return {str(port).split(":")[-1] for port in services[name].get("ports", [])}

    assert "5678" in ports("n8n")
    assert {"8025", "1025"} <= ports("mailpit")
    assert "8001" in ports("bookings")


def test_n8n_starts_after_the_import(services: dict[str, Any]) -> None:
    depends = services["n8n"]["depends_on"]
    assert depends["n8n-init"]["condition"] == "service_completed_successfully"
    assert "mailpit" in depends


def test_n8n_init_runs_once_with_its_own_script(services: dict[str, Any]) -> None:
    init = services["n8n-init"]
    assert init.get("restart", "no") == "no"
    assert init["entrypoint"][0] == "/bin/sh"
    assert any("/workflows" in str(volume) for volume in init["volumes"])
    assert any("/credentials" in str(volume) for volume in init["volumes"])


def test_n8n_and_init_share_the_data_volume(
    compose: dict[str, Any], services: dict[str, Any]
) -> None:
    def data_volume(name: str) -> str:
        found = [v.split(":")[0] for v in services[name]["volumes"] if f":{N8N_HOME}" in v]
        assert found, f"{name} does not mount {N8N_HOME}"
        return found[0]

    assert data_volume("n8n") == data_volume("n8n-init")
    assert data_volume("n8n") in compose["volumes"], "use a named volume"


@pytest.mark.parametrize("name", ["n8n", "n8n-init"])
def test_n8n_environment(services: dict[str, Any], name: str) -> None:
    env = _environment(services[name])
    assert env["N8N_BLOCK_ENV_ACCESS_IN_NODE"] == "false"  # spec 9.1, Q-011
    assert "Europe/Madrid" in env["GENERIC_TIMEZONE"]
    assert "Europe/Madrid" in env["TZ"]


SECRET_NAMES = ("HANDOFF_WEBHOOK_SECRET", "INTERNAL_API_KEY", "BOOKINGS_API_KEY")


def test_secrets_come_from_the_environment_only(services: dict[str, Any]) -> None:
    for name, service in services.items():
        env = _environment(service)
        for secret in SECRET_NAMES:
            if secret in env:
                assert re.fullmatch(r"\$\{" + secret + r":\?[^}]*\}", env[secret]), (
                    f"{name}.{secret} must be required from the environment, not written here"
                )


def test_stack_make_targets_use_compose() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    for target in ("up", "down", "n8n-export", "n8n-import"):
        recipe = re.search(rf"^{target}:.*\n((?:\t.*\n)+)", makefile, flags=re.MULTILINE)
        assert recipe, f"missing target {target}"
        assert "not_implemented" not in recipe.group(1)
        assert "$(COMPOSE)" in recipe.group(1)
