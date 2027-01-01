"""The AI engines a user can choose, and the one place their settings are worked out.

Setup, Settings, the Dashboard, `doctor`, single analysis and batches all read engine names,
billing, defaults and readiness here. Nothing in this module runs a model, signs in or
switches from one engine to another.
"""

from dataclasses import dataclass

from . import antigravity, claude_code, claude_plan, codex, config
from .archive import Failure
from .runtime import ErrorCode

# A saved effort of None means Medium wherever the model supports it.
PROVIDER_DEFAULT = "default"  # Saved when the user prefers the provider's own effort.
RECOMMENDED = "recommended"  # Shown in Settings, saved as None.
CHOOSE = "?"  # Never saved or sent: the user has to pick an effort first.
NONE = "none"  # The choice to continue without an engine. Saved as no engine at all.
PREVIEW = "mock"  # Recorded by the removed offline preview. Never an AI note.
MODEL_DEFAULT = ""
MODEL_CUSTOM = ":custom"


@dataclass(frozen=True)
class Engine:
    adapter: object
    name: str
    choice: str  # As offered in setup.
    route: str  # Who receives a transcript, and through what.
    sign_in: str
    billing: str  # One line for the settings summary.
    terms: str  # What sending a transcript uses, shown before consent.
    models: tuple  # Offered when the CLI can't list its own.
    default_model: (
        str | None
    )  # For new setups. None is the provider's default, which is
    # offered only by an engine that has it as its own default.
    disclosure: str = ""  # Setup's summary of what analyses will use.
    sign_in_button: str = ""
    sign_in_command: tuple = ()  # The official CLI's own sign-in, run in the terminal.
    retired: bool = False  # Never offered. Only explains what was saved for it.
    explicit_effort: bool = (
        False  # True when runs must pin a catalog-verified model and effort.
    )

    @property
    def unavailable(self):
        """Why KnowQuarry can't run this engine at all, or None."""
        return self.adapter.UNAVAILABLE


ENGINES = {
    "codex": Engine(
        adapter=codex,
        name="Codex",
        choice="Codex with your ChatGPT plan",
        route="OpenAI via Codex",
        sign_in="ChatGPT login",
        billing="Your ChatGPT plan and its limits",
        terms=(
            "This uses your ChatGPT login and plan limits, not API-key billing. "
            "If eligible, your account may use ChatGPT credits."
        ),
        models=("gpt-6.2-sol", "gpt-6-luna"),
        default_model=None,
        disclosure=(
            "Analyses you start will send that transcript to OpenAI through your ChatGPT "
            "account. You'll be asked before each one. Your plan's usage limits apply, "
            "and eligible accounts may use additional ChatGPT credits."
        ),
        sign_in_button="Sign in with ChatGPT (codex login)",
        sign_in_command=("codex", "login"),
    ),
    "claude-plan": Engine(
        adapter=claude_plan,
        name="Claude Code",
        choice="Claude Code with your Claude plan (Pro / Max)",
        route="Anthropic via Claude Code",
        sign_in="Claude plan login",
        billing="Your Claude plan and its limits",
        terms=(
            "This uses your Claude Pro or Max login and plan limits, not API-key billing. "
            "If you turned on usage credits in your Claude account, Claude may use them "
            "after the plan limit."
        ),
        models=("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"),
        default_model="claude-opus-5-5",
        disclosure=(
            "Analyses you start will send that transcript to Anthropic through your Claude "
            "account. You'll be asked before each one. Your plan's usage limits apply. If "
            "you turned on usage credits there, Claude may use them after the limit."
        ),
        sign_in_button="Sign in with Claude (claude auth login)",
        sign_in_command=("claude", "auth", "login", "--claudeai"),
    ),
    "antigravity": Engine(
        adapter=antigravity,
        name="Antigravity",
        choice="Antigravity with your Google AI plan",
        route="Google via Antigravity",
        sign_in="Google Account login",
        billing="Your Google AI plan and its limits",
        terms=(
            "This uses your Google Account login and Antigravity plan limits, not API-key "
            "billing. The Antigravity CLI cannot prove that your sign-in is a personal "
            "Google AI plan rather than a Workspace Team seat; KnowQuarry relies on your "
            "confirmation plus negative-signal filtering. If AI credit overages are enabled "
            "in your Google account or Antigravity settings, Antigravity may use AI credits "
            "after the plan limit. KnowQuarry never retries or switches engines automatically, "
            "though the Antigravity CLI may retry transient requests internally and update "
            "itself in the background. Antigravity saves each run locally in its CLI "
            "conversation history (not ephemeral), in a separate folder that only "
            "KnowQuarry uses. KnowQuarry deletes these copies on your computer after each run. "
            "If that fails or KnowQuarry is killed, it tries again at its next check and "
            "sends nothing more until they are gone. "
            "Its Google sign-in may be a private file there."
        ),
        models=(),
        default_model="",
        disclosure=(
            "Analyses you start will send that transcript to Google through your Antigravity "
            "CLI account. You'll be asked before each one. The Antigravity CLI cannot prove "
            "personal Google AI plan vs. Workspace Team billing, so KnowQuarry relies on your "
            "confirmation plus negative-signal filtering. Your Google AI plan's usage limits "
            "apply, AI credit overages may apply if enabled in your account, KnowQuarry never "
            "retries automatically (though the Antigravity CLI may retry internally and "
            "self-update), and Antigravity saves each run locally in its CLI conversation "
            "history, in a separate folder that only KnowQuarry uses. KnowQuarry deletes these "
            "copies on your computer after each run. If that fails or KnowQuarry is killed, "
            "it tries again at its next check and sends nothing more until they are gone. Its "
            "Google sign-in may be a private file there."
        ),
        sign_in_button="Sign in with Google (for KnowQuarry)",
        # No `sign_in_command`: `antigravity.sign_in` uses KnowQuarry's own home.
        explicit_effort=True,
    ),
    "claude-code": Engine(  # The removed API-key mode.
        adapter=claude_code,
        name="Claude Code",
        choice="Claude Code with an API key (no longer supported)",
        route="Anthropic via Claude Code",
        sign_in="API key, no longer supported",
        billing="None. Nothing can be sent",
        terms="Nothing can be sent with this engine.",
        models=(),
        default_model=None,
        retired=True,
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


CODEX = {
    "chatgpt": Readiness(True, "Codex is signed in with ChatGPT."),
    "api_key": Readiness(
        False,
        "Codex is signed in with an API key.",
        "KnowQuarry needs a ChatGPT sign-in here and never bills an API key silently.",
    ),
    "signed_out": Readiness(
        False, "Codex isn't signed in.", "Sign in with ChatGPT through `codex login`."
    ),
}
CLAUDE = {
    **{
        plan: Readiness(True, f"Claude Code is signed in with your Claude {name} plan.")
        for plan, name in claude_plan.PLANS.items()
    },
    "api": Readiness(
        False,
        "Claude Code would use an API key or another provider, not a Claude plan.",
        "Check `claude auth status` and your Claude Code settings. KnowQuarry never uses "
        "API billing here.",
    ),
    "other_plan": Readiness(
        False,
        "Claude Code isn't signed in with a Pro or Max plan.",
        "Sign in with one through `claude auth login`.",
    ),
    "signed_out": Readiness(
        False,
        "Claude Code isn't signed in.",
        "Sign in with your Claude plan through `claude auth login`.",
    ),
}
ANTIGRAVITY = {
    "google_ai_plan": Readiness(
        True,
        "Antigravity is signed in with Google. The CLI can't confirm that this is a personal plan.",
    ),
    "signed_out": Readiness(
        False,
        "Antigravity isn't signed in for KnowQuarry.",
        "Sign in with your Google Account through `knowquarry setup`. Your own `agy login` "
        "is separate and isn't used.",
    ),
    "api_or_cloud": Readiness(
        False,
        "Antigravity is configured for an API key, Google Cloud project, or ADC rather "
        "than a personal Google AI plan.",
        "Sign in again with your Google Account through `knowquarry setup`. "
        "KnowQuarry never uses API or cloud billing here.",
    ),
    "other_plan": Readiness(
        False,
        "Antigravity isn't signed in with an eligible personal Google AI plan.",
        "Sign in with your personal Google Account through `knowquarry setup`.",
    ),
    "in_use": Readiness(
        False,
        "Antigravity is busy with another run or sign-in.",
        "Wait for it to finish, then check again.",
    ),
    "unsafe_home": Readiness(
        False,
        "KnowQuarry's own Antigravity folder isn't safe to use.",
        "It must be private and hold no rules, skills, plugins or MCP servers, and "
        "KnowQuarry must be able to delete Antigravity's copies of earlier requests. "
        "See docs/ANTIGRAVITY_ADAPTER.md.",
    ),
}


def _codex(facts):
    if not facts.get("installed"):
        return Readiness(
            False,
            "Codex isn't installed.",
            "Install the official Codex CLI, then sign in with ChatGPT.",
        )
    unknown = Readiness(
        False,
        "Couldn't check the Codex sign-in.",
        "Run `codex login status` to see why.",
    )
    return CODEX.get(facts.get("login"), unknown)


def _claude(facts):
    if not facts.get("installed"):
        return Readiness(
            False,
            "Claude Code isn't installed.",
            "Install the official Claude Code, then sign in with your Claude plan.",
        )
    if not facts.get("supported"):
        return Readiness(
            False,
            "Claude Code is too old, or its version couldn't be read.",
            "Update it with `claude update`.",
        )
    unknown = Readiness(
        False,
        "Couldn't confirm how Claude Code is signed in.",
        "Run `claude auth status` to see why.",
    )
    state = CLAUDE.get(facts.get("login"), unknown)
    if state.ready and facts.get("unused_key"):
        return Readiness(
            True, f"{state.detail} The API key in your environment is not used."
        )
    return state


def _antigravity(facts):
    # Never suggest Google's installer or an update: both bring a file that wasn't tested.
    if not facts.get("installed") or facts.get("problem"):
        reason = facts.get("problem") or "it wasn't found"
        return Readiness(
            False,
            f"KnowQuarry can't use this `agy` file: {reason}.",
            f"Put the tested file at the path in {antigravity.SWITCH}. "
            "See docs/ANTIGRAVITY_ADAPTER.md.",
        )
    if not facts.get("supported"):
        verified = ", ".join(antigravity.VERIFIED_VERSIONS) or "none"
        return Readiness(
            False,
            "Antigravity CLI version isn't on the verified list, or couldn't be read.",
            f"Check again. The tested file is version {verified} (ADR 0009).",
        )
    unknown = Readiness(
        False,
        "Couldn't confirm Antigravity's sign-in and plan quota.",
        "Check again, or sign in again, through `knowquarry setup`.",
    )
    state = ANTIGRAVITY.get(facts.get("login"), unknown)
    if state.ready and facts.get("unused_key"):
        return Readiness(
            True,
            f"{state.detail} The Gemini/Google API key in your environment is not used.",
        )
    return state


def readiness(key, facts):
    """Judge what the engine's `detect()` reported."""
    return blocked(key) or {
        "codex": _codex,
        "claude-plan": _claude,
        "antigravity": _antigravity,
    }[key](facts)


ELSEWHERE = "Choose another engine in Settings."


def blocked(key):
    """Why this engine can't run at all, without checking the computer. Else None."""
    reason = ENGINES[key].unavailable
    return Readiness(False, reason, ELSEWHERE) if reason else None


def offered(key, saved=None):
    """Whether to list this engine as a choice. A saved engine is always listed."""
    if key == saved:
        return True
    engine = ENGINES[key]
    # Nobody else can turn Antigravity on. With the switch set, show why it is refused.
    off = engine.unavailable and not antigravity.SWITCHED
    return not engine.retired and not (key == "antigravity" and off)


def states(found):
    """Readiness of every engine, from the facts of `services.environment_checks`."""
    return {
        # Codex facts are at the top level. A missing entry must never count as ready.
        key: readiness(key, found if key == "codex" else found.get(key, {}))
        for key in ENGINES
    }


def detect(key):
    engine = ENGINES[key]
    if engine.retired or engine.unavailable:
        return readiness(key, {})
    return readiness(key, engine.adapter.detect())


def suggest(ready):
    """The engine to preselect when nothing is saved, or None if the user has to choose."""
    if len(ready) > 1:
        return None
    return ready[0] if ready else NONE


def maker(runtime):
    """Who made a stored note, as shown to the user."""
    if runtime == PREVIEW:
        return "Old preview (no AI)"
    return ENGINES[runtime].name if runtime in ENGINES else runtime


def has_model_catalog(key):
    """Whether this engine discovers models dynamically from its CLI."""
    engine = ENGINES.get(key)
    return (
        engine is not None
        and not engine.retired
        and not engine.unavailable
        and callable(getattr(engine.adapter, "list_models", None))
    )


def list_models(key):
    """Models reported by the engine's own CLI, or None."""
    if not has_model_catalog(key):
        return None
    return ENGINES[key].adapter.list_models()


def probe_models(probes, key):
    """Call `probes.models(key)` when this engine discovers models dynamically."""
    if not has_model_catalog(key):
        return None
    return probes.models(key)


def unless_busy(probe, *args):
    """What a probe found, or why it couldn't look: another run or sign-in is active."""
    try:
        return probe(*args), None
    except Failure as exc:
        if getattr(exc, "code", None) is not ErrorCode.BUSY:
            raise
        return None, ANTIGRAVITY["in_use"]


def recommended_model(key, listed=None):
    """Recommended model for a new setup or engine switch, or None."""
    engine = ENGINES.get(key)
    if engine is None:
        return None
    if engine.default_model:
        return engine.default_model
    recommend = getattr(engine.adapter, "recommended_model", None)
    return recommend(listed) if callable(recommend) else None


def model_options(key, listed, chosen):
    """Picker options and the preselected value. `listed` is what the CLI reported."""
    engine = ENGINES[key]
    models = tuple(listed or engine.models)
    preferred = recommended_model(key, models)
    options = []
    if engine.default_model is None:
        options.append(("Provider default (recommended)", MODEL_DEFAULT))
    for model in models:
        recommended = " (recommended)" if model == preferred else ""
        options.append((f"{model}{recommended}", model))
    if chosen and chosen not in (*models, MODEL_CUSTOM):
        options.append((f"{chosen} (saved)", chosen))
    if engine.explicit_effort:
        if not options:
            options.append(("No supported models available", MODEL_DEFAULT))
        selected = chosen or preferred or (models[0] if models else MODEL_DEFAULT)
        return options, selected
    options.append(("Custom model…", MODEL_CUSTOM))
    return options, chosen or preferred or MODEL_DEFAULT


def model_problem(key, model):
    """Why this engine can't be asked for a model, or an empty text."""
    if model is not None and not config.MODEL.fullmatch(model):
        return "Enter a valid model identifier."
    engine = ENGINES.get(key)
    if engine is None:
        return ""
    check = getattr(engine.adapter, "model_problem", None)
    return check(model) if callable(check) else ""


def model_efforts(key, model):
    engine = ENGINES.get(key)
    if engine is None or engine.retired or engine.unavailable:
        return ()
    return engine.adapter.model_efforts(model)


def effort_label(effort):
    return effort.capitalize() if effort else "Provider default"


def saved_effort_label(cfg):
    engine = ENGINES.get(cfg.runtime)
    if cfg.model is None or cfg.reasoning_effort == PROVIDER_DEFAULT:
        if engine is not None and engine.explicit_effort:
            return "Choose before sending"
        return "Provider default"
    return (cfg.reasoning_effort or "Medium, if the model supports it").capitalize()


def effort_choice(saved, levels, *, allow_default=True):
    """Picker options, the preselected value, and a note if the user has to decide."""
    if not allow_default:
        if not levels:
            return (
                [("No effort levels available", CHOOSE)],
                CHOOSE,
                "Couldn't confirm supported effort levels for this model.",
            )
        options = [(effort_label(level), level) for level in levels]
        if saved is None:
            if "medium" in levels:
                return options, "medium", ""
            return (
                [("Choose an effort level", CHOOSE), *options],
                CHOOSE,
                "Choose an effort level for this model to continue.",
            )
        if saved in levels:
            return options, saved, ""
        label = "Provider default" if saved == PROVIDER_DEFAULT else effort_label(saved)
        note = (
            f"Your saved effort, {label}, isn't available for this model. "
            "Choose one to continue."
        )
        return [("Choose an effort level", CHOOSE), *options], CHOOSE, note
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


def requested(settings):
    """What will be asked of the provider. It may not confirm what it used."""
    engine = ENGINES[settings.provider]
    lines = [
        f"Provider: {engine.route}",
        f"Sign-in: {engine.sign_in}",
        f"Requested model: {settings.model or 'Provider default'}",
        f"Requested effort: {effort_label(settings.reasoning_effort)}",
        f"Profile: {settings.profile}",
        f"Output language: {settings.output_language}",
    ]
    return "\n".join(lines)
