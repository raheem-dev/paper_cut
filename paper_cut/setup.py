"""What the Models page shows apart from the free models: this computer, the paid models and their keys."""

from __future__ import annotations

from .config import PAID
from .hardware import Computer
from .llm import COMPANIES, LlmError, resolve_key, store_key
from .models import Models


def describe(models: Models, computer: Computer) -> dict:
    """This computer, and each company with its models. Prices are in USD per 1M tokens."""
    return {"needed": not models.chosen,
            "computer": {"name": computer.name, "memory": round(computer.memory),
                         "gpu": None if computer.shared else computer.gpu,
                         "gpu_memory": round(computer.gpu_memory)},
            "companies": [{
                "provider": provider, "name": c.name, "maker": c.maker, "key_page": c.key_page,
                "has_key": models.has_key(provider),
                "models": [{"name": name, "label": models.llms[name].label,
                            "prices": (p := models.llms[name].profile.prices) and [p.input, p.output]}
                           for name in PAID[provider] if name in models.llms]}
                for provider, c in COMPANIES.items()]}


def save_key(provider: str, key: str, model: str) -> bool:
    """Check a company's key with a free call about *model*, and store it in the system's keyring.

    Returns False if there is no keyring; the key then works until the app closes. Raises
    LlmError, whose message never holds the key, if the company does not accept it.
    """
    maker, key = COMPANIES[provider].maker, key.strip()
    article = "an" if maker[0] in "AO" else "a"
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise LlmError(f"This does not look like {article} {maker} key. Copy the whole key and paste it again.")
    status = _check(provider, key, model)
    if status == 401:
        raise LlmError(f"{maker} did not accept this key. Copy the whole key and paste it again.")
    if status == 404:
        raise LlmError(f"This key works, but its account cannot use {model}. Choose another model.")
    if status is None:
        raise LlmError(f"Could not reach {maker}. Check the internet connection.")
    # 403: a key limited to some calls may not look up models, but can still use them.
    if status not in (200, 403):
        raise LlmError(f"{maker} could not check the key ({status}). Try again later.")
    return store_key(provider, key)


def _check(provider: str, key: str, model: str) -> int | None:
    """The HTTP status of a model lookup with *key*: 401 for a wrong key, None without a connection."""
    if provider == "gemini":
        import httpx2  # the HTTP library of Google's SDK, which passes on its errors
        from google import genai
        from google.genai import errors, types

        # Kept in a variable: without one, Python closes the client before the request is sent.
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=20_000))
        try:
            client.models.get(model=model)
        except errors.APIError as exc:
            # A wrong key is answered with 400 instead of 401.
            return 401 if "API_KEY_INVALID" in str(exc) else exc.code
        except httpx2.TransportError:
            return None
        return 200
    if provider == "anthropic":
        import anthropic as sdk

        client = sdk.Anthropic(api_key=key, timeout=20, max_retries=1)
    else:
        import openai as sdk

        client = sdk.OpenAI(api_key=key, timeout=20, max_retries=1)
    try:
        client.models.retrieve(model)
    except sdk.APIConnectionError:
        return None
    except sdk.APIStatusError as exc:
        return exc.status_code
    return 200
