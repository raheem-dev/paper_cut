"""The config file: which models the app can use, and where it keeps its data.

The file is optional JSON: config.json in the project folder, or in ~/.paper_cut for an
installed copy (see config.example.json).
At its shortest it lists built-in models by name: {"models": ["gpt-oss-20b", "gemma-4-26b", "gpt-6.2-sol"]}.
Without it the app offers the paid models, and the free ones of leaderboard.py. The app reads the
file once at startup and never writes it.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

PROJECT = Path(__file__).parent.parent
# Where downloaded programs and models are kept, and an installed copy's papers. An installed
# copy must not keep them beside its code, because an update replaces that folder.
HOME = Path(os.environ.get("PAPER_CUT_HOME") or Path.home() / ".paper_cut")
FOLDER = PROJECT if (PROJECT / "pyproject.toml").exists() else HOME
DEFAULT_PATH = FOLDER / "config.json"


class ConfigError(Exception):
    """The config file cannot be used. The message is meant for the user."""


class _Strict(BaseModel):
    """Refuses unknown fields, so a misspelt setting is reported instead of ignored."""

    model_config = ConfigDict(extra="forbid")


class Prices(_Strict):
    """USD per 1M tokens. cache_write defaults to the input price."""

    input: float = Field(ge=0)
    cached: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_write: float | None = Field(default=None, ge=0)
    # Some models cost more when a call has a long input: all prices times long_times.
    long_after: int | None = Field(default=None, gt=0)
    long_times: float = Field(default=1, ge=1)


# USD per 1M tokens, from each company's price page on 2026-12-29: the standard rate, for the cache
# time the app uses (OpenAI 30 minutes, Claude 1 hour; Gemini caches by itself). A paid model
# without prices in the config gets them from here by its model name.
KNOWN_PRICES = {
    "claude-opus-5-6": Prices(input=4.00, cached=0.20, cache_write=8.00, output=20.00),
    "claude-sonnet-5-6": Prices(input=2.00, cached=0.10, cache_write=4.00, output=10.00),
    "claude-haiku-5-5": Prices(input=0.10, cached=0.01, cache_write=0.20, output=0.50,
                               long_after=100_000, long_times=5),
    "claude-fable-5-2": Prices(input=8.00, cached=0.20, cache_write=16.00, output=40.00),
    "claude-opus-5-5": Prices(input=4.00, cached=0.20, cache_write=8.00, output=20.00),
    "gpt-6.2-sol": Prices(input=2.00, cached=0.10, cache_write=2.50, output=10.00),
    "gpt-6.3-astra": Prices(input=8.00, cached=0.40, cache_write=10.00, output=40.00),
    "gpt-6.2-astra": Prices(input=8.00, cached=0.40, cache_write=10.00, output=40.00),
    "gpt-6.1-terra": Prices(input=1.00, cached=0.05, cache_write=1.25, output=5.00),
    "gpt-6-luna": Prices(input=0.10, cached=0.01, cache_write=0.125, output=0.50),
    "gemini-helium": Prices(input=1.50, cached=0.075, output=7.50),
    "gemini-4-carbon": Prices(input=4.00, cached=0.20, output=20.00),
    "gemini-4-neon": Prices(input=3.00, cached=0.15, output=15.00),
    "gemini-3.8-flash": Prices(input=1.50, cached=0.15, output=7.50),  # half of this until 2026-12-31
    "gemini-3.5-flash-lite": Prices(input=0.30, cached=0.03, output=2.50),
}

# The paid models of the Models page, by provider. The first of each is chosen at the start.
PAID = {
    "anthropic": {"claude-opus-5-6": "Claude Opus 5.6", "claude-sonnet-5-6": "Claude Sonnet 5.6",
                  "claude-haiku-5-5": "Claude Haiku 5.5", "claude-fable-5-2": "Claude Fable 5.2",
                  "claude-opus-5-5": "Claude Opus 5.5"},
    "openai": {"gpt-6.2-sol": "GPT-6.2 Sol", "gpt-6.3-astra": "GPT-6.3 Astra", "gpt-6.2-astra": "GPT-6.2 Astra",
               "gpt-6.1-terra": "GPT-6.1 Terra", "gpt-6-luna": "GPT-6 Luna"},
    "gemini": {"gemini-helium": "Gemini Helium", "gemini-4-carbon": "Gemini 4 Carbon",
               "gemini-4-neon": "Gemini 4 Neon", "gemini-3.8-flash": "Gemini 3.8 Flash",
               "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite"},
}

# The built-in models. A config names them in a list, or changes some of their settings with
# {"name": {"setting": value}}. catalog.py says what each local one needs.
PRESETS = {
    "gpt-oss-20b": {"provider": "llamacpp", "label": "gpt-oss 20B", "hf": "ggml-org/gpt-oss-20b-GGUF",
                    "context": 65536, "reasoning_effort": "medium", "temperature": 1.0,
                    "max_output_tokens": 16384},
    "gemma-4-26b": {"provider": "llamacpp", "label": "Gemma 4 26B",
                    "hf": "unsloth/gemma-4-26B-A4B-it-GGUF:UD-Q4_K_M", "context": 65536,
                    "temperature": 1.0, "max_output_tokens": 16384},
    "gemma-4-12b": {"provider": "llamacpp", "label": "Gemma 4 12B",
                    "hf": "unsloth/gemma-4-12b-it-GGUF:Q4_K_M", "context": 65536,
                    "temperature": 1.0, "max_output_tokens": 16384},
    "gemma-4-e4b": {"provider": "llamacpp", "label": "Gemma 4 E4B",
                    "hf": "unsloth/gemma-4-E4B-it-GGUF:Q4_K_M", "context": 65536,
                    "temperature": 1.0, "max_output_tokens": 16384},
    **{model: {"provider": provider, "label": text, "model": model}
       for provider, models in PAID.items() for model, text in models.items()},
}


class _Profile(_Strict):
    """Settings every model has. Generation settings are sent only when they are set."""

    label: str | None = None
    timeout: float | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int | None = Field(default=None, gt=0)


class _PaidProfile(_Profile):
    """A model of a company's API. The key is never in the config (see llm.resolve_key)."""

    model: str = Field(min_length=1)
    prices: Prices | None = None


class OpenAIProfile(_PaidProfile):
    """A model of the OpenAI API."""

    provider: Literal["openai"]


class GeminiProfile(_PaidProfile):
    """A model of Google's Gemini API."""

    provider: Literal["gemini"]


class AnthropicProfile(_PaidProfile):
    """A Claude model of the Anthropic API."""

    provider: Literal["anthropic"]

    @field_validator("temperature")
    @classmethod
    def _no_temperature(cls, value: float | None) -> float | None:
        if value is not None:
            raise ValueError("Claude models do not accept it")
        return value


class LlamaCppProfile(_Profile):
    """A model that the app runs on this computer with llama-server."""

    provider: Literal["llamacpp"]
    hf: str | None = Field(default=None, min_length=1)
    file: str | None = Field(default=None, min_length=1)
    context: int = Field(gt=0)
    kv_cache: Literal["f16", "q8_0", "q4_0"] | None = None
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    args: list[str] = []

    @model_validator(mode="after")
    def _one_source(self):
        if (self.hf is None) == (self.file is None):
            raise ValueError("give either hf (a Hugging Face repo) or file (a .gguf path), not both")
        return self

    @field_validator("args")
    @classmethod
    def _private(cls, args: list[str]) -> list[str]:
        for arg in args:
            if arg.split("=")[0] in ("--host", "--port"):
                raise ValueError(f"{arg.split('=')[0]} is set by paper_cut, so the server stays "
                                 "private to this computer; set llama_server.port instead")
        return args


Profile = Annotated[OpenAIProfile | AnthropicProfile | GeminiProfile | LlamaCppProfile, Field(discriminator="provider")]


class AppSettings(_Strict):
    """The app's own port, and its data folder (relative to the config file's folder)."""

    port: int = Field(default=8321, gt=0, lt=65536)
    data: Path = Path("data")


class LlamaServerSettings(_Strict):
    """How to start llama-server: the program (or program and subcommand) and its port.

    Without a command the app downloads the version it was tested with. If the port is busy,
    a free one is used.
    """

    command: str | list[str] | None = None
    port: int = Field(default=8080, gt=0, lt=65536)


class Config(_Strict):
    """The whole config file."""

    app: AppSettings = AppSettings()
    use: str | None = None
    llama_server: LlamaServerSettings = LlamaServerSettings()
    models: dict[str, Profile] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self):
        for name in self.models:
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
                raise ValueError(f"model name {name!r} may only hold letters, digits, '_', '.' and '-'")
        if self.use is not None and self.use not in self.models:
            raise ValueError(f"use names {self.use!r}, which is not in models ({', '.join(self.models)})")
        if self.app.port == self.llama_server.port:
            raise ValueError("app.port and llama_server.port must differ")
        for profile in self.models.values():
            if isinstance(profile, _PaidProfile) and profile.prices is None:
                profile.prices = KNOWN_PRICES.get(profile.model)
        return self


def default_config() -> Config:
    """The config without a file: the paid models.

    PAPER_CUT_MODEL names the OpenAI model to start with.
    """
    models, use = {m: PRESETS[m] for names in PAID.values() for m in names}, os.environ.get("PAPER_CUT_MODEL")
    if use and use not in models:
        models, use = {"openai": {"provider": "openai", "label": f"OpenAI {use}", "model": use}, **models}, "openai"
    return Config.model_validate({"models": models, "use": use or None, "app": {"data": FOLDER / "data"}})


def paid_profiles() -> dict[str, Profile]:
    """The paid models of the Models page, by name."""
    return Config.model_validate({"models": {m: PRESETS[m] for names in PAID.values() for m in names}}).models


def _with_presets(raw):
    """*raw* (the parsed file) with built-in model names replaced by their settings.

    models may be a list of preset names, or a dict whose entries for a preset name are
    merged over the preset. An entry that names another provider replaces the preset.
    """
    if not isinstance(raw, dict):
        return raw
    models = raw.get("models")
    if isinstance(models, list):
        unknown = [m for m in models if not isinstance(m, str) or m not in PRESETS]
        if unknown:
            raise ValueError(f"models: unknown model {unknown[0]!r}. Built-in models: {', '.join(PRESETS)}; "
                             "for another model, give its settings (see the README)")
        models = {name: {} for name in models}
    if isinstance(models, dict):
        expanded = {}
        for name, entry in models.items():
            preset = PRESETS.get(name, {})
            if isinstance(entry, dict) and entry.get("provider") in (None, preset.get("provider")):
                if entry.keys() & {"model", "hf", "file"}:
                    # Another model: the preset's label and source no longer describe it.
                    preset = {k: v for k, v in preset.items() if k not in ("label", "model", "hf")}
                entry = {**preset, **entry}
            expanded[name] = entry
        raw = {**raw, "models": expanded}
    return raw


def load_config(path: Path, required: bool = False) -> Config:
    """Read and check the config file at *path*.

    A missing file gives default_config(), unless *required* (the user named the file).
    app.data is made absolute, relative to the file's folder. Raises ConfigError with a
    message that names the file and the setting.
    """
    if not path.exists():
        if required:
            raise ConfigError(f"{path}: no such file")
        return default_config()
    try:
        config = Config.model_validate(_with_presets(json.loads(path.read_text(encoding="utf-8"))))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from exc
    except ValidationError as exc:
        raise ConfigError(f"{path}: {_problems(exc)}") from exc
    except ValueError as exc:  # from _with_presets
        raise ConfigError(f"{path}: {exc}") from exc
    if not config.app.data.is_absolute():
        config.app.data = (path.parent / config.app.data).resolve()
    return config


def _problems(exc: ValidationError) -> str:
    """The first few problems of *exc*, each with the setting it is about."""
    problems = []
    for error in exc.errors()[:5]:
        loc = list(error["loc"])
        if len(loc) >= 3 and loc[0] == "models" and loc[2] in (*PAID, "llamacpp"):
            del loc[2]  # the provider tag pydantic adds to the location of a profile field
        where = ".".join(str(p) for p in loc)
        problems.append(f"{where + ': ' if where else ''}{error['msg'].removeprefix('Value error, ')}")
    return "; ".join(problems)


def label(name: str, profile: _Profile) -> str:
    """The text that names a model in the menu."""
    return profile.label or name
