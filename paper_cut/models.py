"""The models of the config file, and which one is in use.

Only one local model runs at a time: choosing another stops llama-server and starts it
again with the new model. Choosing a paid model stops llama-server, to free its memory.
"""

from __future__ import annotations

import threading
from pathlib import Path

from .config import Config, LlamaCppProfile
from .llm import PAID_LLMS, LocalLLM, key_exists
from .local_server import LlamaServer


class Models:
    """The models by name, and the current one.

    A model needs a stream method like OpenAILLM.stream, and name, label and local
    attributes; a paid one also needs provider and forget_key. *server* runs the local models; it may be None if there are none.
    """

    def __init__(self, llms: dict, server: LlamaServer | None = None) -> None:
        self.llms = llms
        self.server = server
        self._current = next(iter(llms.values()))
        self.extra: set[str] = set()  # names of the models that the config file does not name
        self._keys: dict[str, bool] = {}  # which companies have a key, by provider
        self.chosen = True  # False until someone picks a model on the welcome page
        self._lock = threading.Lock()

    @classmethod
    def single(cls, llm) -> Models:
        """Just *llm*, which needs no server. For tests and other callers with one model."""
        for attr, default in (("name", "model"), ("label", None), ("local", False)):
            if not hasattr(llm, attr):
                setattr(llm, attr, default)
        if llm.label is None:
            llm.label = llm.name
        return cls({llm.name: llm})

    def add(self, name: str, profile: LlamaCppProfile) -> None:
        """Add a free model from the leaderboard to the menu."""
        self.llms.setdefault(name, LocalLLM(name, profile, self.server))
        self.extra.add(name)

    @property
    def current(self):
        """The model new calls go to."""
        return self._current

    def switch(self, name: str) -> None:
        """Make *name* the current model. Returns at once; status() tells when it is ready.

        Raises KeyError for an unknown name. Choosing the current model again restarts it
        only if it is a local model that failed or stopped.
        """
        llm = self.llms[name]
        with self._lock:
            self.chosen = True
            if llm is self._current and (not llm.local or
                                         self.server.state in ("downloading", "starting", "ready")):
                return
            self._current = llm
            if llm.local:
                self.server.start(llm.profile)
            elif self.server is not None:
                self.server.stop()

    def cancel(self) -> None:
        """Stop a download and go back to the welcome page. What arrived is kept."""
        with self._lock:
            if self._current.local and self.server.state == "downloading":
                self.server.stop()
                self.chosen = False

    def has_key(self, provider: str) -> bool:
        """True if there is a key for this company's models."""
        if provider not in self._keys:
            self._keys[provider] = key_exists(provider)
        return self._keys[provider]

    def forget_key(self, provider: str) -> None:
        """Make a company's models look up the key again, after it was changed."""
        self._keys.pop(provider, None)
        for llm in self.llms.values():
            if not llm.local and llm.provider == provider:
                llm.forget_key()

    def _in_menu(self, llm) -> bool:
        """The models of the config file, the free ones here, and paid ones that have a key."""
        return (llm.name not in self.extra or llm is self._current or llm.local or self.has_key(llm.provider))

    def status(self) -> dict:
        """The current model and its state, and the list of models for the menu.

        state is "ready", "downloading" (with progress, the bytes done and total), "starting"
        or "failed" (with message), or "stopped".
        """
        llm = self._current
        state, message, progress = ((self.server.state, self.server.message, self.server.progress)
                                    if llm.local else ("ready", None, None))
        return {"current": llm.name, "label": llm.label, "local": llm.local, "state": state,
                "message": message, "progress": progress, "chosen": self.chosen,
                "models": [{"name": m.name, "label": m.label, "local": m.local} for m in self.llms.values() if self._in_menu(m)]}

    def close(self) -> None:
        """Stop llama-server, if it runs. Called when the app stops."""
        if self.server is not None:
            self.server.stop()


def build_models(config: Config, log_path: Path) -> Models:
    """The models of *config*, with the first one current (use switch to choose another)."""
    server = LlamaServer(config.llama_server.command, config.llama_server.port, log_path)
    llms = {name: LocalLLM(name, p, server) if isinstance(p, LlamaCppProfile) else PAID_LLMS[p.provider](name, p)
            for name, p in config.models.items()}
    return Models(llms, server)


def startup_choice(config: Config, use: str | None, saved: str | None) -> tuple[str, str | None]:
    """The model to start with, and a note for the terminal if the saved choice is ignored.

    The order is: *use* (from --use), *saved* (the last choice in the menu), config.use, then
    the first model. Raises KeyError if *use* is not a model of the config.
    """
    if use is not None:
        if use not in config.models:
            raise KeyError(use)
        return use, None
    if saved is not None and saved in config.models:
        return saved, None
    note = f"The model chosen last time ({saved}) is no longer in the config." if saved else None
    return config.use or next(iter(config.models)), note
