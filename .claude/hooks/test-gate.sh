#!/bin/bash
# Claude Code `Stop` hook: run the fast checks for what changed before a turn ends.
# Exit 2 sends the failure back to Claude. Exit 0 lets the turn end.
# The full suite is CI's job. Tested by tests/test_stop_gate.py. Works with bash 3.2 (macOS).
set -u

MAX_RETRIES=2
# Stop hung checks before the hook's own `timeout` in settings.json: that one ends the hook
# without a word, so the turn would end as if nothing was wrong.
LIMIT=${KNOWQUARRY_TEST_GATE_LIMIT:-50}

# Test files by route, each tests/test_NAME.py. A route takes 14 to 19 s on a Mac with 8 cores.
CORE="identity notes evidence search note_text config transcript_view transcript_text cli answers release"
ENGINE="runtime_call codex claude_code claude_plan"
PROMPTS="runtime_call codex claude_code runtime_golden"
YOUTUBE="bounded_discovery youtube access install"
LIBRARY="tags library_filter"
VIEWS="batch batch_ui search_ui evidence_ui"
ASK="ask_ui"
ANTIGRAVITY="antigravity_switch antigravity_process_scan antigravity_home"
STAGE0="antigravity_stage0a"
UI="ui" # Runs without CORE, to save time.
GATE="stop_gate"
BROAD="runtime_call codex claude_code bounded_discovery install antigravity_switch antigravity_process_scan evidence_ui search_ui"
FAST=" $CORE $ENGINE $PROMPTS $YOUTUBE $LIBRARY $VIEWS $ASK $ANTIGRAVITY $STAGE0 $UI $GATE "

# A message for the person. Claude Code shows `systemMessage`, not plain output.
say() { jq -n --arg text "Test gate: $1" '{systemMessage: $text}'; }

command -v jq >/dev/null 2>&1 || {
  echo '{"systemMessage": "Test gate: skipped, because jq is not installed."}'
  exit 0
}
input=$(cat)
cwd=$(jq -r '.cwd // empty' <<<"$input" 2>/dev/null)
session=$(jq -r '.session_id // "none"' <<<"$input" 2>/dev/null | tr -cd 'A-Za-z0-9_-')
active=$(jq -r '.stop_hook_active // false' <<<"$input" 2>/dev/null)

# From `cwd`, not CLAUDE_PROJECT_DIR: that one can name another worktree.
[ -n "$cwd" ] && root=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null) || exit 0
cd "$root" || exit 0

# --- state, per worktree and session -------------------------------------------------
state="$(git rev-parse --absolute-git-dir)/claude-test-gate/${session:-none}"
mkdir -p "$state" || exit 0
# Only a new turn resets the count. Each fix changes the files, so that must not.
[ "$active" = true ] || echo 0 >"$state/retries"

# --- what changed --------------------------------------------------------------------
default=$(git symbolic-ref -q --short refs/remotes/origin/HEAD) || default=origin/main
base=$(git merge-base HEAD "$default" 2>/dev/null) ||
  base=$(git merge-base HEAD main 2>/dev/null) || base=""

changed() {
  git status --porcelain --untracked-files=all --no-renames -z |
    while IFS= read -r -d '' entry; do printf '%s\0' "${entry:3}"; done
  [ -z "$base" ] || git diff --name-only --no-renames -z "$base" HEAD
}

routes=" "
edited=""
slow=""
add() { case "$routes" in *" $1 "*) ;; *) routes="$routes$1 " ;; esac; }

while IFS= read -r -d '' path; do
  case "$path" in
  .DS_Store | */.DS_Store) ;;
  # These look like docs or settings, but the product or its tests read them.
  skills/deep-learning/* | profiles/*) add prompts ;;
  tests/data/*) add prompts ;;
  tests/fixtures/antigravity/*) add antigravity ;;
  tests/fixtures/*) add core ;;
  evals/v1-codex/*.json | pyproject.toml | uv.lock) add broad ;;
  .github/scripts/* | examples/*.sh) add core ;;
  .claude/hooks/* | .claude/settings.json) add gate ;;
  .claude/skills/*.md) ;;
  .claude/skills/*) add driver ;;
  evals/antigravity/*.md) ;;
  evals/antigravity/*) add stage0 ;;
  # Docs, settings and one-off scripts that no test reads.
  *.md | docs/* | research/* | evals/* | .github/* | .claude/* | LICENSE | .gitignore) ;;

  src/knowquarry/codex.py | src/knowquarry/claude_*.py | src/knowquarry/runtime.py | \
    src/knowquarry/engines.py | src/knowquarry/analysis.py) add engine ;;
  src/knowquarry/youtube.py | src/knowquarry/collection.py | \
    src/knowquarry/subscriptions_ui.py | src/knowquarry/install.py) add youtube ;;
  src/knowquarry/library_*.py | src/knowquarry/tags*.py) add library ;;
  src/knowquarry/batch*.py | src/knowquarry/search_ui.py | \
    src/knowquarry/evidence_ui.py) add views ;;
  src/knowquarry/ask_ui.py) add ask ;;
  src/knowquarry/antigravity.py) add antigravity ;;
  src/knowquarry/ui.py) add ui ;;

  tests/fake_codex.py | tests/fake_claude.py) add engine ;;
  tests/fake_antigravity.py) add antigravity ;;
  tests/demo_*.py | tests/live_*.py) add lint ;;
  tests/test_stop_gate.py) add gate ;;
  tests/test_ui.py) add ui ;;
  tests/test_*.py)
    add core
    name=${path#tests/test_}
    name=${name%.py}
    case "$FAST" in
    *" $name "*) edited="$edited $name" ;;
    *) slow="$slow $path" ;;
    esac
    ;;
  *) add broad ;; # The rest of src, shared test helpers and anything unknown.
  esac
done < <(changed)
[ "$routes" != " " ] || exit 0

# --- seen before? --------------------------------------------------------------------
fingerprint=$({
  git rev-parse -q --verify HEAD
  git diff --cached --binary --no-ext-diff --no-textconv
  echo "-- unstaged"
  git diff --binary --no-ext-diff --no-textconv
  git ls-files --others --exclude-standard -z | while IFS= read -r -d '' path; do
    case "$path" in (.DS_Store | */.DS_Store) continue ;; esac
    printf '%s\n' "$path"
    git hash-object --no-filters -- "$path" 2>/dev/null
  done
} | git hash-object --stdin)

# Passed, or still red but already handed to the person.
grep -qxF "$fingerprint" "$state/done" 2>/dev/null && exit 0

reject() { # Send the stored failure to Claude, or hand back after MAX_RETRIES.
  retries=$(cat "$state/retries" 2>/dev/null || echo 0)
  if [ "$retries" -ge "$MAX_RETRIES" ]; then
    echo "$fingerprint" >>"$state/done"
    say "checks are STILL RED after $MAX_RETRIES automatic retries. Handing back to you. Last output: $state/failure"
    exit 0
  fi
  echo $((retries + 1)) >"$state/retries"
  {
    echo "Test gate: fast checks failed (retry $((retries + 1)) of $MAX_RETRIES). Fix the cause, then finish."
    cat "$state/failure"
  } >&2
  exit 2
}
[ "$(cat "$state/red" 2>/dev/null)" != "$fingerprint" ] || reject

# --- run -----------------------------------------------------------------------------
# Never install anything here: a new worktree has no .venv until someone runs `uv sync`.
python="$root/.venv/bin/python"
# knowquarry is only looked up, not imported: an error in its code must fail the checks.
ready='import importlib.util as u, pytest, ruff, textual, xdist; assert u.find_spec("knowquarry")'
if ! { [ -x "$python" ] && "$python" -c "$ready"; } >/dev/null 2>&1; then
  say "skipped, nothing was tested. This worktree has no complete .venv. Run: uv sync --locked --python 3.12"
  exit 0
fi
export PATH="$root/.venv/bin:$PATH" # Some tests start `knowquarry` by name.

names=""
areas=0
for route in $routes; do
  case "$route" in
  prompts) names=$PROMPTS ;;
  engine) names=$ENGINE ;;
  youtube) names=$YOUTUBE ;;
  library) names=$LIBRARY ;;
  views) names=$VIEWS ;;
  ask) names=$ASK ;;
  antigravity) names=$ANTIGRAVITY ;;
  stage0) names=$STAGE0 ;;
  ui) names=$UI ;;
  broad) names=$BROAD ;;
  *) continue ;;
  esac
  areas=$((areas + 1))
done
[ "$areas" -le 1 ] || names=$BROAD # Several areas: a bit of each instead of everything.
case "$routes" in
" ui " | " ui gate " | " gate ui ") ;;
*) [ "$areas" -eq 0 ] && [[ "$routes" != *" core "* ]] || names="$CORE $names" ;;
esac
names="$names$edited"
case "$routes" in *" gate "*) names="$names $GATE" ;; esac

files=()
seen=" "
for name in $names; do
  file="tests/test_$name.py"
  case "$seen" in *" $name "*) continue ;; esac
  seen="$seen$name "
  [ ! -f "$file" ] || files+=("$file")
done

work=$(mktemp -d) || exit 0
trap 'rm -rf "$work"' EXIT
: >"$work/failure"
limited() { # Run a command in its own process group, so that all of it can be stopped.
  local pid
  set -m
  "$@" >"$work/out" 2>&1 </dev/null &
  pid=$!
  set +m
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$SECONDS" -ge "$LIMIT" ]; then
      kill -KILL -- "-$pid"
      wait "$pid"
      echo "Stopped: the checks took more than $LIMIT s. Something may hang, or this computer is very busy." >>"$work/out"
      return 1
    fi
    sleep 0.1
  done 2>/dev/null
  wait "$pid"
}
check() { # check LINES TITLE COMMAND...: on failure keep only the last LINES lines.
  local lines=$1 title=$2
  shift 2
  limited "$@" && return
  { echo "== $title failed"; tail -n "$lines" "$work/out"; } >>"$work/failure"
}

lint=()
for path in src tests .claude/skills .github/scripts/*.py; do
  [ ! -e "$path" ] || lint+=("$path")
done
if [ ${#lint[@]} -gt 0 ]; then
  check 10 "ruff check" "$python" -m ruff check --output-format concise "${lint[@]}"
  check 6 "ruff format --check" "$python" -m ruff format --check "${lint[@]}"
fi
driver=.claude/skills/run-knowquarry/driver.py
if [[ "$routes" == *" driver "* && -f "$driver" ]]; then
  # `run`, not `tui`: that needs packages that are not in .venv.
  check 10 "run-knowquarry driver" "$python" "$driver" --sandbox "$work/sandbox" \
    run knowquarry search waiting
fi
if [ ${#files[@]} -gt 0 ]; then
  check 30 "pytest" "$python" -m pytest -q --tb=short -p no:cacheprovider -n 8 "${files[@]}"
fi

if [ -s "$work/failure" ]; then
  cp "$work/failure" "$state/failure"
  echo "$fingerprint" >"$state/red"
  reject
fi
echo "$fingerprint" >>"$state/done"
[ -z "$slow" ] || say "passed, but these edited tests are too slow to run here:$slow"
exit 0
