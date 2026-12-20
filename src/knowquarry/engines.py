"""The AI engines a user can choose, and the one place their settings are worked out.

Setup, Settings, the Dashboard, `doctor`, single analysis and batches all read engine names,
billing, defaults and readiness here. Nothing in this module runs a model, signs in or
switches from one engine to another.
"""

import math
from dataclasses import dataclass
from types import ModuleType

from . import claude_code, codex

# A saved effort of None means Medium wherever the model supports it.
PROVIDER_DEFAULT = "default"  # Saved when the user prefers the provider's own effort.
RECOMMENDED = "recommended"  # Shown in Settings, saved as None.
CHOOSE = "?"  # Never saved or sent: the user has to pick an effort first.


@dataclass(frozen=True)
class Engine:
    adapter: ModuleType
    name: str
    choice: str  # As offered in setup.
    route: str  # Who receives a transcript, and through what.
    sign_in: str
    billing: str  # One line for the settings summary.
    models: tuple  # Offered when the CLI can't list its own.
    default_model: str | None  # For new setups. None is the provider's default.
    needs_budget: bool


ENGINES = {
    "codex": Engine(
        adapter=codex,
        name="Codex",
        choice="Codex with your ChatGPT plan",
        route="OpenAI via Codex",
        sign_in="ChatGPT login",
        billing="Your ChatGPT plan and its limits",
        models=("gpt-6.2-sol", "gpt-6-luna"),
        default_model=None,
        needs_budget=False,
    ),
    "claude-code": Engine(
        adapter=claude_code,
        name="Claude Code",
        choice="Claude Code with your API key, billed per call",
        route="Anthropic via Claude Code",
        sign_in="ANTHROPIC_API_KEY",
        billing="Your Anthropic API key, with a budget per analysis",
        models=("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"),
        default_model="claude-opus-5-5",
        needs_budget=True,
    ),
}


@dataclass(frozen=True)
class Readiness:
    """Whether an engine could run now, as far as that can be known without a model call."""

    ready: bool
    detail: str
    hint: str = ""

    def __str__(self):
        return f"{self.detail} {self.hint}".strip()


def readiness(key, facts):
    """Judge what an adapter's `detect()` reported."""
    if key == "codex":
        if not facts.get("installed"):
            return Readiness(
                False,
                "Codex isn't installed.",
                "Install the official Codex CLI, then sign in with ChatGPT.",
            )
        login = facts.get("login")
        if login == "chatgpt":
            return Readiness(True, "Codex is signed in with ChatGPT.")
        return {
            "api_key": Readiness(
                False,
                "Codex is signed in with an API key.",
                "KnowQuarry needs a ChatGPT sign-in here and never bills an API key silently.",
            ),
            "signed_out": Readiness(
                False,
                "Codex isn't signed in.",
                "Sign in with ChatGPT through `codex login`.",
            ),
        }.get(
            login,
            Readiness(
                False,
                "Couldn't check the Codex sign-in.",
                "Run `codex login status` to see why.",
            ),
        )
    if not facts.get("installed"):
        return Readiness(
            False,
            "Claude Code isn't installed.",
            "Install the official Claude Code CLI and set ANTHROPIC_API_KEY.",
        )
    if not facts.get("supported"):
        version = facts.get("version")
        needed = ".".join(map(str, claude_code.MINIMUM_VERSION))
        return Readiness(
            False,
            f"Claude Code {version.split()[0]} is too old."
            if version
            else "Couldn't read the Claude Code version.",
            f"Update it to {needed} or later.",
        )
    if not facts.get("key"):
        return Readiness(
            False,
            "ANTHROPIC_API_KEY isn't set.",
            "Set it in the environment that starts KnowQuarry, which never stores it.",
        )
    return Readiness(
        True,
        "Claude Code is installed and ANTHROPIC_API_KEY is set.",
        "Whether the key works is only known when an analysis runs.",
    )


def detect(key):
    return readiness(key, ENGINES[key].adapter.detect())


def suggest(ready):
    """The engine to preselect when nothing is saved, or None if the user has to choose."""
    if len(ready) > 1:
        return None
    return ready[0] if ready else "mock"


def model_efforts(key, model):
    return ENGINES[key].adapter.model_efforts(model) if key in ENGINES else ()


def effort_label(effort):
    return effort.capitalize() if effort else "Provider default"


def saved_effort_label(cfg):
    if cfg.model is None or cfg.reasoning_effort == PROVIDER_DEFAULT:
        return "Provider default"
    return (cfg.reasoning_effort or "Medium, if the model supports it").capitalize()


def effort_choice(saved, levels):
    """Picker options, the preselected value, and a note if the user has to decide."""
    options = [(effort_label(level), level) for level in ("", *levels)]
    if saved is None:
        return options, "medium" if "medium" in levels else "", ""
    if saved == PROVIDER_DEFAULT or saved in levels:
        return options, "" if saved == PROVIDER_DEFAULT else saved, ""
    note = (
        f"Your saved effort, {effort_label(saved)}, "
        + ("isn't available" if levels else "couldn't be confirmed")
        + " for this model. Choose one to continue."
    )
    return [("Choose an effort level", CHOOSE), *options], CHOOSE, note


def budget(text):
    """A positive, finite amount in USD, or None."""
    try:
        amount = float(text)
    except ValueError:
        return None
    return amount if math.isfinite(amount) and amount > 0 else None


def requested(settings, *, effort=True):
    """What will be asked of the provider. It may not confirm what it used."""
    engine = ENGINES[settings.provider]
    lines = [
        f"Provider: {engine.route}",
        f"Sign-in: {engine.sign_in}",
        f"Requested model: {settings.model or 'Provider default'}",
    ]
    if effort:
        lines.append(f"Requested effort: {effort_label(settings.reasoning_effort)}")
    lines += [
        f"Profile: {settings.profile}",
        f"Output language: {settings.output_language}",
    ]
    return "\n".join(lines)


def billing(settings, count=1):
    """What sending `count` transcripts costs, and who applies any limit."""
    if not ENGINES[settings.provider].needs_budget:
        return (
            "This uses your ChatGPT login and plan limits, not API-key billing. "
            "If eligible, your account may use ChatGPT credits."
        )
    amount = settings.max_budget_usd
    limit = (
        ""
        if amount is None
        else f": up to ${amount:,.2f} each, ${amount * count:,.2f} in total"
    )
    return (
        f"This is billed to your Anthropic API key{limit}. "
        "Claude Code applies the budget; KnowQuarry has no separate cap."
    )
