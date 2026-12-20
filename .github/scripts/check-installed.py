"""Smoke check the installed package, never the source on PYTHONPATH."""

import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import knowquarry
from knowquarry import claude_code, claude_plan, codex, config, ui  # noqa: F401
from knowquarry.analysis import SECTIONS, validate

repo = Path(sys.argv[1])
version = sys.argv[2]
assert importlib.metadata.version("knowquarry") == version
package = Path(knowquarry.__file__).resolve().parent
assert package.is_relative_to(Path(sys.prefix).resolve()), package
resources = {
    "skill/SKILL.md": "skills/deep-learning/SKILL.md",
    "skill/contract.md": "skills/deep-learning/contract.md",
    "profiles/general.yaml": "profiles/general.yaml",
    "codex-evals/run-001/baseline.json": "evals/v1-codex/run-001/baseline.json",
    "codex-evals/run-002/scores.json": "evals/v1-codex/run-002/scores.json",
    "profiles/ai-engineering.yaml": "profiles/ai-engineering.yaml",
}
for installed, source in resources.items():
    assert (package / installed).read_bytes() == (repo / source).read_bytes(), installed
for profile in ("general", "ai-engineering"):
    assert (
        json.loads((package / "profiles" / f"{profile}.yaml").read_bytes())["name"]
        == profile
    )

# The provider schemas live in Python; assert the installed schemas and validator work.
for runtime in (codex, claude_code):
    schema = runtime.RESPONSE_SCHEMA
    assert set(schema["required"]) == {"schema_version", "source_id", "items"}
    items = schema["properties"]["items"]["items"]
    assert set(items["properties"]) == {"section", "kind", "refs", "span", "text"}
assert "Walkthrough" in SECTIONS
result = validate(
    {
        "schema_version": 1,
        "source_id": "local:demo",
        "items": [
            {
                "section": "Walkthrough",
                "kind": "source_claim",
                "refs": ["s0001"],
                "span": ["s0001", "s0001"],
                "text": "Synthetic excerpt.",
            }
        ],
    },
    "local:demo",
    [{"id": "s0001"}],
)
assert result["covered"] == 1 and result["coverage"] == "partial"

# config.dumps is the configuration template, and it must round-trip on a clean install.
with tempfile.TemporaryDirectory() as directory:
    home = Path(directory)
    # This script runs on the clean wheel and again on the exact PyPI install.
    command = Path(sys.executable).with_name("knowquarry")
    env = os.environ | {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "xdg")}
    for flag in ("--version", "-V"):
        result = subprocess.run(
            [str(command), flag],
            cwd=home,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        assert (result.stdout, result.stderr) == (f"knowquarry {version}\n", ""), result
    assert not any(home.iterdir()), (
        "Version commands wrote workspace or configuration files"
    )

    settings = config.Config(workspace=home / "workspace")
    location = home / "config.toml"
    config.save(settings, location)
    assert config.load(location) == settings
    try:
        config.parse(config.dumps(settings) + '\napi_key = "not allowed"\n')
    except config.ConfigError:
        pass
    else:
        raise AssertionError("Configuration accepted an unrecognized credential field")

print(
    f"Installed {version}: {len(resources)} bundled files, schemas, version flags, and configuration verified"
)
