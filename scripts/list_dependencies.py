"""Write docs/dependencies.md: every pinned dependency and its version (T8.4).

Python packages come from each workspace ``pyproject.toml`` with the version that ``uv.lock``
fixes; Docker images from ``docker-compose.yml`` and the Dockerfiles; GitHub Actions from the
workflows, with the commit SHA they are pinned to. ``make deps`` runs it, and
``tests/test_security.py`` fails if the file is out of date.
"""

import re
import sys
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "dependencies.md"
WORKSPACE_MEMBERS = ("agent", "bookings", "eval")
LOCAL_IMAGE_TAG = ":local"


def _name(spec: str) -> str:
    """``boto3-stubs[bedrock-runtime]>=1.44`` -> ``boto3-stubs``, normalized as uv.lock does."""
    return re.split(r"[\[<>=~!; ]", spec, maxsplit=1)[0].lower().replace("_", "-")


def _python_section() -> list[str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {package["name"]: package["version"] for package in lock["package"]}
    groups: list[tuple[str, list[str]]] = []
    for path in [*sorted(ROOT.glob("services/*/pyproject.toml")), ROOT / "eval/pyproject.toml"]:
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        groups.append(
            (
                f"`{project['name']}` (`{path.relative_to(ROOT).as_posix()}`)",
                project.get("dependencies", []),
            )
        )
    root = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    groups.append(("Desarrollo (`pyproject.toml`, grupo `dev`)", root["dependency-groups"]["dev"]))

    lines = [
        "## Python",
        "",
        f"`uv.lock` fija {len(locked)} paquetes (directos y transitivos) con versión exacta y "
        "hash. CI instala con `uv sync --locked` y las imágenes con `uv sync --frozen`: si "
        "`pyproject.toml` y `uv.lock` no coinciden, fallan. Dependencias directas:",
    ]
    for title, specs in groups:
        direct = sorted(
            {_name(spec): spec for spec in specs if _name(spec) not in WORKSPACE_MEMBERS}.items()
        )
        lines += ["", f"### {title}", ""]
        if not direct:
            lines.append("Solo paquetes del workspace.")
            continue
        lines += ["| Paquete | Versión fijada | Requisito |", "|---|---|---|"]
        lines += [f"| `{name}` | {locked[name]} | `{spec}` |" for name, spec in direct]
    return lines


def _images() -> list[tuple[str, str]]:
    services: dict[str, list[str]] = {}
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for name, service in compose["services"].items():
        image = service.get("image", "")
        if image and not image.endswith(LOCAL_IMAGE_TAG):
            services.setdefault(image, []).append(name)
    found = {
        image: f"`docker-compose.yml` ({', '.join(names)})" for image, names in services.items()
    }
    for dockerfile in sorted(ROOT.glob("services/*/Dockerfile")):
        text = dockerfile.read_text(encoding="utf-8")
        for image in re.findall(r"^FROM\s+(\S+)|--from=(\S+)", text, flags=re.MULTILINE):
            where = f"`{dockerfile.relative_to(ROOT).as_posix()}`"
            key = image[0] or image[1]
            found[key] = f"{found[key]}, {where}" if key in found else where
    return sorted(found.items())


def _docker_section() -> list[str]:
    lines = ["## Imágenes de Docker", "", "| Imagen | Dónde |", "|---|---|"]
    lines += [f"| `{image}` | {where} |" for image, where in _images()]
    return lines


def _actions_section() -> list[str]:
    actions: dict[str, tuple[str, str]] = {}
    for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = workflow.read_text(encoding="utf-8")
        for action, sha, version in re.findall(
            r"uses:\s*([\w./-]+)@([0-9a-f]{40})\s*#\s*(\S+)", text
        ):
            actions[action] = (version, sha)
    lines = [
        "## GitHub Actions",
        "",
        "Fijadas al SHA del commit, que no se puede mover como una etiqueta.",
        "",
        "| Acción | Versión | Commit |",
        "|---|---|---|",
    ]
    lines += [f"| `{a}` | {version} | `{sha}` |" for a, (version, sha) in sorted(actions.items())]
    return lines


def render() -> str:
    lines = [
        "# Dependencias",
        "",
        "Generado por `make deps` (`scripts/list_dependencies.py`); no se edita a mano.",
        "`tests/test_security.py` falla si no coincide con `uv.lock`, `docker-compose.yml`, "
        "los Dockerfiles y los workflows.",
        "",
        *_python_section(),
        "",
        *_docker_section(),
        "",
        *_actions_section(),
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
