"""What git keeps out of the repository must not slip into the container image either.

Twice a new local folder was added to .gitignore and forgotten here (trained weights, then the
label review sheet).
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def entries(name: str) -> list[str]:
    path = ROOT / name
    if not path.exists():
        pytest.skip(f"{name} is not here (running outside the repository)")
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith(("#", "!"))]


def test_local_backend_folders_git_ignores_stay_out_of_the_image():
    local = [e.rstrip("/*") for e in entries(".gitignore") if e.startswith("code/backend/")]
    excluded = set(entries(".dockerignore"))

    assert local, "the check below would pass on an empty list"
    assert [path for path in local if path not in excluded] == []


def test_secrets_and_databases_stay_out_of_the_image():
    wanted = {"**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/secrets", "**/*.sqlite3"}

    assert wanted <= set(entries(".dockerignore"))
