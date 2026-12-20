"""The engine, model and effort of one analysis or batch, chosen on its review screen.

The choice starts from the saved settings and belongs to that review only. Nothing here
saves settings, runs a model or changes the engine by itself.
"""

import asyncio
from typing import ClassVar

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Input, Label, Select

from . import engines, services


def fill(select, options, value):
    with select.prevent(Select.Changed):
        select.set_options(options)
        select.value = value
        # An unchanged value keeps its old label, so redraw it.
        select.mutate_reactive(Select.value)


class AnalysisChoice(Vertical):
    DEFAULT_CSS = """
    AnalysisChoice { height: auto; margin-bottom: 1; }
    AnalysisChoice Horizontal { height: auto; }
    AnalysisChoice Label { width: 8; }
    AnalysisChoice Select { width: 1fr; min-width: 0; }
    """
    ROWS: ClassVar = (("engine", "Engine"), ("model", "Model"), ("effort", "Effort"))

    class Changed(Message):
        """The choice, or what is known about it, changed."""

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.wanted = None  # The engine and model being checked or shown.
        self.loaded = None  # The same, once everything about them is known.
        self.readiness = None
        self.checked = None  # The engine `readiness` is about.
        self.listed = None  # Models reported by the engine's own tool.
        self.effort_note = ""

    def compose(self) -> ComposeResult:
        saved = self.config.runtime
        options = [
            (f"{engine.name} · {engine.sign_in}", key)
            for key, engine in engines.ENGINES.items()
            if not engine.retired or key == saved
        ]
        initial = {
            "engine": (options, saved),
            "model": engines.model_options(saved, None, self.config.model),
            "effort": engines.effort_choice(None, ())[:2],
        }
        for name, label in self.ROWS:
            choices, value = initial[name]
            with Horizontal(id=f"analysis-{name}-row"):
                yield Label(label)
                yield Select(
                    choices,
                    value=value,
                    allow_blank=False,
                    compact=True,
                    id=f"analysis-{name}",
                )
            if name == "model":
                yield Input(
                    placeholder="Custom model identifier",
                    compact=True,
                    id="analysis-custom",
                )

    def on_mount(self):
        self.refresh_choice()

    def value(self, name):
        return self.query_one(f"#analysis-{name}", Select).value

    @property
    def engine(self):
        return self.value("engine")

    @property
    def custom(self):
        return self.value("model") == engines.MODEL_CUSTOM

    @property
    def model(self):
        if self.custom:
            return self.query_one("#analysis-custom", Input).value.strip() or None
        return self.value("model") or None

    @property
    def ready(self):
        return (
            self.loaded == (self.engine, self.model)
            and self.readiness is not None
            and self.readiness.ready
        )

    def settings(self):
        """What to analyze with, or None while that is not settled."""
        if (
            self.loaded != (self.engine, self.model)
            or engines.ENGINES[self.engine].unavailable
            or self.model_problem()
            or self.value("effort") == engines.CHOOSE
        ):
            return None
        chosen = self.config.with_(runtime=self.engine, model=self.model)
        return services.analysis_settings(chosen, self.value("effort"))

    def problem(self):
        """Why nothing can be sent with this choice yet, or an empty text."""
        engine = engines.ENGINES[self.engine]
        if engine.unavailable:
            return f"{engine.unavailable} Choose another engine."
        if found := self.model_problem():
            return found
        if self.loaded != (self.engine, self.model):
            return f"Checking {engine.name}…"
        if self.value("effort") == engines.CHOOSE:
            return self.effort_note
        return "" if self.readiness.ready else f"Nothing can be sent. {self.readiness}"

    def model_problem(self):
        if self.custom and self.model is None:
            return "Enter a model identifier."
        return engines.model_problem(self.engine, self.model)

    @on(Select.Changed, "#analysis-engine")
    def engine_changed(self, event):
        event.stop()
        if self.wanted and self.engine != self.wanted[0]:
            # A model or effort never carries over from one engine to another.
            self.listed = None
            self.show_models(self.saved_model())
            self.refresh_choice()

    @on(Select.Changed, "#analysis-model")
    @on(Input.Changed, "#analysis-custom")
    def model_changed(self, event):
        event.stop()
        self.refresh_choice()

    @on(Select.Changed, "#analysis-effort")
    def effort_changed(self, event):
        event.stop()
        self.post_message(self.Changed())

    def saved_model(self):
        return self.config.model if self.engine == self.config.runtime else None

    def show_models(self, chosen):
        options, value = engines.model_options(self.engine, self.listed, chosen)
        fill(self.query_one("#analysis-model", Select), options, value)

    def refresh_choice(self):
        """Check the chosen engine and model, and forget what was known before."""
        self.query_one("#analysis-custom").display = self.custom
        self.query_one("#analysis-model-row").display = not (
            engines.ENGINES[self.engine].unavailable
        )
        wanted = self.engine, self.model
        if wanted != self.wanted:
            self.wanted, self.loaded = wanted, None
            self.query_one("#analysis-effort-row").display = False
            self.load(*wanted)
        self.post_message(self.Changed())

    @work(exclusive=True, group="analysis-choice")
    async def load(self, engine, model):
        probes = self.app.probes
        if engines.ENGINES[engine].unavailable or self.model_problem():
            return
        if self.checked != engine:
            # Asked again for every change of engine, so a new sign-in is noticed.
            found, listed = await asyncio.gather(
                asyncio.to_thread(probes.readiness, engine),
                asyncio.to_thread(probes.models if engine == "codex" else tuple),
            )
            self.readiness, self.checked, self.listed = found, engine, listed
            self.show_models(self.value("model"))
        levels = ()
        if not self.custom:
            levels = await asyncio.to_thread(probes.efforts, engine, model)
        same = (engine, model) == (self.config.runtime, self.config.model)
        options, value, self.effort_note = engines.effort_choice(
            self.config.reasoning_effort if same else None, levels
        )
        fill(self.query_one("#analysis-effort", Select), options, value)
        self.query_one("#analysis-effort-row").display = len(options) > 1
        self.loaded = engine, model
        self.post_message(self.Changed())
