import json
from pathlib import Path

import pytest

from paper_cut.config import PAID, PROJECT, ConfigError, LlamaCppProfile, load_config
from paper_cut.models import startup_choice

LOCAL = {"provider": "llamacpp", "hf": "ggml-org/gpt-oss-20b-GGUF", "context": 8192}


def write(tmp_path, value) -> Path:
    path = tmp_path / "config.json"
    path.write_text(value if isinstance(value, str) else json.dumps(value))
    return path


def test_without_a_file_the_app_offers_five_models_of_each_company(tmp_path, monkeypatch):
    monkeypatch.delenv("PAPER_CUT_MODEL", raising=False)
    config = load_config(tmp_path / "config.json")
    assert {p: len(models) for p, models in PAID.items()} == {"anthropic": 5, "openai": 5, "gemini": 5}
    assert list(config.models) == [m for models in PAID.values() for m in models]
    assert all(p.model == name and p.prices for name, p in config.models.items())
    assert (config.app.port, config.app.data) == (8321, PROJECT / "data")
    monkeypatch.setenv("PAPER_CUT_MODEL", "gpt-6-luna")
    assert load_config(tmp_path / "config.json").use == "gpt-6-luna"
    monkeypatch.setenv("PAPER_CUT_MODEL", "another-model")
    config = load_config(tmp_path / "config.json")
    assert config.use == "openai" and config.models["openai"].model == "another-model"
    assert config.models["openai"].prices is None
    with pytest.raises(ConfigError, match="no such file"):
        load_config(tmp_path / "config.json", required=True)


def test_the_example_config_loads():
    config = load_config(PROJECT / "config.example.json")
    assert set(config.models) == {"gpt-6.2-sol", "gpt-oss-20b", "gemma-4-26b"}
    assert isinstance(config.models["gemma-4-26b"], LlamaCppProfile)
    assert config.app.data == PROJECT / "data"


def test_the_data_folder_is_relative_to_the_config_file(tmp_path):
    config = load_config(write(tmp_path, {"app": {"data": "papers"}, "models": {"local": LOCAL}}))
    assert config.app.data == (tmp_path / "papers").resolve()


@pytest.mark.parametrize(("value", "message"), [
    ("{", "not valid JSON"),
    ({"models": {}}, "models"),
    ({"models": {"local": LOCAL}, "use": "other"}, "use names 'other'"),
    ({"models": {"local": {**LOCAL, "contxt": 1}}}, "models.local.contxt: Extra inputs"),
    ({"models": {"local": {**LOCAL, "provider": "ollama"}}}, "models.local"),
    ({"models": {"local": {k: v for k, v in LOCAL.items() if k != "hf"}}}, "either hf"),
    ({"models": {"local": {k: v for k, v in LOCAL.items() if k != "context"}}}, "models.local.context"),
    ({"models": {"local": {**LOCAL, "args": ["--port", "9"]}}}, "--port is set by paper_cut"),
    ({"models": {"local": {**LOCAL, "args": ["--host=0.0.0.0"]}}}, "--host is set by paper_cut"),
    ({"models": {"c": {"provider": "anthropic", "model": "m", "temperature": 1}}}, "models.c.temperature: Claude"),
    ({"models": {"a b": LOCAL}}, "may only hold"),
    ({"models": {"local": LOCAL}, "app": {"port": 8080}}, "must differ"),
])
def test_a_broken_config_names_the_problem(tmp_path, value, message):
    path = write(tmp_path, value)
    with pytest.raises(ConfigError, match=message) as error:
        load_config(path)
    assert str(path) in str(error.value)


def test_the_model_to_start_with(tmp_path):
    config = load_config(write(tmp_path, {"use": "b", "models": {"a": LOCAL, "b": LOCAL, "c": LOCAL}}))
    assert startup_choice(config, "c", "a") == ("c", None)       # --use first
    assert startup_choice(config, None, "a") == ("a", None)      # then the last menu choice
    assert startup_choice(config, None, None) == ("b", None)     # then use
    choice, note = startup_choice(config, None, "gone")
    assert choice == "b" and "gone" in note
    with pytest.raises(KeyError):
        startup_choice(config, "nope", None)
    first = load_config(write(tmp_path, {"models": {"a": LOCAL, "b": LOCAL}}))
    assert startup_choice(first, None, None) == ("a", None)


# The settings of the built-in models, written out in full.
FULL = {
    "use": "gpt-oss-20b",
    "models": {
        "gpt-oss-20b": {"provider": "llamacpp", "label": "gpt-oss 20B", "hf": "ggml-org/gpt-oss-20b-GGUF",
                    "context": 65536, "reasoning_effort": "medium", "temperature": 1.0,
                    "max_output_tokens": 16384},
        "gemma-4-26b": {"provider": "llamacpp", "label": "Gemma 4 26B",
                  "hf": "unsloth/gemma-4-26B-A4B-it-GGUF:UD-Q4_K_M", "context": 65536,
                  "temperature": 1.0, "max_output_tokens": 16384, "args": []},
        "gpt-6.2-sol": {"provider": "openai", "label": "GPT-6.2 Sol", "model": "gpt-6.2-sol",
                   "prices": {"input": 2.00, "cached": 0.10, "cache_write": 2.50, "output": 10.00}}}}


def test_a_list_of_names_means_the_same_as_the_full_settings(tmp_path):
    full = load_config(write(tmp_path, FULL))
    short = load_config(write(tmp_path, {"models": ["gpt-oss-20b", "gemma-4-26b", "gpt-6.2-sol"]}))
    assert short.models == full.models
    assert startup_choice(short, None, None) == startup_choice(full, None, None) == ("gpt-oss-20b", None)


def test_a_built_in_model_can_be_changed_and_others_added(tmp_path):
    models = load_config(write(tmp_path, {"models": {
        "gpt-oss-20b": {}, "gemma-4-26b": {"context": 16384}, "mine": LOCAL}})).models
    assert (models["gemma-4-26b"].context, models["gemma-4-26b"].temperature, models["gemma-4-26b"].label) == (
        16384, 1.0, "Gemma 4 26B")
    assert models["gpt-oss-20b"].context == 65536 and models["mine"].context == 8192


def test_another_model_under_a_built_in_name_drops_what_no_longer_fits(tmp_path):
    models = load_config(write(tmp_path, {"models": {
        "gpt-6.2-sol": {"model": "another-model"}, "gemma-4-26b": {"file": "g.gguf"}}})).models
    assert models["gpt-6.2-sol"].prices is None and models["gpt-6.2-sol"].label is None
    assert models["gemma-4-26b"].hf is None and models["gemma-4-26b"].label is None


def test_an_unknown_name_in_the_list_shows_the_built_in_ones(tmp_path):
    with pytest.raises(ConfigError, match="unknown model 'gemna'. Built-in models: gpt-oss-20b, .*gpt-6.2-sol"):
        load_config(write(tmp_path, {"models": ["gemna"]}))
