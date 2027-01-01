"""Interactive setup wizard and dashboard (Textual).

Imported only when the interactive UI starts, so CLI subcommands load nothing extra.
All facts and writes go through services.py and config.py.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Checkbox,
    ContentSwitcher,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RadioButton,
    RadioSet,
    Select,
    Static,
)

from . import (
    antigravity,
    batch,
    config,
    engines,
    install,
    resources,
    search,
    services,
    youtube,
)
from .archive import Failure
from .ask_ui import AskScreen
from .batch_ui import PROBLEMS, Ask, BatchChanged, BatchScreen, Session, brief
from .engines import MODEL_CUSTOM, MODEL_DEFAULT
from .evidence_ui import FindEvidenceScreen
from .library_ui import LibraryScreen
from .search_ui import SearchScreen
from .subscriptions_ui import CollectionScreen, SubscriptionsScreen
from .tools_ui import YouTubeSetupScreen, fully_ready, setup_label

LANGUAGES = [
    ("Same as the source", "source"),
    ("English", "en"),
    ("Chinese (Simplified)", "zh-CN"),
    ("Chinese (Traditional)", "zh-TW"),
    ("Japanese", "ja"),
    ("German", "de"),
    ("French", "fr"),
    ("Spanish", "es"),
    ("Swedish", "sv"),
]
NO_ENGINE = "No AI engine for now"
CHOICES = {key: engine.choice for key, engine in engines.ENGINES.items()} | {
    engines.NONE: NO_ENGINE
}
# The Dashboard reports the configured engine itself instead of these rows.
ENGINE_ROWS = {"Codex CLI", "Codex sign-in", "Claude Code", "Antigravity CLI"}
ICONS = {"ok": "✓", "warning": "!", "missing": "✗", "info": "·"}
YOUTUBE_ROWS = {"yt-dlp", "yt-dlp (optional)", "JavaScript runtime", "yt-dlp EJS"}


class Plain(Static):
    """Static text without markup. Paths, titles and check output are data, never markup."""

    def __init__(self, content="", **kwargs):
        super().__init__(content, markup=False, **kwargs)


def sign_in(app, key):
    """Hand the terminal to the official CLI's sign-in. KnowQuarry never sees credentials."""
    if key == "antigravity":  # It signs in to a home folder that only KnowQuarry uses.
        try:
            with app.suspend():
                antigravity.sign_in()
        except Failure as exc:
            app.notify(str(exc), severity="error", markup=False)
        return
    name, *arguments = engines.ENGINES[key].sign_in_command
    executable = shutil.which(name)
    if executable is None:
        return
    with app.suspend():
        subprocess.run([executable, *arguments], check=False)


@dataclass
class Probes:
    """Side effects the UI depends on, replaceable in tests."""

    checks: Callable = services.environment_checks
    models: Callable = engines.list_models
    efforts: Callable = engines.model_efforts
    readiness: Callable = engines.detect
    sign_in: Callable = sign_in
    youtube: Callable = youtube.detect
    install_plan: Callable = install.ytdlp_plan
    install_run: Callable = install.run
    install_verify: Callable = install.verify


def profile_focus(name):
    try:
        return json.loads((resources.profiles_dir() / f"{name}.yaml").read_text())[
            "focus"
        ]
    except (OSError, ValueError, KeyError):
        return ""


def plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def describe(cfg):
    engine = engines.ENGINES.get(cfg.runtime)
    ai = (
        [
            f"AI engine        {engine.name}, {engine.route.split(' via ')[0]}",
            f"Model            {cfg.model or ('Not chosen' if engine.explicit_effort else 'Provider default')}",
            f"Effort           {engines.saved_effort_label(cfg)}",
            f"Sign-in          {engine.sign_in}",
            f"Billing          {engine.billing}",
        ]
        if engine
        else ["AI engine        Not set up"]
    )
    language = {v: k for k, v in LANGUAGES}.get(
        cfg.output_language, cfg.output_language
    )
    return "\n".join(
        [
            f"Workspace        {cfg.workspace}",
            *ai,
            f"Learning profile {cfg.profile}",
            f"Output language  {language}",
            f"Timeout          {cfg.timeout_seconds} s per analysis",
            f"YouTube          {'On (uses your own yt-dlp)' if cfg.youtube else 'Off'}",
        ]
    )


def disclosure(cfg, state=None):
    engine = engines.ENGINES.get(cfg.runtime)
    if engine is not None and engine.unavailable:
        return f"! {engine.terms} {engine.unavailable} Existing notes are kept."
    if engine is not None:
        text = engine.disclosure
        rest = " They never fall back to an API key."
    else:
        return (
            "AI analysis is not set up, so no transcript can be sent. Importing, reading, "
            "searching and YouTube subtitles work without it."
        )
    if state is not None and not state.ready:
        text += f"\n\n! {state} Analyses won't run until then.{rest}"
    return text


class ConfirmReplace(ModalScreen[bool]):
    """Never overwrite an existing configuration without an explicit yes."""

    def __init__(self, before, after):
        super().__init__()
        self.before, self.after = before, after

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Replace the existing configuration?", classes="title")
            yield Plain(self.before, id="before")
            yield Label("with")
            yield Plain(self.after, id="after")
            with Horizontal(classes="buttons"):
                yield Button("Keep existing", id="keep")
                yield Button("Replace", id="replace", variant="warning")

    @on(Button.Pressed)
    def choose(self, event):
        self.dismiss(event.button.id == "replace")


class SetupScreen(Screen):
    BINDINGS: ClassVar = [Binding("escape", "back", "Back")]
    STEPS: ClassVar = [
        "environment",
        "workspace",
        "engine",
        "model",
        "profile",
        "language",
        "youtube",
        "review",
    ]

    def __init__(self, existing=None, notice=""):
        super().__init__()
        self.existing = existing
        self.notice = notice
        self.found = {"installed": False, "login": "unavailable"}
        self.models = {}
        self.model_engine = None
        self.effort = existing.reasoning_effort if existing else None
        self.effort_for = (existing.runtime, existing.model) if existing else None
        self.effort_levels = ()
        self.effort_loaded = None
        self.signing_in = None  # The engine whose sign-in was just opened.
        self.checks = []
        self.youtube_tooling = None
        self.youtube_plan = None
        self.step = 0

    def compose(self) -> ComposeResult:
        e = self.existing
        session = self.app.session_workspace
        workspace = str(e.workspace if e else session or config.default_workspace())
        yield Header()
        yield Plain("", id="wizard-step")
        with ContentSwitcher(initial="environment", id="steps"):
            with VerticalScroll(id="environment"):
                yield Label("Welcome to KnowQuarry", classes="title")
                yield Plain(self.notice, id="notice")
                yield Plain("Checking this computer…", id="checks")
            with VerticalScroll(id="workspace"):
                yield Label(
                    "Where should your knowledge workspace live?", classes="title"
                )
                yield Plain(
                    "Transcripts and learning notes are stored here as plain files.",
                )
                if e and session:
                    yield Plain(
                        f"This is your saved workspace. This session keeps using {session}.",
                        id="workspace-session",
                    )
                yield Input(workspace, id="workspace-path")
                yield Plain("", id="workspace-state")
                yield Checkbox(
                    "Use this folder even though it already contains other files",
                    id="workspace-confirm",
                )
            with VerticalScroll(id="engine"):
                yield Label(
                    "Which AI engine should analyse transcripts?", classes="title"
                )
                with RadioSet(id="engine-choice"):
                    for key, label in CHOICES.items():
                        engine = engines.ENGINES.get(key)
                        closed = engine is not None and bool(engine.unavailable)
                        saved = e is not None and e.runtime == key
                        if engine is not None and not (saved or engines.offered(key)):
                            continue
                        # It can't be chosen, but a saved choice is never replaced.
                        yield RadioButton(
                            label, id=f"engine-{key}", disabled=closed and not saved
                        )
                yield Plain("", id="engine-status")
                yield Button("Sign in", id="sign-in")
                yield Button("Check again", id="check-engine")
            with VerticalScroll(id="model"):
                yield Label("Which model?", classes="title")
                yield Plain("", id="model-help")
                yield Select(
                    [("Provider default (recommended)", MODEL_DEFAULT)],
                    value=MODEL_DEFAULT,
                    allow_blank=False,
                    id="model-choice",
                )
                yield Input(placeholder="Custom model identifier", id="model-name")
                yield Label("Reasoning effort", id="model-effort-label")
                yield Select(
                    [("Recommended", engines.RECOMMENDED)],
                    value=engines.RECOMMENDED,
                    allow_blank=False,
                    id="model-effort",
                )
            with VerticalScroll(id="profile"):
                yield Label("What kind of learner are you?", classes="title")
                with RadioSet(id="profile-choice"):
                    for name in config.PROFILES:
                        yield RadioButton(
                            name,
                            id=f"profile-{name}",
                            value=(e.profile if e else "general") == name,
                        )
                for name in config.PROFILES:
                    yield Plain(f"{name}: {profile_focus(name)}", classes="hint")
            with VerticalScroll(id="language"):
                yield Label(
                    "Which language should notes be written in?", classes="title"
                )
                current = e.output_language if e else "source"
                options = list(LANGUAGES)
                if current not in {v: k for k, v in options}:
                    options.append((current, current))
                yield Select(
                    options, id="language-choice", value=current, allow_blank=False
                )
            with VerticalScroll(id="youtube"):
                yield Label("YouTube support (optional)", classes="title")
                yield Select(
                    [("Off — local files only", False), ("On — enable YouTube", True)],
                    id="youtube-enabled",
                    value=bool(e and e.youtube),
                    allow_blank=False,
                )
                yield Plain("", id="youtube-status")
                yield Button("View dependencies", id="youtube-setup")
                yield Plain(
                    "Fetch only subtitles you have permission to acquire and use. "
                    "KnowQuarry can install yt-dlp with your approval. "
                    "You can change this later in Settings."
                )
            with VerticalScroll(id="review"):
                yield Label("Review", classes="title")
                yield Plain("", id="summary")
                yield Plain("", id="disclosure")
        yield Plain("", id="error")
        with Horizontal(classes="buttons"):
            yield Button("Back", id="back")
            yield Button("Next", id="next", variant="primary", disabled=True)
            yield Button("Save and continue", id="save", variant="success")
        yield Footer()

    def on_mount(self):
        self.query_one("#workspace-confirm").display = False
        self.query_one("#save").display = False
        self.query_one("#back").disabled = self.existing is None
        self.query_one("#model-name").display = False
        self.query_one("#model-effort").display = False
        self.query_one("#model-effort-label").display = False
        self.update_step_indicator()
        self.query_one("#check-engine").display = False
        self.update_youtube()
        self.load_checks()

    @work(thread=True, exclusive=True, group="checks")
    def load_checks(self):
        checks, found = self.app.probes.checks()
        models = {}
        for key, state in engines.states(found).items():
            if not state.ready or not engines.has_model_catalog(key):
                continue
            models[key], busy = engines.unless_busy(
                engines.probe_models, self.app.probes, key
            )
            if busy:
                found = found | {key: found[key] | {"login": "in_use"}}
        tooling = found.get("youtube_tooling") or self.app.probes.youtube()
        plan = self.app.probes.install_plan(tooling)
        self.app.call_from_thread(
            self.show_checks, checks, found, models, tooling, plan
        )

    def show_checks(self, checks, found, models, tooling, plan):
        self.found, self.models, self.checks = found, models, checks
        self.youtube_tooling, self.youtube_plan = tooling, plan
        saved = self.existing and self.existing.runtime
        lines = []
        for check in checks:
            if check.name == "Antigravity CLI" and not engines.offered(
                "antigravity", saved
            ):
                continue
            lines.append(f"{ICONS[check.status]} {check.name}: {check.detail}")
            if check.hint and check.status != "ok":
                lines.append(f"    {check.hint}")
        lines.append("")
        lines.append(
            "Preferences are saved at the end. Signing in or explicitly approving a yt-dlp installation takes effect immediately."
        )
        self.query_one("#checks", Static).update("\n".join(lines))
        self.query_one("#next").disabled = False
        for name in ("#sign-in", "#check-engine"):
            self.query_one(name).disabled = False
        self.update_engine(initial=True)
        self.update_models()
        self.update_step_indicator()
        self.update_youtube()

    # YouTube

    @on(Select.Changed, "#youtube-enabled")
    def update_youtube(self, _event=None):
        enabled = self.query_one("#youtube-enabled", Select).value is True
        setup = self.query_one("#youtube-setup", Button)
        setup.display = enabled
        tooling = self.youtube_tooling
        setup.label = setup_label(tooling, self.youtube_plan)
        if not enabled:
            text = "Off. Local transcripts work without YouTube support."
        elif tooling is None:
            text = "On. Checking dependencies…"
        elif fully_ready(tooling):
            text = f"On. YouTube support is ready (yt-dlp {tooling.version})."
        elif tooling.installed:
            text = "On. Some YouTube dependencies need attention."
        else:
            text = "On. yt-dlp isn't installed yet."
        self.query_one("#youtube-status", Static).update(text)

    @on(Button.Pressed, "#youtube-setup")
    def open_youtube_setup(self):
        self.app.push_screen(
            YouTubeSetupScreen("wizard", self.youtube_tooling, self.youtube_plan),
            self.youtube_checked,
        )

    def youtube_checked(self, tooling):
        if tooling is not None:
            self.youtube_tooling = tooling
            self.youtube_plan = self.app.probes.install_plan(tooling)
        self.update_youtube()

    # Workspace

    @on(Input.Changed, "#workspace-path")
    @on(Checkbox.Changed, "#workspace-confirm")
    def workspace_changed(self, _event=None):
        summary = services.workspace_summary(self.workspace_path())
        text = {
            "absent": "This folder doesn't exist yet. It will be created when you save.",
            "empty": "This folder is empty and will be used as is.",
            "knowquarry": f"Existing KnowQuarry workspace: {summary.sources} sources, "
            f"{len(summary.notes)} recent notes. It will be used as is; nothing is moved or deleted."
            if not summary.problem
            else f"Existing KnowQuarry workspace. {summary.problem}",
            "other": "This folder already contains other files. KnowQuarry adds its own folders and changes nothing else.",
            "unusable": "This path can't be used: it must be an absolute folder path that you can open, not a file or a link.",
        }[summary.state]
        self.query_one("#workspace-state", Static).update(text)
        self.query_one("#workspace-confirm").display = summary.state == "other"
        if self.query_one("#steps", ContentSwitcher).current == "workspace":
            self.query_one("#error", Static).update("")

    def workspace_path(self):
        return Path(self.query_one("#workspace-path", Input).value.strip()).expanduser()

    # Engine

    def update_engine(self, initial=False):
        saved = self.existing and (self.existing.runtime or engines.NONE)
        # From the facts the environment check already collected.
        states = engines.states(self.found)
        ready = [key for key, state in states.items() if state.ready]
        codex_button = self.query_one("#engine-codex", RadioButton)
        # A saved engine stays selected even if it can't run, and is never replaced.
        codex_button.disabled = not self.found.get("installed") and saved != "codex"
        if initial:
            preferred = (
                self.signing_in or self.engine() or saved or engines.suggest(ready)
            )
            self.signing_in = None
            if preferred is not None:
                self.query_one(f"#engine-{preferred}", RadioButton).value = True
        chosen = self.engine()
        if chosen in states:
            status = str(states[chosen])
        elif chosen is None and ready:
            status = "More than one engine is ready. Choose the one to use."
        elif ready:
            status = "No AI is used. " + " ".join(states[k].detail for k in ready)
        else:
            status = (
                "No AI engine is ready yet, so nothing can be analyzed with AI.\n"
                + "\n".join(
                    f"· {state}"
                    for key, state in states.items()
                    if not engines.ENGINES[key].unavailable
                )
            )
        self.query_one("#engine-status", Static).update(status)
        key = self.sign_in_engine()
        button = self.query_one("#sign-in", Button)
        button.display = key is not None
        if key is not None:
            button.label = engines.ENGINES[key].sign_in_button
        self.query_one("#check-engine").display = (
            chosen in states
            and not states[chosen].ready
            and not engines.ENGINES[chosen].unavailable
        )

    def sign_in_engine(self):
        """The engine whose sign-in would help now, or None."""
        chosen = self.engine()
        if chosen == "claude-plan":
            facts, done = self.found.get(chosen, {}), ("pro", "max")
            needed = facts.get("supported")
        elif chosen == "antigravity":
            # A sign-in doesn't help while the folder is in use or unsafe.
            done = ("google_ai_plan", "in_use", "unsafe_home")
            facts = self.found.get(chosen, {})
            needed = not engines.ENGINES[chosen].unavailable and bool(
                facts.get("supported")
            )
        else:
            facts, done = self.found, ("chatgpt",)
            needed = facts.get("installed") and chosen != "claude-code"
            chosen = "codex"
        return chosen if needed and facts.get("login") not in done else None

    def engine(self):
        """The chosen engine, or None while the user still has to choose."""
        pressed = self.query_one("#engine-choice", RadioSet).pressed_button
        return pressed.id.removeprefix("engine-") if pressed else None

    @on(RadioSet.Changed, "#engine-choice")
    def engine_changed(self, _event):
        self.update_engine()
        self.update_models()
        self.update_step_indicator()

    @on(Button.Pressed, "#sign-in")
    def sign_in(self):
        key = self.sign_in_engine()
        self.app.probes.sign_in(self.app, key)
        self.signing_in = key
        self.check_again()

    @on(Button.Pressed, "#check-engine")
    def check_again(self):
        for name in ("#sign-in", "#check-engine"):
            self.query_one(name).disabled = True
        self.query_one("#engine-status", Static).update("Checking the engine again…")
        self.load_checks()

    # Model

    def update_models(self):
        engine = self.engine()
        if engine not in engines.ENGINES:
            return
        facts = engines.ENGINES[engine]
        select = self.query_one("#model-choice", Select)
        custom = self.query_one("#model-name", Input)
        same = engine == self.model_engine
        chosen = (
            select.value
            if same
            else (
                self.existing.model
                if self.existing and self.existing.runtime == engine
                else facts.default_model
            )
        )
        listed = self.models.get(engine)
        state = engines.states(self.found)[engine]
        options, value = engines.model_options(engine, listed, chosen)
        self.model_engine = engine
        if not same:
            custom.value = ""
        select.set_options(options)
        select.value = value
        self.model_changed()
        if listed:
            help_text = f"{facts.name} reported these models. Availability can vary by plan or workspace."
        elif facts.explicit_effort:
            help_text = (
                str(state)
                if not state.ready
                else f"{facts.name} didn't report any supported models. Sign in with a personal "
                "Google AI plan and try again."
            )
        else:
            help_text = (
                "Choose a documented model. Whether your account can use it is only known "
                "when an analysis runs."
            )
        self.query_one("#model-help", Static).update(help_text)

    @on(Select.Changed, "#model-choice")
    @on(Input.Changed, "#model-name")
    def model_changed(self):
        custom = self.query_one("#model-choice", Select).value == MODEL_CUSTOM
        self.query_one("#model-name", Input).display = custom
        self.update_effort()
        if self.query_one("#steps", ContentSwitcher).current == "model":
            self.query_one("#error", Static).update("")

    def update_effort(self):
        """Offer the effort levels of the chosen model. Keeps a saved choice for it."""
        engine, model = self.engine(), self.model()
        custom = self.query_one("#model-choice", Select).value == MODEL_CUSTOM
        saved = self.existing
        for selector in ("#model-effort", "#model-effort-label"):
            self.query_one(selector).display = False
        self.effort_levels = ()
        self.effort_loaded = self.effort_busy = None
        if (engine, model) != self.effort_for:
            self.effort_for = engine, model
            same = saved and (saved.runtime, saved.model) == self.effort_for
            self.effort = saved.reasoning_effort if same else None
        # An engine that has to be asked can't answer while it isn't ready.
        asks = engine in engines.ENGINES and engines.ENGINES[engine].explicit_effort
        ready = not asks or engines.states(self.found)[engine].ready
        if engine in engines.ENGINES and model and not custom and ready:
            self.load_efforts(engine, model)

    @work(thread=True, exclusive=True, group="efforts")
    def load_efforts(self, engine, model):
        levels, busy = engines.unless_busy(self.app.probes.efforts, engine, model)
        self.app.call_from_thread(self.show_efforts, (engine, model), levels, busy)

    def show_efforts(self, chosen, levels, busy=None):
        if chosen != self.effort_for:
            return
        self.effort_busy = busy
        if busy:
            return
        self.effort_levels = tuple(levels)
        self.effort_loaded = chosen
        if not levels:
            return
        allow_default = not engines.ENGINES[chosen[0]].explicit_effort
        # Medium is what an unset effort means, so choosing it saves nothing extra.
        medium = "medium" in levels
        if medium:
            options = [("Medium (recommended)", engines.RECOMMENDED)]
            options += [(e.capitalize(), e) for e in levels if e != "medium"]
            if allow_default:
                options.append(("Provider default", engines.PROVIDER_DEFAULT))
        elif allow_default:
            options = [("Provider default", engines.RECOMMENDED)]
            options += [(e.capitalize(), e) for e in levels]
        else:
            options = [(e.capitalize(), e) for e in levels]
        valid = {value for _, value in options}
        if self.effort not in valid:
            self.effort = None if engines.RECOMMENDED in valid else options[0][1]
        picker = self.query_one("#model-effort", Select)
        with picker.prevent(Select.Changed):
            picker.set_options(options)
            # Set twice: the picker redraws its label only when the value changes.
            picker.value = options[-1][1]
            picker.value = self.effort or (
                engines.RECOMMENDED if engines.RECOMMENDED in valid else options[0][1]
            )
        picker.display = True
        self.query_one("#model-effort-label").display = True

    @on(Select.Changed, "#model-effort")
    def effort_changed(self, event):
        self.effort = None if event.value == engines.RECOMMENDED else event.value

    def model(self):
        choice = self.query_one("#model-choice", Select).value
        if choice == MODEL_CUSTOM:
            return self.query_one("#model-name", Input).value.strip() or None
        return choice or None

    def update_step_indicator(self):
        steps = self.steps()
        name = self.query_one("#steps", ContentSwitcher).current
        if name in steps:
            label = "YouTube" if name == "youtube" else name.capitalize()
            self.query_one("#wizard-step", Static).update(
                f"Step {steps.index(name) + 1} of {len(steps)} · {label}"
            )

    # Navigation

    def steps(self):
        engine = engines.ENGINES.get(self.engine())
        models = engine is not None and not engine.unavailable
        return [s for s in self.STEPS if s != "model" or models]

    def show(self, index):
        steps = self.steps()
        self.step = max(0, min(index, len(steps) - 1))
        name = steps[self.step]
        self.query_one("#steps", ContentSwitcher).current = name
        self.update_step_indicator()
        self.query_one("#back").disabled = self.step == 0 and self.existing is None
        last = name == "review"
        self.query_one("#next").display = not last
        self.query_one("#save").display = last
        self.query_one("#error", Static).update("")
        if name == "workspace":
            self.workspace_changed()
        if last:
            try:
                cfg = self.collect()
            except Failure as exc:
                self.query_one("#summary", Static).update(str(exc))
                self.query_one("#save").disabled = True
                return
            self.query_one("#save").disabled = False
            self.query_one("#summary", Static).update(describe(cfg))
            self.query_one("#disclosure", Static).update(
                disclosure(
                    cfg,
                    engines.states(self.found).get(cfg.runtime),
                )
            )

    def validate_step(self):
        name = self.steps()[self.step]
        if name == "workspace":
            summary = services.workspace_summary(self.workspace_path())
            if summary.state == "unusable":
                return "Choose an absolute folder path."
            if (
                summary.state == "other"
                and not self.query_one("#workspace-confirm", Checkbox).value
            ):
                return "Confirm that this folder may be used, or choose another one."
        if name == "engine" and self.engine() is None:
            return "Choose an AI engine, or continue without one."
        if name == "model":
            engine = self.engine()
            model = self.model()
            if self.query_one(
                "#model-choice", Select
            ).value == MODEL_CUSTOM and not config.MODEL.fullmatch(model or ""):
                return "Enter a valid custom model identifier or choose another option."
            if model is not None and (problem := engines.model_problem(engine, model)):
                return problem
            if engines.ENGINES[engine].explicit_effort:
                listed = self.models.get(engine)
                preserving = (
                    self.existing is not None
                    and self.existing.runtime == engine
                    and model == self.existing.model
                    and model is not None
                )
                if not listed:
                    if not preserving:
                        state = engines.states(self.found).get(engine)
                        if state is not None and not state.ready:
                            return str(state)
                        return (
                            f"{engines.ENGINES[engine].name} didn't report any "
                            "supported models."
                        )
                else:
                    if model not in listed:
                        return (
                            f"Your saved model, {model}, isn't in "
                            f"{engines.ENGINES[engine].name}'s supported model catalog. "
                            "Choose another model."
                        )
                    if busy := self.effort_busy:
                        self.update_effort()  # Next asks again.
                        return str(busy)
                    if self.effort_loaded != (engine, model):
                        return f"Checking {engines.ENGINES[engine].name} effort levels…"
                    if not self.effort_levels:
                        return f"Couldn't confirm supported effort levels for {model}."
            if problem := engines.model_problem(engine, model):
                return problem
        return ""

    @on(Button.Pressed, "#next")
    def action_next(self):
        problem = self.validate_step()
        if problem:
            self.query_one("#error", Static).update(problem)
            return
        self.show(self.step + 1)

    @on(Button.Pressed, "#back")
    def action_back(self):
        if self.step == 0:
            # Leaving settings unsaved returns to the dashboard; first-run setup stays.
            if self.existing is not None:
                self.leave()
            return
        self.show(self.step - 1)

    def collect(self):
        engine = None if self.engine() in (None, engines.NONE) else self.engine()
        model = self.model() if engine else None
        language = self.query_one("#language-choice", Select).value
        profile = self.query_one("#profile-choice", RadioSet).pressed_button
        return config.Config(
            workspace=self.workspace_path(),
            runtime=engine,
            model=model,
            reasoning_effort=self.effort if model else None,
            profile=profile.id.removeprefix("profile-") if profile else "general",
            output_language=language,
            timeout_seconds=self.existing.timeout_seconds
            if self.existing
            else config.DEFAULT_TIMEOUT,
            youtube=self.query_one("#youtube-enabled", Select).value is True,
            note_editor=self.existing.note_editor if self.existing else "system",
        )

    @on(Button.Pressed, "#save")
    @work
    async def save(self):
        cfg = self.collect()
        location = self.app.config_path
        replace = False
        if location.exists() or location.is_symlink():
            before = (
                describe(self.existing)
                if self.existing
                else "An unreadable or outdated configuration file"
            )
            replace = await self.app.push_screen_wait(
                ConfirmReplace(before, describe(cfg))
            )
            if not replace:
                return
        try:
            services.prepare_workspace(cfg.workspace)
            config.save(cfg, location, replace_existing=replace)
        except (Failure, OSError) as exc:
            message = (
                str(exc)
                if isinstance(exc, Failure)
                else "Couldn't write the configuration or workspace."
            )
            self.query_one("#error", Static).update(message)
            return
        if self.existing is None:
            self.app.session_workspace = None  # The wizard's answer is the choice.
        self.app.use_config(cfg)
        self.leave()

    def leave(self):
        below = self.app.screen_stack[-2] if len(self.app.screen_stack) > 2 else None
        if isinstance(below, DashboardScreen):
            self.app.pop_screen()
            below.action_refresh()
        elif self.app.config is not None:
            self.app.switch_screen(DashboardScreen())


class DashboardScreen(Screen):
    BINDINGS: ClassVar = [
        Binding("l", "library", "Library"),
        Binding("slash", "app.search", "Search", key_display="/"),
        Binding("a", "app.ask", "Ask"),
        Binding("e", "app.evidence", "Find evidence"),
        Binding("b", "batch", "Batch", show=False),
        Binding("c", "subscriptions", "Subscriptions"),
        Binding("s", "setup", "Settings"),
        Binding("y", "youtube", "YouTube setup"),
        Binding("r", "refresh", "Refresh"),
        Binding("q", "app.quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="dashboard-actions", classes="buttons"):
            yield Button("Open Library", id="dashboard-library", variant="primary")
            yield Button("YouTube subscriptions", id="dashboard-subscriptions")
            yield Button("Search", id="dashboard-search")
            yield Button("Ask", id="dashboard-ask")
        with VerticalScroll():
            yield Plain("", id="settings")
            yield Plain("", id="counts")
            yield Plain("", id="dashboard-batch-status")
            yield Button("View batch", id="dashboard-batch")
            yield Label("Recent notes", classes="title")
            yield DataTable(id="notes", cursor_type="row")
            yield Plain("", id="health")
        yield Footer()

    def on_mount(self):
        table = self.query_one("#notes", DataTable)
        table.add_columns("Title", "Coverage", "Engine", "Updated")
        self.action_refresh()

    def action_refresh(self):
        self.refresh_summary()
        self.query_one("#health", Static).update("Checking this computer…")
        self.load_checks()

    def refresh_summary(self):
        cfg = self.app.config
        settings = describe(cfg)
        if self.app.session_workspace:
            settings += (
                "\n\nThis workspace is for this session only. "
                f"Saved workspace: {self.app.saved_workspace}"
            )
        self.query_one("#settings", Static).update(settings)
        summary = services.workspace_summary(cfg.workspace)
        self.query_one("#counts", Static).update(
            summary.problem
            or f"{plural(summary.sources, 'source')} · {plural(len(summary.notes), 'recent note')}"
            if summary.state == "knowquarry"
            else "No sources yet."
        )
        table = self.query_one("#notes", DataTable)
        table.clear()
        for note in summary.notes:
            table.add_row(
                Text(note.title),
                Text(note.coverage),
                Text(engines.maker(note.runtime)),
                note.modified.strftime("%Y-%m-%d"),
            )

        self.batch_changed()

    def batch_changed(self):
        """Show the running or unfinished batch, if there is one."""
        cfg = self.app.config
        session = self.app.batch_for(cfg.workspace)
        if session and session.running:
            text, shown = brief(session.batch) or "Batch: starting", True
        else:
            try:
                found = batch.saved(cfg.workspace)
            except PROBLEMS:
                found = batch.Saved(unreadable=1)
            text, shown = brief(found.batch), found.batch is not None
            if found.unreadable:
                text += "\nA saved batch could not be read. Finished notes are not affected."
        self.query_one("#dashboard-batch-status", Static).update(text.strip())
        self.query_one("#dashboard-batch-status").display = bool(text.strip())
        self.query_one("#dashboard-batch").display = shown

    @on(Button.Pressed, "#dashboard-batch")
    def action_batch(self):
        if self.query_one("#dashboard-batch").display:
            self.app.push_screen(
                BatchScreen(self.app.config), lambda _: self.refresh_summary()
            )
        else:
            self.notify(
                "There is no batch. In the Library, open More actions to start one."
            )

    @on(Button.Pressed, "#dashboard-library")
    def action_library(self):
        self.app.push_screen(LibraryScreen(self.app.config), self.library_closed)

    @on(Button.Pressed, "#dashboard-search")
    def open_search(self):
        self.app.action_search()

    @on(Button.Pressed, "#dashboard-ask")
    def open_ask(self):
        self.app.action_ask()

    @on(Button.Pressed, "#dashboard-subscriptions")
    def action_subscriptions(self):
        self.app.push_screen(
            SubscriptionsScreen(self.app.config.workspace), self.subscriptions_closed
        )

    def subscriptions_closed(self, open_library):
        self.refresh_summary()
        if open_library:
            self.action_library()

    def library_closed(self, result):
        self.refresh_summary()
        if result == "settings":
            self.action_setup()

    @work(thread=True, exclusive=True, group="checks")
    def load_checks(self):
        checks, found = self.app.probes.checks()
        youtube_on = self.app.config.youtube
        engine = self.app.config.runtime
        attention = [
            c
            for c in checks
            if c.name not in YOUTUBE_ROWS | ENGINE_ROWS
            and c.status in ("warning", "missing")
        ]
        if engine in engines.ENGINES:
            state = engines.states(found)[engine]
            if not state.ready:
                name = engines.ENGINES[engine].name
                attention.append(
                    services.Check(
                        name, "warning", state.detail.rstrip("."), state.hint
                    )
                )
        elif engine is None:
            attention.append(
                services.Check(
                    "AI analysis",
                    "info",
                    "Not set up",
                    "Press s to choose an engine. Everything else works without one.",
                )
            )
        # YouTube rows matter only once YouTube support is enabled.
        tools = [c for c in checks if c.name in YOUTUBE_ROWS and c.status != "ok"]
        if youtube_on:
            attention += tools
        text = (
            "Everything needed is in place."
            if not attention
            else "\n".join(
                f"{ICONS[c.status]} {c.name}: {c.detail}. {c.hint}" for c in attention
            )
        )
        label = "View dependencies"
        tooling = found.get("youtube_tooling")
        if youtube_on and tooling is not None:
            label = setup_label(tooling, self.app.probes.install_plan(tooling))
        elif youtube_on and tools:
            missing = any(check.name == "yt-dlp (optional)" for check in tools)
            plan = self.app.probes.install_plan(youtube.Tooling()) if missing else None
            label = "Install yt-dlp" if plan is not None else "Fix YouTube setup"
        if youtube_on and tools:
            text += f"\nPress y for YouTube setup ({label})."
        self.app.call_from_thread(self.query_one("#health", Static).update, text)

    def action_setup(self):
        if self.app.batch_running:
            self.notify("Stop the batch before changing Settings.")
            return
        self.app.push_screen(SetupScreen(self.app.saved_config()))

    def action_youtube(self):
        self.app.push_screen(
            YouTubeSetupScreen(), lambda _tooling: self.action_refresh()
        )


class KnowQuarryApp(App):
    TITLE = "KnowQuarry"
    CSS = """
    .title { text-style: bold; margin: 1 0; }
    .hint { color: $text-muted; margin: 1 0 0 0; }
    .buttons { height: auto; margin: 1 0; }
    .buttons Button { margin-right: 2; }
    #error { color: $error; height: auto; }
    #steps { height: 1fr; }
    #wizard-step { padding: 0 2; color: $text-muted; }
    #youtube-setup { width: 100%; max-width: 24; min-width: 0; margin: 1 0; }
    SetupScreen > .buttons Button { min-width: 0; width: auto; }
    #dashboard-actions { padding: 0 2; }
    #dashboard-actions Button { width: auto; min-width: 0; }
    DashboardScreen VerticalScroll { height: 1fr; padding: 0 2; }
    #disclosure { margin: 1 0 0 0; }
    #counts, #health { margin: 1 0 0 0; }
    #steps > * { padding: 0 2; }
    DashboardScreen DataTable { height: auto; max-height: 14; }
    ConfirmReplace { align: center middle; }
    #dialog { width: 80; height: auto; border: thick $warning; padding: 1 2; background: $surface; }
    """

    def __init__(self, start="auto", config_path=None, probes=None, workspace=None):
        super().__init__()
        self.start = start
        self.config_path = config_path or config.path()
        self.probes = probes or Probes()
        self.config = None
        self.session_workspace = workspace  # From --workspace; never saved by itself.
        self.saved_workspace = None
        self.batch_session = None
        self._index = None
        self._index_lock = threading.Lock()

    def search_index(self, workspace):
        """The session's search index. Called from search worker threads."""
        with self._index_lock:
            if self._index is None or self._index.workspace != workspace:
                if self._index is not None:
                    self._index.close()
                    self._index = None
                self._index = search.Index(workspace)
            return self._index

    def action_search(self):
        self.push_screen(SearchScreen(self.config.workspace))

    def action_evidence(self):
        self.push_screen(FindEvidenceScreen(self.config.workspace))

    @property
    def ask_sending(self):
        return any(
            isinstance(screen, AskScreen) and screen.sending is not None
            for screen in self.screen_stack
        )

    def action_ask(self, *, from_filtered=False):
        if self.ask_sending:
            self.notify("Wait for the current question to finish, or cancel it first.")
            return
        self.push_screen(
            AskScreen(self.config.workspace, self.config, from_filtered=from_filtered),
            self.after_ask,
        )

    def after_ask(self, result):
        if result != "settings":
            return
        if self.batch_running:
            self.notify("Stop the batch before changing Settings.")
            return
        # Return to Dashboard so SetupScreen always sits directly above it.
        popped_library = False
        while len(self.screen_stack) > 1 and not isinstance(
            self.screen, DashboardScreen
        ):
            if isinstance(self.screen, LibraryScreen):
                popped_library = True
            self.pop_screen()
        if isinstance(self.screen, DashboardScreen):
            if popped_library:
                self.screen.refresh_summary()
            self.screen.action_setup()

    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        if self.config is not None and not self.ask_sending:
            yield SystemCommand(
                "Ask your library",
                "Find evidence for a question and answer it with your AI engine",
                self.action_ask,
            )

    def batch_for(self, workspace):
        session = self.batch_session
        return session if session and session.workspace == workspace else None

    @property
    def batch_running(self):
        return self.batch_session is not None and self.batch_session.running

    def start_batch(self, workspace, reviewed):
        """Run a batch the user has just reviewed and confirmed."""
        if not self.batch_running:
            self.batch_session = Session(workspace, reviewed)
            self.work_batch(self.batch_session)

    @work(thread=True, group="batch")
    def work_batch(self, session):
        def progress(current):
            session.update(current)
            self.post_message(BatchChanged())

        try:
            session.update(
                batch.run(
                    session.workspace,
                    session.reviewed,
                    authorized=True,
                    control=session.control,
                    progress=progress,
                )
            )
        except PROBLEMS as exc:
            session.error = (
                str(exc)
                if isinstance(exc, Failure)
                else "The batch stopped on an unexpected problem."
            )
        finally:
            session.running = False
            self.post_message(BatchChanged())

    def stop_batch(self, *, now):
        session = self.batch_session
        session.stopping = True
        if now:
            session.control.now()
        else:
            session.control.after_current()

    def batch_discarded(self):
        self.batch_session = None

    def on_batch_changed(self):
        session = self.batch_session
        if session is not None and not session.running and session.quit_after:
            self.exit()
            return
        for screen in self.screen_stack:
            # One still being built reads the current state when it is mounted.
            if screen.is_mounted and hasattr(screen, "batch_changed"):
                screen.batch_changed()
        if (
            session is not None
            and not session.running
            and not isinstance(self.screen, BatchScreen)
        ):
            message = session.error or brief(session.batch) or "Batch finished."
            notice = session.control.notice
            self.notify(
                f"{message} {notice}".rstrip(),
                title="Batch analysis",
                severity="warning" if notice else "information",
            )

    def quit_batch(self, choice):
        if not choice:
            return
        if not self.batch_running:
            self.exit()
            return
        self.batch_session.quit_after = True
        self.stop_batch(now=choice == "now")
        self.notify("KnowQuarry will close when the batch has stopped.")

    def on_unmount(self):
        if self.batch_running:  # Nothing keeps running after the app closes.
            self.stop_batch(now=True)

    def use_config(self, saved):
        """Apply saved settings, keeping a workspace chosen for this session."""
        self.saved_workspace = saved.workspace
        self.config = saved.with_(workspace=self.session_workspace or saved.workspace)

    def saved_config(self):
        """The settings to edit: never the session's workspace."""
        return self.config and self.config.with_(workspace=self.saved_workspace)

    async def action_quit(self):
        if isinstance(self.screen, CollectionScreen) and self.screen.busy:
            self.notify("Cancel collection or wait for it to finish before quitting.")
            return
        if isinstance(self.screen, LibraryScreen) and self.screen.busy:
            self.notify("Wait for the current analysis to finish before quitting.")
            return
        if isinstance(self.screen, YouTubeSetupScreen) and self.screen.busy:
            self.notify(
                "Wait for the dependency check or cancel the installation before quitting."
            )
            return
        if self.batch_running:
            self.push_screen(
                Ask(
                    "Quit while a batch is running?",
                    "The batch does not continue after KnowQuarry closes. Finished notes "
                    "are kept, and you can continue it next time.",
                    [
                        ("after", "Finish this transcript, then quit"),
                        ("now", "Stop now and quit"),
                    ],
                    "Stay",
                ),
                self.quit_batch,
            )
            return
        await super().action_quit()

    def on_mount(self):
        notice = ""
        try:
            saved = config.load(self.config_path)
            if saved is not None:
                self.use_config(saved)
        except config.ConfigError as exc:
            notice = f"Your configuration couldn't be read ({exc}). Setup will offer to replace it."
        if self.config is None or self.start == "setup":
            self.push_screen(SetupScreen(self.saved_config(), notice))
        else:
            self.push_screen(DashboardScreen())


def run(start="auto", workspace=None):
    os.umask(0o077)
    if workspace is not None:
        try:
            if workspace.is_symlink():
                raise Failure("Unsafe workspace path")
            workspace = services.prepare_workspace(workspace.resolve())
        except (Failure, OSError, RuntimeError) as exc:
            print(
                str(exc) if isinstance(exc, Failure) else "Inaccessible workspace",
                file=sys.stderr,
            )
            return 2
    KnowQuarryApp(start, workspace=workspace).run()
    return 0
