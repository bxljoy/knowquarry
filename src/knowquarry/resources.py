"""Locate the learning skill and profiles that ship with KnowQuarry.

A built wheel carries them inside the package (pyproject's force-include). An editable
install of a source checkout runs from src/ and finds the same files at the repository
root, so neither layout needs a copy.
"""

from pathlib import Path

PACKAGE = Path(__file__).parent
CHECKOUT = (
    PACKAGE.parent.parent
)  # The repository root when running from src/knowquarry.


def _locate(packaged, checkout):
    path = PACKAGE / packaged
    if path.is_dir():
        return path
    source = CHECKOUT / checkout
    if (CHECKOUT / "pyproject.toml").is_file() and source.is_dir():
        return source
    return path  # Missing either way: let the caller's read report it.


def skill_dir():
    return _locate("skill", "skills/deep-learning")


def profiles_dir():
    return _locate("profiles", "profiles")


def evals_dir():
    return _locate("codex-evals", "evals/v1-codex")
