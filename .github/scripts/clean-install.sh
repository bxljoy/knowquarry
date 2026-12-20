#!/bin/sh
# Validate an already-built wheel, or build one for standalone/local CI use.
# Usage: clean-install.sh NEW_OUTPUT_DIR [PYTHON [ABSOLUTE_WHEEL_PATH]]
set -eu
out="$1"
python="${2:-3.12}"
wheel="${3:-}"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$(dirname "$out")"
mkdir "$out"
out="$(cd "$out" && pwd)"
cd "$repo"
if [ -z "$wheel" ]; then
    # uv builds the wheel from the sdist by default.
    uv build -q --no-create-gitignore --python "$python" --build-constraints .github/release-build-constraints.txt -o "$out/bundle/dist"
    uv run --no-project --python "$python" python .github/scripts/release.py seal "$out/bundle"
    wheel=$(uv run --no-project --python "$python" python .github/scripts/release.py verify "$out/bundle")
fi
uv export -q --locked --no-dev --no-hashes --no-emit-project -o "$out/constraints.txt"
uv venv -q --python "$python" "$out/venv"
bin="$out/venv/bin"
version=$("$bin/python" -I "$repo/.github/scripts/release.py" version)
uv pip install -q --python "$bin/python" -c "$out/constraints.txt" "$wheel"
cd "$out"
"$bin/python" -I "$repo/.github/scripts/check-installed.py" "$repo" "$version"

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
PATH="$bin:$PATH" sh "$repo/examples/local-library.sh" >/dev/null

uv pip uninstall -q --python "$bin/python" knowquarry
test ! -e "$bin/knowquarry"
echo "clean install verified"
