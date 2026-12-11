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


# T8.3: the whole stack, agent included, in Compose -------------------------------------------

ONE_OFF_JOBS = {"n8n-init", "ingest"}
DOCKERFILES = sorted(ROOT.glob("services/*/Dockerfile"))


def test_stack_has_the_agent_and_its_ingest_job(services: dict[str, Any]) -> None:
    assert {"agent", "ingest", "bookings", "n8n", "n8n-init", "mailpit"} <= services.keys()
    assert services["ingest"].get("restart", "no") == "no"


def test_every_long_running_service_has_a_healthcheck(services: dict[str, Any]) -> None:
    for name, service in services.items():
        if name not in ONE_OFF_JOBS:
            assert service.get("healthcheck", {}).get("test"), f"{name} has no healthcheck"


def test_every_dependency_waits_for_a_condition(services: dict[str, Any]) -> None:
    for name, service in services.items():
        depends = service.get("depends_on", {})
        assert isinstance(depends, dict), f"{name}: use the long form of depends_on"
        for target, options in depends.items():
            expected = (
                "service_completed_successfully" if target in ONE_OFF_JOBS else "service_healthy"
            )
            assert options["condition"] == expected, f"{name} -> {target}"


def test_the_agent_starts_after_the_index_and_the_bookings_api(services: dict[str, Any]) -> None:
    assert {"ingest", "bookings"} <= services["agent"]["depends_on"].keys()


def test_the_agent_publishes_the_demo_page_port(services: dict[str, Any]) -> None:
    assert any(str(port).endswith(":8000") for port in services["agent"]["ports"])


def test_the_ingest_job_only_indexes_an_empty_index(services: dict[str, Any]) -> None:
    ingest = services["ingest"]
    assert ingest["entrypoint"][-1] == "agent.rag.ingest"
    assert ingest["command"] == ["--if-empty"]


def test_data_lives_in_named_volumes(compose: dict[str, Any], services: dict[str, Any]) -> None:
    for name, service in services.items():
        for volume in service.get("volumes", []):
            source = str(volume).split(":")[0]
            if not source.startswith((".", "/", "~", "$")):
                assert source in compose["volumes"], f"{name}: {source} is not declared"

    def data_volume(name: str) -> str:
        return next(v.split(":")[0] for v in services[name]["volumes"] if v.endswith(":/data"))

    assert data_volume("agent") == data_volume("ingest")


def test_the_agent_container_uses_the_container_network(services: dict[str, Any]) -> None:
    env = _environment(services["agent"])
    assert env["BOOKINGS_BASE_URL"] == "http://bookings:8001"
    assert env["N8N_BASE_URL"] == "http://n8n:5678"
    assert env["CHROMA_PATH"].startswith("/data/")
    assert env["AGENT_DB_PATH"].startswith("/data/")


def test_n8n_calls_the_agent_container_by_default(services: dict[str, Any]) -> None:
    assert _environment(services["n8n"])["AGENT_BASE_URL"].endswith(":-http://agent:8000}")


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.parent.name)
def test_images_run_as_a_non_root_user(dockerfile: Path) -> None:
    users = re.findall(r"^USER\s+(\S+)", dockerfile.read_text(encoding="utf-8"), re.MULTILINE)
    assert users, f"{dockerfile} has no USER"
    assert users[-1] not in {"root", "0"}


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.parent.name)
def test_images_have_a_healthcheck_and_pinned_bases(dockerfile: Path) -> None:
    text = dockerfile.read_text(encoding="utf-8")
    assert re.search(r"^HEALTHCHECK ", text, re.MULTILINE)
    for image in re.findall(r"^FROM\s+(\S+)|--from=(\S+)", text, re.MULTILINE):
        name = image[0] or image[1]
        assert re.search(r":\d+\.\d+\.\d+", name), f"{name} is not pinned to a patch version"


def test_both_service_images_exist() -> None:
    assert {path.parent.name for path in DOCKERFILES} == {"agent", "bookings"}


def test_the_build_context_never_sends_env_files() -> None:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert lines[next(i for i, line in enumerate(lines) if not line.startswith("#"))] == "*"
    assert not any(line.startswith("!") and ".env" in line for line in lines)


def test_make_demo_builds_and_waits_for_the_whole_stack() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = re.search(r"^demo:.*\n((?:\t.*\n)+)", makefile, flags=re.MULTILINE)
    assert recipe
    assert "uvicorn" not in recipe.group(1), "the agent runs in Compose, not on the host"
    up = re.search(r"^up:.*\n\t(.+)$", makefile, flags=re.MULTILINE)
    assert up and "--build" in up.group(1) and "--wait" in up.group(1)
