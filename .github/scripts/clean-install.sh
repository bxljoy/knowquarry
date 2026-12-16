#!/bin/sh
# Build the sdist and wheel, install the wheel with its locked dependencies into a
# fresh virtual environment, and check what a new user gets. Usage: clean-install.sh OUT PYTHON
set -eu
out="$1"
python="${2:-3.12}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
rm -rf "$out"
mkdir -p "$out"
cd "$repo"
# uv build makes the wheel from the sdist, so files missing from the sdist fail here.
uv build -q -o "$out/dist"
uv export -q --frozen --no-dev --no-hashes --no-emit-project -o "$out/constraints.txt"
uv venv -q --python "$python" "$out/venv"
uv pip install -q --python "$out/venv/bin/python" -c "$out/constraints.txt" "$out"/dist/*.whl
bin="$out/venv/bin"

# Bundled skill and profiles match the repository byte for byte.
"$bin/python" -I - "$repo" <<'PY'
import sys
from pathlib import Path
import knowquarry

package = Path(knowquarry.__file__).parent
repo = Path(sys.argv[1])
expected = {
    package / "skill" / p.name: p for p in (repo / "skills" / "deep-learning").iterdir() if p.is_file()
} | {package / "profiles" / p.name: p for p in (repo / "profiles").iterdir() if p.is_file()}
assert expected, "nothing bundled"
for installed, source in expected.items():
    assert installed.read_bytes() == source.read_bytes(), installed
import knowquarry.ui  # The required UI dependency imports in a clean environment.
print(f"bundled files verified: {len(expected)}")
PY

# No arguments outside a terminal: help on stderr, exit 2, no UI, no config written.
export XDG_CONFIG_HOME="$out/xdg"
set +e
"$bin/knowquarry" </dev/null >"$out/stdout" 2>"$out/stderr"
status=$?
set -e
test "$status" -eq 2
grep -q "setup wizard" "$out/stderr"
test ! -s "$out/stdout"
test ! -e "$XDG_CONFIG_HOME"

# The documented demo runs from the installed command.
cd "$out"
PATH="$bin:$PATH" sh "$repo/examples/local-week.sh" >/dev/null

uv pip uninstall -q --python "$bin/python" knowquarry
test ! -e "$bin/knowquarry"
echo "clean install verified"
